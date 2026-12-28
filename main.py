from pathlib import Path
from uuid import uuid4, UUID
from io import BytesIO
import base64
import re

import fitz
from PIL import Image
from fastapi import FastAPI, File, UploadFile, HTTPException
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

BASE = Path(__file__).resolve().parent
FOLDERS = {"original": BASE / "PDF_originaux", "signed": BASE / "PDF_signes"}
for folder in FOLDERS.values():
    folder.mkdir(exist_ok=True)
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


@app.get("/api/documents")
def list_documents():
    out = []
    for kind, folder in FOLDERS.items():
        for path in folder.glob("*__*.pdf"):
            if path.is_symlink() or not path.is_file():
                continue
            try:
                UUID(path.name.split("__", 1)[0])
                out.append((path.stat().st_mtime, record(path, kind)))
            except (ValueError, OSError):
                continue
    return [row for _, row in sorted(out, key=lambda t: t[0], reverse=True)]


@app.post("/api/documents", status_code=201)
def upload(file: UploadFile = File(...)):
    if not (file.filename or "").lower().endswith(".pdf"):
        raise HTTPException(415, "Choisis un fichier PDF")
    uid = uuid4()
    dest = FOLDERS["original"] / f"{uid}__{clean_name(file.filename)}"
    tmp = dest.with_suffix(".tmp")
    size = 0
    try:
        with tmp.open("xb") as out:
            while chunk := file.file.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_SIZE:
                    raise HTTPException(413, "Maximum 40 Mio")
                out.write(chunk)
        with open_pdf(tmp):
            pass
        tmp.replace(dest)
        return record(dest, "original")
    finally:
        tmp.unlink(missing_ok=True)
        file.file.close()


@app.get("/api/documents/{kind}/{uid}")
def details(kind: str, uid: UUID):
    path = find(kind, uid)
    with open_pdf(path) as doc:
        return {**record(path, kind), "pages": doc.page_count}


@app.get("/api/documents/{kind}/{uid}/page/{number}")
def page_image(kind: str, uid: UUID, number: int):
    with open_pdf(find(kind, uid)) as doc:
        if not 1 <= number <= doc.page_count:
            raise HTTPException(404, "Page inexistante")
        page = doc[number-1]
        scale = min(2, 1400 / max(page.rect.width, page.rect.height))
        pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
        return Response(pix.tobytes("png"), media_type="image/png",
                        headers={"Cache-Control": "no-store"})


@app.get("/api/documents/{kind}/{uid}/download")
def download(kind: str, uid: UUID):
    path = find(kind, uid)
    return FileResponse(path, filename=record(path, kind)["name"],
                        media_type="application/pdf")


class Signature(BaseModel):
    page: int = Field(ge=1, le=200)
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)
    width: float = Field(gt=0, le=1)
    height: float = Field(gt=0, le=1)
    signature: str = Field(max_length=1_500_000)


@app.post("/api/documents/{kind}/{uid}/sign", status_code=201)
def sign(kind: str, uid: UUID, data: Signature):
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
    source = find(kind, uid)
    name = record(source, kind)["name"]
    name = clean_name(Path(name).stem[:85] + "_signe.pdf")
    final = FOLDERS["signed"] / f"{uuid4()}__{name}"
    tmp = final.with_suffix(".tmp")
    try:
        with open_pdf(source) as doc:
            if data.page > doc.page_count:
                raise HTTPException(404, "Page inexistante")
            page = doc[data.page - 1]
            r = page.rect
            box = fitz.Rect(r.width * data.x, r.height * data.y,
                            r.width * (data.x + data.width),
                            r.height * (data.y + data.height))
            # Convertir la position visuelle en coordonnées PDF non tournées.
            page.insert_image(box * page.derotation_matrix, stream=raw,
                              rotate=page.rotation, keep_proportion=False, overlay=True)
            doc.save(tmp, garbage=4, deflate=True)
        tmp.replace(final)
    finally:
        tmp.unlink(missing_ok=True)
    return record(final, "signed")
