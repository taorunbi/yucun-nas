import io
import tempfile
import unittest
from pathlib import Path

from app import create_app
from src.backup import snapshot


def post(client, path, **data):
    response = client.post("/api/" + path, data=data, headers={"X-NAS": "1"})
    response.request.environ["wsgi.input"].close()
    return response


class NasTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.data = self.root / "data"
        app = create_app(self.data)
        app.testing = True
        self.admin, self.other = app.test_client(), app.test_client()
        self.password = "test-only-123"
        self.assertEqual(post(self.admin, "setup", name="admin", password=self.password).status_code, 200)

    def upload(self, title="图.txt"):
        return post(self.admin, "upload", sid=1, file=(io.BytesIO(b"hello"), title))

    def test_protection(self):
        self.assertEqual(self.admin.post("/api/logout").status_code, 403)
        self.assertEqual(post(self.other, "setup").status_code, 409)
        self.assertEqual(post(self.other, "shares", name="x").status_code, 401)
        self.assertEqual(self.upload("../secret").status_code, 400)

    def test_permissions(self):
        self.upload()
        post(self.admin, "users", role="guest", name="g", password=self.password)
        post(self.other, "login", name="g", password=self.password)
        self.assertEqual(self.other.get("/api/state").json["files"], [])
        self.assertEqual(self.other.get("/api/download/1").status_code, 403)
        self.assertEqual(post(self.admin, "access", uid=2, sid=1, mode="write").status_code, 403)
        post(self.admin, "access", uid=2, sid=1, mode="read")
        post(self.other, "login", name="g", password=self.password)
        with self.other.get("/api/download/1") as response:
            self.assertEqual(response.data, b"hello")
        self.assertEqual(post(self.other, "files/1/trash").status_code, 403)
        post(self.admin, "access", uid=2, sid=1, mode="none")
        self.assertEqual(self.other.get("/api/download/1").status_code, 401)

    def test_files(self):
        self.assertEqual(self.upload().status_code, 200)
        self.assertEqual(self.upload().status_code, 409)
        post(self.admin, "shares", name="照片")
        post(self.admin, "files/1/copy", sid=2)
        self.assertEqual(post(self.admin, "files/1/move", sid=2).status_code, 409)
        post(self.admin, "files/2/rename", name="副本.txt")
        self.assertEqual(post(self.admin, "files/1/move", sid=2).status_code, 200)
        post(self.admin, "files/1/trash")
        self.assertEqual(self.admin.get("/api/download/1").status_code, 404)
        self.assertEqual(post(self.admin, "files/1/restore").status_code, 200)
        self.assertEqual(len(self.admin.get("/api/state").json["files"]), 2)

    def test_backup(self):
        self.upload()
        backup = self.root / "backup"
        restored = self.root / "restored"
        snapshot(self.data, backup)
        snapshot(backup, restored)
        client = create_app(restored).test_client()
        post(client, "login", name="admin", password=self.password)
        with client.get("/api/download/1") as result:
            self.assertEqual(result.data, b"hello")
        next((backup / "objects").iterdir()).write_bytes(b"bad")
        with self.assertRaises(ValueError):
            snapshot(backup, self.root / "invalid")
        self.assertFalse((self.root / "invalid").exists())

