"""Private-library and mobile upload checks. Fixtures are synthetic pixels only."""
import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from PIL import Image

from app import create_app
from src.backup import snapshot
from src import gallery
from tests.test_app import post


def picture(fmt="JPEG", size=(120, 80), color="orange"):
    stream = io.BytesIO()
    with Image.new("RGB", size, color) as image:
        if fmt == "JPEG":
            exif = Image.Exif()
            exif[274] = 6
            exif[36867] = "2024:06:28 14:05:03"
            exif[270] = "PRIVATE_CAMERA_MARKER"
            image.save(stream, fmt, exif=exif)
        else:
            image.save(stream, fmt)
    return stream.getvalue()


class GalleryTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, NAS_PROFILE="demo")
        env.start()
        self.addCleanup(env.stop)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)/"gallery"
        app = create_app(self.root)
        app.testing = True
        self.admin = app.test_client()
        self.password = "sample only 123"
        self.ok(self.admin, "setup", name="admin", password=self.password)
        self.data = picture()

    def ok(self, client, path, **data):
        r = post(client, path, **data)
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        return r.json

    def user(self, username, role="member"):
        self.ok(self.admin, "users", name=username, role=role, password=self.password)
        client = self.admin.application.test_client()
        self.ok(client, "login", name=username, password=self.password)
        return client

    def library(self, client):
        return client.get("/api/state?gallery=1").json["gallery"]

    def start(self, client, data, name="影像.jpg", **overrides):
        fields = dict(uid=client.get("/api/state").json["user"]["id"], size=len(data),
                      sha=hashlib.sha256(data).hexdigest(), name=name, day="2023-10-31")
        fields.update(overrides)
        return post(client, "gallery/uploads", **fields)

    def chunks(self, client, token, data, offset=0):
        while offset < len(data):
            block = data[offset:offset+gallery.CHUNK]
            r = self.ok(client, f"gallery/uploads/{token}/chunk", offset=offset,
                        chunk=(io.BytesIO(block), "data"))
            self.assertEqual(r["offset"], offset+len(block))
            offset += len(block)

    def save(self, client, data=None, name="影像.jpg", expected=200):
        data = data or self.data
        start = self.start(client, data, name)
        self.assertEqual(start.status_code, 200, start.json)
        token = start.json["token"]
        self.chunks(client, token, data)
        r = post(client, f"gallery/uploads/{token}/finish")
        self.assertEqual(r.status_code, expected, r.json)
        return r.json.get("id")

    def share(self, client, pid, username):
        aid = self.ok(client, "gallery/albums", name="私人行程")["album"]
        self.ok(client, f"gallery/albums/{aid}/add", id=pid)
        self.ok(client, f"gallery/albums/{aid}/share", username=username)
        return aid

    def test_exif_original_and_metadata(self):
        pid = self.save(self.admin)
        p = self.library(self.admin)["photos"][0]
        self.assertEqual((p["width"], p["height"], p["taken"]), (80, 120, "2024-06-28"))
        for kind in ("thumb", "preview"):
            with self.admin.get(f"/api/gallery/photos/{pid}/{kind}") as r:
                self.assertEqual(r.mimetype, "image/jpeg")
                self.assertNotIn(b"PRIVATE_CAMERA_MARKER", r.data)
                with Image.open(io.BytesIO(r.data)) as image:
                    self.assertFalse(image.getexif())
                    self.assertEqual(image.size, (80, 120))
        with self.admin.get(f"/api/gallery/photos/{pid}/original") as r:
            self.assertEqual(r.data, self.data)
        self.save(self.admin, picture("PNG", (1200, 600)), "second.png")
        self.save(self.admin, picture("WEBP"), "third.webp")
        with self.admin.get("/api/gallery/photos/2/thumb") as r:
            with Image.open(io.BytesIO(r.data)) as thumb:
                self.assertEqual(thumb.size, (480, 240))
        self.assertEqual(self.library(self.admin)["photos"][1]["taken"], "2023-10-31")

    def test_resumption_and_hash(self):
        with patch.object(gallery, "CHUNK", 300):
            token = self.start(self.admin, self.data).json["token"]
            url = f"gallery/uploads/{token}"
            self.ok(self.admin, url+"/chunk", offset=0, chunk=(io.BytesIO(self.data[:300]), "part"))
            self.assertEqual(post(self.admin, url+"/finish").status_code, 409)
            self.assertEqual(post(self.admin, url+"/chunk", offset=0).status_code, 409)
            member = self.user("other")
            self.assertEqual(post(member, url+"/chunk", offset=300).status_code, 404)
            resumed = self.start(self.admin, self.data).json
            self.assertEqual(resumed, dict(status="resume", token=token, offset=300))
            self.chunks(self.admin, token, self.data, offset=300)
            self.ok(self.admin, url+"/finish")
            token = self.start(member, self.data, sha="0"*64).json["token"]
            self.chunks(member, token, self.data)
            self.assertEqual(post(member, f"gallery/uploads/{token}/finish").status_code, 400)
            self.assertEqual(self.library(member)["photos"], [])

    def test_dedup_and_visibility(self):
        member = self.user("owner")
        pid = self.save(member)
        self.assertEqual(self.start(member, self.data, name="other.jpeg").json["status"], "duplicate")
        self.assertEqual(self.library(self.admin)["photos"], [])
        state = self.admin.get("/api/state").json
        self.assertNotIn("gallery", state)
        self.assertNotIn("影像.jpg", str(state))
        self.assertEqual(state["files"], [])
        self.assertEqual(state["pools"][0]["used"], len(self.data))
        for kind in ("thumb", "original", "preview"):
            self.assertEqual(self.admin.get(f"/api/gallery/photos/{pid}/{kind}").status_code, 404)
        self.assertNotEqual(self.save(self.admin), pid)

    def test_sharing_revocation_and_trash(self):
        guest = self.user("reader", "guest")
        self.assertEqual(self.start(guest, self.data).status_code, 403)
        self.assertEqual(post(guest, "gallery/albums", name="guest").status_code, 403)
        pid = self.save(self.admin)
        aid = self.share(self.admin, pid, "reader")
        url = f"/api/gallery/photos/{pid}/"
        shared = self.library(guest)
        self.assertEqual(shared["albums"][0]["ids"], [pid])
        self.assertNotIn("name", shared["photos"][0])
        self.assertEqual(guest.get(url+"original").status_code, 403)
        self.assertEqual(guest.get("/api/gallery/export").status_code, 403)
        with guest.get(url+"preview") as r:
            self.assertEqual(r.status_code, 200)
        self.ok(self.admin, f"gallery/albums/{aid}/revoke", uid=2)
        self.assertEqual(guest.get(url+"thumb").status_code, 404)
        self.assertEqual(guest.get(url+"preview").status_code, 404)
        self.ok(self.admin, f"gallery/albums/{aid}/share", username="reader")
        self.ok(self.admin, f"gallery/photos/{pid}/trash")
        self.assertEqual(self.start(self.admin, self.data).json["status"], "trash")
        self.ok(self.admin, f"gallery/photos/{pid}/restore")
        self.assertEqual(self.library(guest)["photos"], [])
        self.assertEqual(self.library(self.admin)["albums"][0]["ids"], [])

    def test_albums_and_atomic_selection(self):
        other = self.user("other")
        first = self.save(self.admin)
        second = self.save(other)
        aid = self.ok(self.admin, "gallery/albums", name="新年")["album"]
        path = f"gallery/albums/{aid}/"
        self.assertEqual(post(other, path+"delete").status_code, 404)
        self.assertEqual(post(self.admin, path+"add", id=[first, second]).status_code, 404)
        self.assertEqual(self.library(self.admin)["albums"][0]["ids"], [])
        self.ok(self.admin, path+"add", id=first)
        self.ok(self.admin, path+"rename", name="旅拍")
        self.ok(self.admin, f"gallery/photos/{first}/favorite")
        self.assertEqual(self.library(self.admin)["photos"][0]["favorite"], 1)
        with self.admin.get("/api/gallery/export") as r:
            with zipfile.ZipFile(io.BytesIO(r.data)) as z:
                manifest = json.loads(z.read("photos.json"))
                self.assertEqual(len(manifest), 1)
                self.assertEqual(z.read(manifest[0]["path"]), self.data)
                self.assertEqual(manifest[0]["albums"], ["旅拍"])
        self.ok(self.admin, path+"remove", id=first)
        self.ok(self.admin, path+"delete")
        self.assertEqual(len(self.library(self.admin)["photos"]), 1)

    def test_reject_invalid_and_enforce_caps(self):
        self.assertEqual(self.start(self.admin, self.data, "../a.jpg").status_code, 400)
        self.assertEqual(self.start(self.admin, self.data, size=16*1024**2).status_code, 400)
        self.assertEqual(self.start(self.admin, self.data, uid=2).status_code, 403)
        self.save(self.admin, b"malformed", expected=400)
        self.save(self.admin, self.data, "incorrect.png", expected=400)
        with patch.object(gallery, "MAX_PIXELS", 4):
            self.save(self.admin, expected=400)
        for i in range(4):
            self.assertEqual(self.start(self.admin, bytes([i])).status_code, 200)
        self.assertEqual(self.start(self.admin, self.data).status_code, 409)
        self.ok(self.admin, "gallery/uploads/clear")
        self.assertEqual(self.start(self.admin, self.data).json["status"], "new")

    def test_global_backup_and_quota(self):
        member = self.user("other")
        photo = self.save(self.admin)
        self.share(self.admin, photo, "other")
        self.ok(self.admin, "pools/1/quota", quota=1)
        self.assertEqual(post(self.admin, "upload", sid=1,
                              file=(io.BytesIO(b"x"*1024**2), "large")).status_code, 409)
        self.start(member, self.data)
        restored = self.root.parent/"restored"
        snapshot(self.root, restored)
        client = create_app(restored).test_client()
        self.ok(client, "login", name="admin", password=self.password)
        library = self.library(client)
        self.assertEqual(library["albums"][0]["ids"], [photo])
        self.assertEqual(library["albums"][0]["viewers"], [])
        with client.get(f"/api/gallery/photos/{photo}/original") as r:
            self.assertEqual(r.data, self.data)
        self.ok(client, "login", name="other", password=self.password)
        self.assertEqual(self.start(client, self.data).json["status"], "new")

    def test_zip_restore_without_inheriting_shares(self):
        recipient = self.user("recipient")
        pid = self.save(self.admin)
        self.share(self.admin, pid, "recipient")
        self.ok(self.admin, f"gallery/photos/{pid}/favorite")
        with self.admin.get("/api/gallery/export") as r:
            package = r.data
        self.ok(recipient, "gallery/albums", name="私人行程")
        self.ok(recipient, "gallery/albums/2/share", username="admin")
        for expected in ("导入 1 张", "导入 0 张"):
            result = self.ok(recipient, "gallery/import", uid=2, file=(io.BytesIO(package), "photos.zip"))
            self.assertIn(expected, result["message"])
        library = self.library(recipient)
        imported = [a for a in library["albums"] if a["mine"] and a["name"] != "私人行程"]
        self.assertEqual(len(imported), 1)
        self.assertEqual(imported[0]["viewers"], [])
        self.assertEqual(imported[0]["ids"], [2])
        self.assertEqual(library["photos"][0]["favorite"], 1)
        self.assertEqual(self.admin.get("/api/gallery/photos/2/thumb").status_code, 404)
        with recipient.get("/api/gallery/photos/2/original") as r:
            self.assertEqual(r.data, self.data)

    def test_zip_rejects_damaged_second_image_atomically(self):
        recipient = self.user("recipient")
        self.save(self.admin)
        second = picture("PNG")
        self.save(self.admin, second, "second.png")
        with self.admin.get("/api/gallery/export") as r:
            corrupted = r.data.replace(second, b"x"*len(second))
        result = post(recipient, "gallery/import", uid=2, file=(io.BytesIO(corrupted), "bad.zip"))
        self.assertEqual(result.status_code, 400)
        self.assertEqual(self.library(recipient)["photos"], [])
        self.assertEqual(len(list((self.root/"objects").iterdir())), 2)

