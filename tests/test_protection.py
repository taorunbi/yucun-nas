import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app import create_app
from src.backup import snapshot
from src import protection
from src import storage
from tests.test_app import post


class ProtectionTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, NAS_PROFILE="demo")
        env.start()
        self.addCleanup(env.stop)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "source"
        self.web = create_app(self.root).test_client()
        self.credentials = dict(name="admin", password="test-only-123")
        self.ok("setup", **self.credentials)
        self.upload("日报.txt", b"version 1")

    def ok(self, path, **data):
        r = post(self.web, path, **data)
        self.assertEqual(r.status_code, 200, r.json)
        return r.json

    def upload(self, name, content):
        self.ok("upload", sid=1, file=(io.BytesIO(content), name))

    def state(self):
        return self.web.get("/api/state").json

    def records(self):
        return self.state()["protection"]

    def run_job(self, op, status="done", **data):
        key = self.ok("jobs/" + op, **data)["job"]
        self.assertTrue(protection.tick(self.root))
        job = self.records()["jobs"][0]
        self.assertEqual((job["id"], job["status"]), (key, status), job)
        return job

    def test_worker_accepts_equivalent_root_spelling(self):
        self.ok("jobs/snapshot", sid=1)
        alias = self.root / "objects" / ".."
        self.assertTrue(protection.tick(alias))
        self.assertEqual(self.records()["jobs"][0]["status"], "done")

    def test_schedule_retention(self):
        self.run_job("snapshot", sid=1)
        self.ok("plan", sid=1, period=10, keep=3)
        due = self.records()["plans"][0]["due"]
        self.assertFalse(protection.tick(self.root, due-1))
        for i in range(5):
            self.assertTrue(protection.tick(self.root, due+i*10))
        points = self.records()["points"]
        self.assertEqual([p["id"] for p in points], [6, 5, 4, 1])
        self.ok("plan", sid=1, period=0)
        self.assertFalse(protection.tick(self.root, due+500))

    def test_snapshot_and_private_restore(self):
        self.upload("notes.txt", b"other")
        self.run_job("snapshot", sid=1)
        self.ok("files/1/trash")
        self.upload("日报.txt", b"version 2")
        self.run_job("restore", point=1, selection=0, name="旧版本", pool=1)
        state = self.state()
        self.assertEqual(state["shares"][-1]["smb"], 0)
        restored = [f for f in state["files"] if f["sid"] == 2]
        self.assertEqual(len(restored), 1)
        with self.web.get("/api/download/4") as r:
            self.assertEqual(r.data, b"version 1")
        with self.web.get("/api/download/3") as r:
            self.assertEqual(r.data, b"version 2")
        self.assertEqual(post(self.web, "jobs/restore", point=1, name="旧版本", pool=1).status_code, 409)

    def test_portable_backup(self):
        self.run_job("backup", sid=1)
        self.run_job("verify", point=1)
        with self.web.get("/api/points/1/download") as r:
            archive = r.data
        self.ok("remove/1")
        self.root = self.root.parent / "new"
        self.web = create_app(self.root).test_client()
        self.ok("setup", **self.credentials)
        self.ok("import", file=(io.BytesIO(archive), "test.zip"))
        self.run_job("restore", point=1, pool=1, name="导入")
        with self.web.get("/api/download/1") as r:
            self.assertEqual(r.data, b"version 1")
        r = post(self.web, "import", file=(io.BytesIO(archive[:-24]), "bad.zip"))
        self.assertEqual(r.status_code, 400)
        self.assertEqual(len(list((self.root / "archives").glob("*"))), 1)

    def test_corruption_rollback(self):
        self.upload("test", b"two")
        self.run_job("backup", sid=1)
        path = next((self.root/"archives").glob("*.zip"))
        path.write_bytes(path.read_bytes().replace(b"two", b"bad"))
        self.run_job("verify", "failed", point=1)
        self.run_job("restore", "failed", point=1, name="失败", pool=1)
        self.assertEqual(len(self.state()["shares"]), 1)
        self.assertEqual(len(list((self.root/"objects").iterdir())), 2)

    def test_quota_and_offline(self):
        self.upload("larger", b"a" * storage.MIB)
        self.run_job("snapshot", sid=1)
        self.ok("pools", name="限额", volume="simulation", disk="SIM-A", quota=1)
        self.assertIn("配额", self.run_job("restore", "failed", point=1, name="恢复", pool=2)["detail"])
        self.ok("simulation/SIM-A", online=0)
        self.ok("pools/2/quota", quota=2)
        self.assertIn("离线", self.run_job("restore", "failed", point=1, name="恢复", pool=2)["detail"])
        self.assertEqual(len(self.state()["shares"]), 1)

    def test_cancel_and_authorization(self):
        self.run_job("backup", sid=1)
        key = self.ok("jobs/verify", point=1)["job"]
        self.assertEqual(post(self.web, "remove/1").status_code, 409)
        self.ok("cancel/" + str(key))
        self.assertFalse(protection.tick(self.root))
        self.ok("users", name="student", password="test-only-123", role="member")
        self.ok("login", name="student", password="test-only-123")
        self.assertNotIn("protection", self.state())
        self.assertEqual(self.web.get("/api/points/1/download").status_code, 403)
        for path in ["remove/1", "jobs/snapshot", "jobs/backup", "jobs/restore", "import", "plan", "cancel/1"]:
            self.assertEqual(post(self.web, path).status_code, 403)

    def test_cli_carries_old_objects(self):
        self.run_job("snapshot", sid=1)
        self.run_job("backup", sid=1)
        self.ok("pools", name="新卷", quota=0, volume="local")
        self.ok("shares", name="新家", pool=2)
        self.ok("files/1/move", sid=2)
        destination = self.root.parent/"cli"
        snapshot(self.root, destination)
        self.root = destination
        self.web = create_app(self.root).test_client()
        self.ok("login", **self.credentials)
        self.run_job("restore", point=1, pool=1, name="历史")
        self.run_job("verify", point=2)

