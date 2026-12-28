import base64
import hashlib
import os
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, main as run_tests

import fitz
from PIL import Image, ImageDraw
from fastapi.testclient import TestClient
import main


class WorkflowTest(TestCase):
    def test_order_and_duplicate(self):
        with TemporaryDirectory() as tmp:
            old_folders, old_state = main.FOLDERS, main.STATE
            main.FOLDERS = {k: Path(tmp) / k for k in ("original", "signed")}
            main.STATE = Path(tmp) / "circuits"
            for folder in [*main.FOLDERS.values(), main.STATE]:
                folder.mkdir()
            passwords = {}
            for u in main.USERS:
                key = u.upper() + "_PASSWORD"
                passwords[key] = os.environ.get(key)
                os.environ[key] = "test-password-" + u
            clients = {u: TestClient(main.app) for u in main.USERS}
            try:
                anonymous = TestClient(main.app)
                self.assertEqual(anonymous.get("/api/documents").status_code, 401)
                for u, c in clients.items():
                    self.assertEqual(c.post("/api/login", json={"username":u,
                        "password":"test-password-"+u}).status_code, 200)
                with fitz.open() as doc:
                    doc.new_page()
                    doc.new_page().set_rotation(90)
                    pdf = doc.tobytes()
                requester = clients["demandeur"]
                def upload(c, order):
                    import json
                    return c.post("/api/documents", data={"order":json.dumps(order)},
                                  files={"file":("test.pdf", pdf, "application/pdf")})
                self.assertEqual(upload(clients["signataire1"], ["signataire3"]).status_code, 403)
                self.assertEqual(upload(requester, ["signataire3","signataire3"]).status_code, 400)
                result = upload(requester, ["signataire3","signataire1","signataire2"])
                self.assertEqual(result.status_code, 201, result.text)
                uid = result.json()["id"]
                route = "/api/documents/"+uid
                self.assertEqual(result.json()["status"], "brouillon")
                self.assertFalse(result.json()["can_sign"])
                self.assertEqual(clients["signataire3"].get(route).status_code, 404)
                zones = {
                    "signataire3": {"page":1,"x":.1,"y":.1,"width":.3,"height":.1},
                    "signataire1": {"page":1,"x":.1,"y":.3,"width":.3,"height":.1},
                    "signataire2": {"page":2,"x":.1,"y":.5,"width":.3,"height":.1}
                }
                self.assertEqual(requester.put(route+"/publish",json={"zones":{}}).status_code,400)
                self.assertEqual(requester.put(route+"/zones",json={"zones":{"signataire3":zones["signataire3"]}}).status_code,200)
                self.assertEqual(requester.get(route).json()["zones"]["signataire3"],zones["signataire3"])
                self.assertEqual(clients["administrateur"].put(route+"/publish",json={"zones":zones}).status_code,403)
                overlap={**zones,"signataire1":zones["signataire3"]}
                self.assertEqual(requester.put(route+"/publish",json={"zones":overlap}).status_code,400)
                outside={**zones,"signataire1":{**zones["signataire1"],"x":.9}}
                self.assertEqual(requester.put(route+"/publish",json={"zones":outside}).status_code,400)
                self.assertEqual(requester.put(route+"/publish",json={"zones":zones}).status_code,200)
                self.assertEqual(requester.put(route+"/zones",json={"zones":zones}).status_code,409)
                image = Image.new("RGBA", (600,180))
                ImageDraw.Draw(image).line([(20,130),(80,20),(160,140)], fill=(20,40,90,255),width=6)
                buff=BytesIO()
                image.save(buff,"PNG")
                signature={"page":1,"x":.1,"y":.1,"width":.3,"height":.1,
                           "signature":"data:image/png;base64,"+base64.b64encode(buff.getvalue()).decode()}
                self.assertEqual(clients["signataire1"].post(route+"/sign",json=signature).status_code,409)
                self.assertEqual(clients["administrateur"].post(route+"/sign",json=signature).status_code,403)
                self.assertTrue(clients["signataire3"].get(route).json()["can_sign"])
                self.assertEqual(clients["signataire3"].post(route+"/sign",json={**signature,"x":.2}).status_code,409)
                self.assertEqual(clients["signataire3"].post(route+"/sign",json={**signature,"page":2}).status_code,409)
                with ThreadPoolExecutor(max_workers=2) as pool:
                    results=list(pool.map(lambda _: clients["signataire3"].post(route+"/sign",json=signature),range(2)))
                self.assertEqual(sorted(r.status_code for r in results),[201,409])
                self.assertEqual(clients["signataire3"].post(route+"/sign",json=signature).status_code,409)
                self.assertTrue(clients["signataire1"].get(route).json()["can_sign"])
                self.assertEqual(clients["signataire2"].post(route+"/sign",json=signature).status_code,409)
                self.assertEqual(clients["signataire1"].post(route+"/sign",json={**signature,"y":.3}).status_code,201)
                final=clients["signataire2"].post(route+"/sign",json={**signature,"y":.5,"page":2})
                self.assertEqual(final.status_code,201,final.text)
                self.assertEqual(final.json()["status"],"termine")
                self.assertFalse(final.json()["can_sign"])
                self.assertEqual(len(final.json()["signatures"]),3)
                self.assertEqual(clients["signataire2"].post(route+"/sign",json=signature).status_code,409)
                original=next(main.FOLDERS["original"].glob("*.pdf"))
                self.assertEqual(hashlib.sha256(original.read_bytes()).digest(),hashlib.sha256(pdf).digest())
                with fitz.open(stream=requester.get(route+"/download").content,filetype="pdf") as doc:
                    self.assertEqual(len(doc[0].get_image_info()),2)
                    self.assertEqual(len(doc[1].get_image_info()),1)
                    # Zone sur la page tournée : vérifier une vraie marque visible.
                    page2=doc[1]
                    rect=page2.rect
                    pix=page2.get_pixmap(clip=fitz.Rect(rect.width*.1,rect.height*.5,rect.width*.4,rect.height*.6),alpha=False)
                    self.assertLess(min(pix.samples),100)
                self.assertEqual(len(list(main.FOLDERS["signed"].glob("*.pdf"))),3)
                # Dossier sans ce signataire : accès interdit.
                other=upload(requester,["signataire1"]).json()["id"]
                self.assertEqual(clients["signataire3"].get("/api/documents/"+other).status_code,404)
                # Le verrouillage est relu depuis le JSON après perte de session.
                main.SESSIONS.clear()
                c=clients["signataire3"]
                self.assertEqual(c.post("/api/login",json={"username":"signataire3","password":"test-password-signataire3"}).status_code,200)
                self.assertEqual(c.post(route+"/sign",json=signature).status_code,409)
            finally:
                main.FOLDERS,main.STATE=old_folders,old_state
                main.SESSIONS.clear()
                for key,value in passwords.items():
                    if value is None: os.environ.pop(key,None)
                    else: os.environ[key]=value


if __name__=="__main__":
    run_tests()
