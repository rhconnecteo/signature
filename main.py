from pathlib import Path
from uuid import uuid4, UUID
from io import BytesIO
import base64
import re
import os
import json
import time
import secrets
import hmac
from datetime import datetime, timezone
from threading import RLock
from dotenv import load_dotenv

import fitz
from PIL import Image
from fastapi import FastAPI, File, UploadFile, HTTPException, Form, Depends, Request
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

BASE = Path(__file__).resolve().parent
FOLDERS = {"original": BASE / "PDF_originaux", "signed": BASE / "PDF_signes"}
for folder in FOLDERS.values():
    folder.mkdir(exist_ok=True)
STATE = BASE / "circuits"
STATE.mkdir(exist_ok=True)
load_dotenv(BASE / ".env")
USERS = ("administrateur", "demandeur", "signataire1", "signataire2", "signataire3")
SIGNERS = USERS[2:]
LOCK = RLock()
SESSIONS = {}
SESSION_TTL = 8 * 3600
MAX_SIZE = 40 * 1024 * 1024
app = FastAPI(title="DigiSign Local")
app.mount("/static", StaticFiles(directory=BASE / "static"), name="static")


def folder_for(kind):
    if kind not in FOLDERS:
        raise HTTPException(404, "Dossier inconnu")
    return FOLDERS[kind]


def clean_name(name):
    stem = Path((name or "document.pdf").replace("\\", "/")).stem
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", stem).strip(" .")[:100]
    return (stem or "document") + ".pdf"


def record(path, kind):
    ident, name = path.name.split("__", 1)
    return {"id": ident, "name": name, "kind": kind,
            "size": path.stat().st_size}


def find(kind, uid: UUID):
    for path in folder_for(kind).glob(f"{uid}__*.pdf"):
        if path.is_file() and not path.is_symlink():
            return path
    raise HTTPException(404, "Document introuvable")


def open_pdf(path):
    try:
        doc = fitz.open(path)
        if not doc.is_pdf or doc.needs_pass or not doc.page_count or doc.page_count > 200:
            doc.close()
            raise ValueError()
        return doc
    except Exception:
        raise HTTPException(415, "PDF illisible, protégé ou de plus de 200 pages")


@app.get("/")
def home():
    return FileResponse(BASE / "static" / "index.html")


class Login(BaseModel):
    username: str = Field(max_length=40)
    password: str = Field(max_length=300)


def current_user(request: Request):
    token = request.cookies.get("digisign_session", "")
    with LOCK:
        session = SESSIONS.get(token)
        if not session or session[1] < time.time():
            SESSIONS.pop(token, None)
            raise HTTPException(401, "Connectez-vous")
        return session[0]


@app.post("/api/login")
def login(data: Login, response: Response, request: Request):
    user = data.username.strip().lower()
    expected = os.getenv(user.upper() + "_PASSWORD", "") if user in USERS else ""
    if not expected or not hmac.compare_digest(expected.encode(), data.password.encode()):
        raise HTTPException(401, "Identifiants incorrects")
    token = secrets.token_urlsafe(32)
    with LOCK:
        SESSIONS.pop(request.cookies.get("digisign_session", ""), None)
        for key, session in list(SESSIONS.items()):
            if session[1] < time.time():
                SESSIONS.pop(key, None)
        SESSIONS[token] = (user, time.time() + SESSION_TTL)
    response.set_cookie("digisign_session", token, httponly=True,
                        samesite="strict", max_age=SESSION_TTL,
                        secure=os.getenv("COOKIE_SECURE", "false").lower() == "true")
    return {"username": user, "role": "signataire" if user in SIGNERS else user}


@app.post("/api/logout")
def logout(request: Request, response: Response):
    with LOCK:
        SESSIONS.pop(request.cookies.get("digisign_session", ""), None)
    response.delete_cookie("digisign_session")
    return {"ok": True}


@app.get("/api/me")
def me(user: str = Depends(current_user)):
    return {"username": user, "role": "signataire" if user in SIGNERS else user,
            "signers": SIGNERS if user == "demandeur" else []}


def state_path(uid):
    return STATE / f"{uid}.json"


