import io
import os
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app import create_app
from src.backup import snapshot
from src.gateway import Gateway
from tests.test_app import post
from src import storage


class StageTwo(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, NAS_PROFILE="demo", NAS_VOLUMES="invalid")
        env.start()
        self.addCleanup(env.stop)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "instance"
        app = create_app(self.root)
        app.testing = True
        self.web, self.member = app.test_client(), app.test_client()
        self.password = "sample-only-123"
        self.ok("setup", name="admin", password=self.password)
        self.ok("users", role="member", name="student", password=self.password)
        self.ok("shares/1/smb", enabled=1)
        self.fs = Gateway(self.root, lambda: ("yc2", 1002))
        self.addCleanup(self.fs.db.close)
        self.path = "/yc2/家庭共享/测试.txt"

    def ok(self, path, **values):
        result = post(self.web, path, **values)
        self.assertEqual(result.status_code, 200, result.json)

    def mirror(self):
        self.ok("pools", volume="simulation", name="实验池", quota=1, disk=["SIM-A", "SIM-B"])
        self.ok("shares", name="数据", pool=2)

    def test_isolation(self):
        with patch("src.storage.subprocess.check_output", side_effect=AssertionError), \
                patch("src.storage.shutil.disk_usage", side_effect=AssertionError):
            self.assertEqual(len(self.web.get("/api/disks").json["disks"]), 3)
            self.assertTrue(self.web.get("/api/state").json["demo"])
            self.assertEqual(self.web.get("/api/state").json["volumes"], ["local"])
        self.assertEqual(post(self.web, "pools", volume="../", name="test", quota=1).status_code, 503)
        post(self.member, "login", name="student", password=self.password)
        for path in ["disks", "smb/preview/1"]:
            self.assertEqual(self.member.get("/api/"+path).status_code, 403)
        for path in ["simulation/SIM-A", "pools", "shares/1/smb", "pools/1/quota"]:
            self.assertEqual(post(self.member, path).status_code, 403)

    def test_mirror_and_backup(self):
        self.mirror()
        self.ok("upload", sid=1, file=(io.BytesIO(b"hello"), "test"))
        self.ok("files/1/move", sid=2)
        self.ok("simulation/SIM-A", online=0)
        self.assertTrue(self.web.get("/api/state").json["pools"][1]["degraded"])
        with self.web.get("/api/download/1") as r:
            self.assertEqual(r.data, b"hello")
        self.ok("simulation/SIM-B", online=0)
        self.assertEqual(self.web.get("/api/download/1").status_code, 503)
        self.assertEqual(post(self.web, "files/1/trash").status_code, 503)
        self.ok("simulation/SIM-A", online=1)
        self.ok("simulation/SIM-B", online=1)
        restored = self.root.parent / "restore"
        snapshot(self.root, restored)
        client = create_app(restored).test_client()
        post(client, "login", name="admin", password=self.password)
        self.assertFalse(client.get("/api/state").json["shares"][0]["smb"])
        with client.get("/api/download/1") as r:
            self.assertEqual(r.data, b"hello")

    def test_quota_and_duplicate_disk(self):
        self.mirror()
        self.assertEqual(post(self.web, "pools", name="重复", volume="simulation",
                              disk=["SIM-A"], quota=0).status_code, 409)
        self.ok("upload", sid=2, file=(io.BytesIO(b"x" * storage.MIB), "a"))
        self.ok("files/1/trash")
        self.assertEqual(post(self.web, "upload", sid=2,
                              file=(io.BytesIO(b"1"), "b")).status_code, 409)
        self.assertEqual(len(list((self.root/"pools").glob("*/objects/*"))), 1)
        self.ok("pools/2/quota", quota=2)
        self.ok("upload", sid=2, file=(io.BytesIO(b"1"), "b"))
        self.assertEqual(post(self.web, "pools/2/quota", quota=1).status_code, 409)

    def test_smb_acl(self):
        self.ok("upload", sid=1, file=(io.BytesIO(b"hello"), "测试.txt"))
        self.assertRaises(PermissionError, self.fs.readdir, "/yc1", None)
        self.assertRaises(PermissionError, self.fs.open, self.path, os.O_RDONLY)
        self.ok("access", uid=2, sid=1, mode="read")
        self.assertEqual(self.web.get("/api/smb/preview/2").json["shares"][0]["status"], "read")
        self.assertRaises(PermissionError, self.fs.open, self.path, os.O_RDWR)
        fd = self.fs.open(self.path, os.O_RDONLY)
        try:
            self.assertEqual(self.fs.read(self.path, 5, 0, fd), b"hello")
            self.ok("access", uid=2, sid=1, mode="none")
            self.assertRaises(PermissionError, self.fs.read, self.path, 5, 0, fd)
        finally:
            self.fs.release(self.path, fd)

    def test_smb_write_conflict(self):
        self.ok("access", uid=2, sid=1, mode="write")
        a = self.fs.create(self.path, 0o600)
        b = self.fs.open(self.path, os.O_RDWR)
        try:
            self.fs.write(self.path, b"first", 0, a)
            self.fs.write(self.path, b"second", 0, b)
            self.fs.flush(self.path, a)
            self.assertRaises(OSError, self.fs.flush, self.path, b)
            self.fs.write(self.path, b"oops", 0, a)
            self.ok("shares/1/smb", enabled=0)
            self.assertRaises(PermissionError, self.fs.flush, self.path, a)
        finally:
            self.fs.release(self.path, a)
            self.fs.release(self.path, b)
        with self.web.get("/api/download/1") as r:
            self.assertEqual(r.data, b"first")
        self.ok("shares/1/smb", enabled=1)
        self.fs.unlink(self.path)
        self.assertTrue(self.web.get("/api/state").json["files"][0]["deleted"])

    def test_linux_inventory_fixture(self):
        fixture = {"blockdevices": [dict(name="sda", type="disk", size=100, model="sample",
                                          ro=False, state="running", children=[dict(mountpoints=["/"])])]}
        with patch("src.storage.demo", return_value=False), \
                patch("src.storage.subprocess.check_output", return_value=json.dumps(fixture)):
            self.assertEqual(storage.inventory()[0]["mounts"], ["/"])

