"""Integration checks against a disposable demo database, no host containers."""
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app import create_app
from src.backup import snapshot
from tests.test_app import post


class ApplicationTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, NAS_PROFILE="demo", NAS_VOLUMES="ignored")
        env.start()
        self.addCleanup(env.stop)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "nas"
        app = create_app(self.root)
        app.testing = True
        self.admin, self.member = app.test_client(), app.test_client()
        self.password = "demo-only-123"
        self.assertEqual(post(self.admin, "setup", name="admin", password=self.password).status_code, 200)
        post(self.admin, "shares", name="未授权目录")

    def state(self, client=None):
        return (client or self.admin).get("/api/state").json

    def entry(self, slug="notes", client=None):
        return next((a for a in self.state(client)["apps"]["entries"] if a["slug"] == slug), None)

    def action(self, op, slug="notes", expected=200, **data):
        if op != "install":
            data.setdefault("revision", self.entry(slug).get("revision"))
        if op in ("install", "configure"):
            data.setdefault("cpu", 1)
            data.setdefault("memory", 256)
            data.setdefault("start", 1)
        response = post(self.admin, f"apps/{slug}/{op}", **data)
        self.assertEqual(response.status_code, expected, response.json)
        return response.json

    def signup(self, role="member", mode="write"):
        post(self.admin, "users", name="reader", role=role, password=self.password)
        post(self.admin, "access", uid=2, sid=1, mode=mode)
        post(self.member, "login", name="reader", password=self.password)

    def write(self, title="例子", sid=1, client=None, text="项目记录"):
        return post(client or self.admin, f"apps/notes/shares/{sid}", name=title, content=text)

    def test_lifecycle_and_stale_tab(self):
        with patch("subprocess.Popen", side_effect=AssertionError("No host calls")):
            self.action("install", start=0)
            before = self.entry()
            self.assertFalse(before["running"])
            self.action("install", expected=409)
            self.action("restart", expected=409)
            self.action("start")
            self.action("start", expected=409)
            self.action("stop", expected=409, revision=before["revision"])
            self.action("restart")
            self.assertEqual(self.entry()["instance"], before["instance"])
            self.assertEqual(self.entry()["starts"], 2)
            self.action("stop")
            self.assertEqual(self.state()["apps"]["resources"]["cpu"], 0)
            self.assertEqual(self.write().status_code, 409)
            self.action("stop", expected=409)
            self.action("uninstall", keep=0)
            self.assertFalse(self.entry()["installed"])
            self.assertEqual(self.admin.get("/api/apps/notes/shares/1").status_code, 409)

    def test_resource_reservations(self):
        self.action("install", cpu=8, memory=256)
        self.action("install", "space", expected=409)
        self.assertFalse(self.entry("space")["installed"])
        self.action("install", "space", start=0)
        self.action("start", "space", expected=409)
        self.action("configure", cpu=1, memory=2048)
        self.action("start", "space", expected=409)
        self.action("stop")
        self.action("start", "space")
        self.action("start", expected=409)
        self.action("configure", cpu=7, memory=1792)
        self.action("start")
        self.action("configure", cpu=8, expected=409)
        self.assertEqual(self.entry()["cpu"], 7)
        self.assertEqual(self.state()["apps"]["resources"]["memory"], 2048)
        self.action("configure", cpu=-1, expected=400)
        self.action("configure", memory=129, expected=400)

    def test_intersection_and_revocation(self):
        self.signup()
        self.action("install")
        self.assertIsNone(self.entry(client=self.member))
        self.assertEqual(self.write().status_code, 403)
        self.action("configure", grant_1="read", grant_2="write", remark="管理信息")
        self.assertEqual(self.write(client=self.member).status_code, 403)
        self.assertEqual(self.write(sid=2, client=self.member).status_code, 403)
        item = self.entry(client=self.member)
        self.assertNotIn("remark", item)
        self.assertNotIn("resources", self.state(self.member)["apps"])
        self.assertEqual(item["grants"], [dict(sid=1, mode="read")])
        self.action("configure", grant_1="write")
        self.assertEqual(self.write(client=self.member).status_code, 200)
        self.action("configure", grant_1="none")
        self.assertEqual(self.write("撤销后", client=self.member).status_code, 403)
        self.assertEqual(self.member.get("/api/apps/notes/shares/1").status_code, 403)
        self.action("configure", grant_1="write")
        post(self.admin, "access", uid=2, sid=1, mode="none")
        self.assertEqual(self.write("已过期", client=self.member).status_code, 401)
        self.assertEqual(len(self.state()["files"]), 1)

    def test_guest_and_manifest_restrictions(self):
        self.signup(role="guest", mode="read")
        self.action("install", grant_1="write")
        self.assertEqual(self.entry(client=self.member)["grants"][0]["mode"], "read")
        self.assertEqual(self.write(client=self.member).status_code, 403)
        for op in ["install", "configure", "stop", "start", "restart", "upgrade", "rollback", "uninstall"]:
            self.assertEqual(post(self.member, "apps/notes/" + op).status_code, 403)
        self.action("install", "finder", expected=400, grant_1="write")
        self.action("configure", grant_123="read", expected=400)
        self.action("install", "unknown", expected=404)
        self.action("configure", grant_1=["read", "write"], expected=400)
        self.assertEqual(self.entry()["grants"], [dict(sid=1, mode="write")])

    def test_release_and_failure(self):
        self.action("install", grant_1="write")
        self.write()
        url = "/api/apps/notes/shares/1?export=1"
        before = self.entry()
        self.assertEqual(self.admin.get(url).status_code, 409)
        result = self.action("upgrade", fail=1)
        self.assertFalse(result["ok"])
        self.assertEqual(self.entry(), before)
        self.assertEqual(self.state()["protection"]["jobs"][0]["status"], "failed")
        self.action("upgrade")
        with self.admin.get(url) as r:
            self.assertEqual(json.loads(r.data)[0]["name"], "例子.txt")
        self.action("rollback")
        self.assertEqual(self.admin.get(url).status_code, 409)
        self.assertEqual(self.entry()["grants"], before["grants"])
        self.assertTrue(self.entry()["running"])
        self.assertIn("回滚", self.state()["events"][0]["action"])

    def test_uninstall_retention(self):
        self.action("install", grant_1="write", remark="研发环境", memory=512)
        self.assertEqual(self.write().status_code, 200)
        self.assertEqual(self.write().status_code, 409)
        self.assertEqual(self.write("../路径").status_code, 400)
        self.action("uninstall", keep=1)
        item = self.entry()
        self.assertTrue(item["retained"])
        self.assertEqual(item["memory"], 512)
        self.assertEqual(item["remark"], "研发环境")
        self.action("install")
        self.assertEqual(self.write("再次").status_code, 403)
        self.action("uninstall", keep=0)
        self.assertFalse(self.entry()["retained"])
        with self.admin.get("/api/download/1") as r:
            self.assertEqual(r.data.decode(), "项目记录")

    def test_note_preview_requires_live_text_in_authorized_share(self):
        self.action("install", grant_1="write")
        self.assertEqual(self.write(text="<b>仅文本</b>").status_code, 200)
        for sid, title, content in [(2, "hidden.txt", b"private"), (1, "a.bin", b"bytes"),
                                    (1, "bad.txt", b"\xff"), (1, "large.txt", b"a"*65537)]:
            post(self.admin, "upload", sid=sid, file=(io.BytesIO(content), title))
        url = "/api/apps/notes/shares/1/files/"
        self.assertEqual(self.admin.get(url+"1").json["text"], "<b>仅文本</b>")
        for file_id, code in [(2, 404), (3, 404), (4, 400), (5, 400)]:
            self.assertEqual(self.admin.get(url+str(file_id)).status_code, code)
        self.assertEqual(self.admin.get("/api/apps/notes/shares/2/files/2").status_code, 403)
        post(self.admin, "files/1/trash")
        self.assertEqual(self.admin.get(url+"1").status_code, 404)

    def test_tools_and_offline_access(self):
        for slug in ("twins", "finder", "check", "space", "recent"):
            self.action("install", slug, grant_1="read")
        for title in ("a.txt", "b.txt", "c.txt"):
            post(self.admin, "upload", sid=1, file=(io.BytesIO(b"same"), title))
        post(self.admin, "upload", sid=2, file=(io.BytesIO(b"same"), "hidden.txt"))
        post(self.admin, "files/3/trash")
        for slug in ("twins", "finder", "recent"):
            results = self.admin.get(f"/api/apps/{slug}/shares/1").json["rows"]
            self.assertEqual({r["name"] for r in results}, {"a.txt", "b.txt"})
        self.assertEqual(self.admin.get("/api/apps/space/shares/1").json["rows"],
                         [{"name": ".txt", "count": 2, "size": 8}])
        url = "/api/apps/check/shares/1/files/"
        self.assertEqual(self.admin.get(url+"4").status_code, 404)
        self.assertEqual(self.admin.get(url+"3").status_code, 404)
        self.assertTrue(self.admin.get(url+"1").json["valid"])
        for f in (self.root / "objects").iterdir():
            f.write_bytes(b"corrupt")
        self.assertFalse(self.admin.get(url+"1").json["valid"])
        post(self.admin, "pools", name="模拟", volume="simulation", disk="SIM-A", quota=1)
        post(self.admin, "shares", name="临时", pool=2)
        self.action("install", grant_3="write")
        post(self.admin, "simulation/SIM-A", online=0)
        self.assertEqual(self.write(sid=3).status_code, 503)
        self.assertEqual(self.admin.get("/api/apps/notes/shares/3").status_code, 503)

    def test_global_restore_is_stopped_and_private(self):
        self.action("install", grant_1="write")
        self.write()
        target = self.root.parent / "copy"
        snapshot(self.root, target)
        self.admin = create_app(target).test_client()
        post(self.admin, "login", name="admin", password=self.password)
        self.assertTrue(self.entry()["installed"])
        self.assertFalse(self.entry()["running"])
        self.assertEqual(self.entry()["grants"], [])
        self.action("start")
        self.assertEqual(self.write("new").status_code, 403)

    def test_quota_applies_to_app_files(self):
        self.action("install", grant_1="write")
        post(self.admin, "pools/1/quota", quota=1)
        post(self.admin, "upload", sid=1, file=(io.BytesIO(b"0" * (1 << 20)), "full.bin"))
        self.assertEqual(self.write().status_code, 409)
        self.assertEqual(len(self.state()["files"]), 1)
        self.assertEqual(len(list((self.root / "objects").iterdir())), 1)