def save_state(data):
    path = state_path(data["id"])
    temp = path.with_name(f".{uuid4()}.tmp")
    try:
        with temp.open("x", encoding="utf-8") as stream:
            json.dump(data, stream, ensure_ascii=False, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def get_state(uid: UUID):
    path = state_path(uid)
    if not path.is_file():
        raise HTTPException(404, "Dossier introuvable")
    return json.loads(path.read_text(encoding="utf-8"))


def allowed(data, user):
    return (user == "administrateur" or user == data["requester"]
            or (not data.get("draft", False) and user in data["order"]))


def access(uid, user):
    data = get_state(uid)
    if not allowed(data, user):
        raise HTTPException(404, "Dossier introuvable")
    return data


def view(data, user):
    signed = len(data["signatures"])
    draft = data.get("draft", False)
    current = data["order"][signed] if not draft and signed < len(data["order"]) else None
    return {**data, "zones": data.get("zones", {}),
            "current_signer": current,
            "status": "brouillon" if draft else ("termine" if current is None else "en_cours"),
            "can_edit": draft and user == data["requester"],
            "can_sign": current == user}


def current_file(data):
    if data["signatures"]:
        return find("signed", UUID(data["signatures"][-1]["version"]))
    return find("original", UUID(data["id"]))


@app.get("/api/documents")
def list_documents(user: str = Depends(current_user)):
    with LOCK:
        rows = []
        for path in STATE.glob("*.json"):
            data = json.loads(path.read_text(encoding="utf-8"))
            if allowed(data, user):
                rows.append(view(data, user))
        return sorted(rows, key=lambda d: d["created_at"], reverse=True)


@app.post("/api/documents", status_code=201)
def upload(file: UploadFile = File(...), order: str = Form(...),
           user: str = Depends(current_user)):
    if user != "demandeur":
        raise HTTPException(403, "Seul le demandeur peut créer un circuit")
    try:
        signers = json.loads(order)
        if (not isinstance(signers, list) or not 1 <= len(signers) <= 3
            or any(not isinstance(s, str) or s not in SIGNERS for s in signers)
            or len(set(signers)) != len(signers)):
            raise ValueError()
    except (ValueError, TypeError):
        raise HTTPException(400, "Choisissez 1 à 3 signataires distincts, dans l'ordre souhaité")
    if not (file.filename or "").lower().endswith(".pdf"):
        raise HTTPException(415, "Choisissez un PDF")
    uid = uuid4()
    dest = FOLDERS["original"] / f"{uid}__{clean_name(file.filename)}"
    temp = dest.with_suffix(".tmp")
    size = 0
    try:
        with temp.open("xb") as out:
            while chunk := file.file.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_SIZE:
                    raise HTTPException(413, "Maximum 40 Mio")
                out.write(chunk)
        with open_pdf(temp) as doc:
            pages = doc.page_count
        data = {"id": str(uid), "name": clean_name(file.filename),
                "size": size, "pages": pages, "requester": user,
                "order": signers, "signatures": [], "draft": True, "zones": {},
                "created_at": datetime.now(timezone.utc).isoformat()}
        with LOCK:
            temp.replace(dest)
            try:
                save_state(data)
            except Exception:
                dest.unlink(missing_ok=True)
                raise
        return view(data, user)
    finally:
        temp.unlink(missing_ok=True)
        file.file.close()


class Zone(BaseModel):
    page: int = Field(ge=1, le=200)
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)
    width: float = Field(ge=0.03, le=1)
    height: float = Field(ge=0.015, le=1)


class ZoneLayout(BaseModel):
    zones: dict[str, Zone] = Field(max_length=3)


def validate_zones(workflow, layout, complete=False):
    zones = {signer: zone.model_dump() for signer, zone in layout.zones.items()}
    if any(signer not in workflow["order"] for signer in zones):
        raise HTTPException(400, "Signataire absent du circuit")
    if complete and set(zones) != set(workflow["order"]):
        raise HTTPException(400, "Placez une zone de signature pour chaque signataire")
    for zone in zones.values():
        if (zone["page"] > workflow["pages"] or zone["x"] + zone["width"] > 1.000001
                or zone["y"] + zone["height"] > 1.000001):
            raise HTTPException(400, "La zone doit rester dans une page valide")
    for n, a in enumerate(zones.values()):
        for b in list(zones.values())[n + 1:]:
            if (a["page"] == b["page"] and
                a["x"] < b["x"] + b["width"] - 0.000001 and
                b["x"] < a["x"] + a["width"] - 0.000001 and
                a["y"] < b["y"] + b["height"] - 0.000001 and
                b["y"] < a["y"] + a["height"] - 0.000001):
                raise HTTPException(400, "Les zones de signature ne doivent pas se chevaucher")
    return zones


def update_layout(uid, layout, user, publish):
    with LOCK:
        workflow = access(uid, user)
        if user != workflow["requester"]:
            raise HTTPException(403, "Seul le demandeur peut placer les zones")
        if not workflow.get("draft", False):
            raise HTTPException(409, "Le circuit envoyé est verrouillé")
        workflow["zones"] = validate_zones(workflow, layout, complete=publish)
        if publish:
            workflow["draft"] = False
            workflow["published_at"] = datetime.now(timezone.utc).isoformat()
        save_state(workflow)
        return view(workflow, user)


@app.put("/api/documents/{uid}/zones")
def save_zones(uid: UUID, layout: ZoneLayout, user: str = Depends(current_user)):
    return update_layout(uid, layout, user, publish=False)


@app.put("/api/documents/{uid}/publish")
def publish_circuit(uid: UUID, layout: ZoneLayout, user: str = Depends(current_user)):
    return update_layout(uid, layout, user, publish=True)


@app.get("/api/documents/{uid}")
def details(uid: UUID, user: str = Depends(current_user)):
    with LOCK:
        return view(access(uid, user), user)


@app.get("/api/documents/{uid}/page/{number}")
def page_image(uid: UUID, number: int, user: str = Depends(current_user)):
    with LOCK:
        source = current_file(access(uid, user))
    with open_pdf(source) as doc:
        if not 1 <= number <= doc.page_count:
            raise HTTPException(404, "Page inexistante")
        page = doc[number-1]
        scale = min(2, 1400 / max(page.rect.width, page.rect.height))
        pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
        return Response(pix.tobytes("png"), media_type="image/png",
                        headers={"Cache-Control": "no-store"})


@app.get("/api/documents/{uid}/download")
def download(uid: UUID, user: str = Depends(current_user)):
    with LOCK:
        data = access(uid, user)
        source = current_file(data)
    return FileResponse(source, filename=record(source, "signed")["name"],
                        media_type="application/pdf", headers={"Cache-Control": "no-store"})


class Signature(BaseModel):
    page: int = Field(ge=1, le=200)
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)
    width: float = Field(gt=0, le=1)
    height: float = Field(gt=0, le=1)
    signature: str = Field(max_length=1_500_000)


@app.post("/api/documents/{uid}/sign", status_code=201)
def sign(uid: UUID, data: Signature, user: str = Depends(current_user)):
    # Verrou unique couvrant contrôle, création du PDF et écriture persistante.
    # Lancer Uvicorn avec un seul processus (voir README).
    with LOCK:
        workflow = access(uid, user)
        if user not in workflow["order"]:
            raise HTTPException(403, "Vous n'êtes pas signataire de ce dossier")
        if any(s["signer"] == user for s in workflow["signatures"]):
            raise HTTPException(409, "Vous avez déjà signé ce document")
        if view(workflow, user)["current_signer"] != user:
            raise HTTPException(409, "Attendez votre tour de signature")
        zone = workflow.get("zones", {}).get(user)
        if zone:
            # Les coordonnées enregistrées par le demandeur font autorité.
            if data.page != zone["page"] or any(
                abs(getattr(data, key) - zone[key]) > 0.000001
                for key in ("x", "y", "width", "height")
            ):
                raise HTTPException(409, "La signature doit utiliser la zone attribuée")
            data = data.model_copy(update=zone)
        if data.x + data.width > 1.00001 or data.y + data.height > 1.00001:
            raise HTTPException(400, "La signature doit rester dans la page")
        try:
            prefix, payload = data.signature.split(",", 1)
            if prefix != "data:image/png;base64":
                raise ValueError()
            raw = base64.b64decode(payload, validate=True)
            with Image.open(BytesIO(raw)) as image:
                if image.format != "PNG" or image.width * image.height > 1_000_000:
                    raise ValueError()
                rgba = image.convert("RGBA")
                if not rgba.getchannel("A").getbbox():
                    raise ValueError()
                buf = BytesIO()
                rgba.save(buf, "PNG")
                raw = buf.getvalue()
        except Exception:
            raise HTTPException(400, "Signature PNG vide ou invalide")
        source = current_file(workflow)
        version = uuid4()
        step = len(workflow["signatures"]) + 1
        name = clean_name(Path(workflow["name"]).stem[:75] + f"_signe_etape{step}.pdf")
        final = FOLDERS["signed"] / f"{version}__{name}"
        temp = final.with_suffix(".tmp")
        try:
            with open_pdf(source) as doc:
                if data.page > doc.page_count:
                    raise HTTPException(404, "Page inexistante")
                page = doc[data.page - 1]
                r = page.rect
                box = fitz.Rect(r.width * data.x, r.height * data.y,
                                r.width * (data.x + data.width),
                                r.height * (data.y + data.height))
                page.insert_image(box * page.derotation_matrix, stream=raw,
                                  rotate=page.rotation, keep_proportion=True, overlay=True)
                doc.save(temp, garbage=4, deflate=True)
            temp.replace(final)
            workflow["signatures"].append({"signer": user, "version": str(version),
                                           "signed_at": datetime.now(timezone.utc).isoformat(),
                                           "page": data.page})
            try:
                save_state(workflow)
            except Exception:
                final.unlink(missing_ok=True)
                raise
        finally:
            temp.unlink(missing_ok=True)
        return view(workflow, user)
