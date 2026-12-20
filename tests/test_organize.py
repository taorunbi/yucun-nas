import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src import protection
from app import create_app
from src.backup import snapshot
from tests.test_app import post


class LibraryTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, NAS_PROFILE="demo")
        env.start()
        self.addCleanup(env.stop)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)/"db"
        self.app = create_app(self.root)
        self.app.testing = True
        self.c = self.app.test_client()
        self.password = "sample-version"
        self.ok("setup", name="admin", password=self.password)
        self.ok("library/samples")

    def ok(self, path, **data):
        r = post(self.c, path, **data)
        self.assertEqual(r.status_code, 200, r.json)
        return r.json

    def state(self):
        return self.c.get("/api/state?organize=1").json

    def history(self, fid=1):
        return self.c.get(f"/api/library/{fid}").json

    def change(self, op, fid=1, **data):
        return self.ok(f"library/{fid}/{op}", stamp=self.history(fid)["stamp"], **data)

    def args(self, op, ids, **kw):
        m = self.state()["library"]
        return dict(op=op, ref=[str(i)+":"+m[str(i)]["stamp"] for i in ids], **kw)

    def batch(self, op, ids, **kw):
        data = self.args(op, ids, **kw)
        p = self.ok("library/batch", **data)
        self.ok("library/batch", **data, confirm=p["token"], ack="确认清理")
        return p

    def test_edit_diff_restore_history_quota(self):
        old = self.history()
        used = self.state()["free"]
        self.change("edit", text="新内容", note="原始稿")
        self.assertEqual(used-self.state()["free"],9)
        entry = self.history()["versions"][0]
        self.assertEqual(entry["note"],"原始稿")
        self.assertIn("+新内容",self.change("diff",vid=entry["id"])["diff"])
        with self.c.get(f"/api/library/1/{entry['id']}/download") as r:
            self.assertEqual(r.data.decode(),old["text"])
        self.change("recover",vid=entry["id"])
        self.assertEqual(self.history()["text"],old["text"])
        self.assertEqual(len(self.history()["versions"]),4)

    def test_stale_rejected_and_noop(self):
        old = self.history()
        self.change("upload", file=(io.BytesIO(b"abc"),"a.md"))
        self.assertEqual(post(self.c,"library/1/edit",stamp=old["stamp"],text="wrong").status_code,409)
        self.assertEqual(post(self.c,"library/1/edit",stamp=self.history()["stamp"],text="abc").status_code,409)
        self.assertEqual(self.history()["text"],"abc")
        self.assertEqual(len(self.history()["versions"]),3)

    def test_visibility_and_revoke(self):
        self.ok("users", name="guest", role="guest", password=self.password)
        other=self.app.test_client()
        self.ok("access",uid=2,sid=2,mode="read")
        post(other,"login",name="guest",password=self.password)
        self.assertEqual(other.get("/api/library/1").status_code,200)
        self.assertEqual(post(other,"library/1/edit",stamp=self.history()["stamp"],text="x").status_code,403)
        self.assertEqual(post(other,"library/batch",**self.args("purge",[5])).status_code,403)
        self.ok("access",uid=2,sid=2,mode="none")
        self.assertEqual(other.get("/api/library/1/1/download").status_code,401)
        post(other,"login",name="guest",password=self.password)
        self.assertEqual(other.get("/api/library/1/1/download").status_code,403)
        self.assertEqual(other.get("/api/state?organize=1").json["library"],{})

    def test_history_stays_in_original_share(self):
        self.assertEqual(post(self.c,"files/1/move",sid=1).status_code,409)
        self.assertEqual(post(self.c,"library/batch",**self.args("move",[3,1],dest=1)).status_code,409)
        self.batch("copy",[1,2],dest=1)
        self.assertFalse(self.history(6)["versions"])
        self.assertEqual(len(self.history()["versions"]),2)
        p=self.batch("copy",[1],dest=1)
        self.assertEqual(p["items"][0]["after"],"观测计划 (2).md")

    def test_cross_pool_and_restore_conflict(self):
        self.ok("pools",volume="simulation",name="模拟卷",quota=1,disk=["SIM-A"])
        self.ok("shares",name="新共享",pool=2)
        self.batch("move",[3,4],dest=3)
        self.batch("rename",[3,4],prefix="测试-")
        self.batch("trash",[3,4])
        self.ok("upload",sid=3,file=(io.BytesIO(b"same"),"测试-天气记录.txt"))
        p=self.batch("restore",[3,4])
        self.assertEqual(p["items"][1]["after"],"测试-天气记录 (2).txt")
        self.assertIn("天气",self.history(4)["name"])
        self.assertEqual(self.history(4)["text"],"晴，微风，能见度良好")

    def test_preview_change_rolls_back(self):
        args=self.args("trash",[1,2,3])
        token=self.ok("library/batch",**args)["token"]
        self.ok("files/3/rename",name="变更.txt")
        self.assertEqual(post(self.c,"library/batch",**args,confirm=token).status_code,409)
        self.assertTrue(all(not f["deleted"] for f in self.state()["files"] if f["id"]!=5))

    def test_protected_history_and_prune(self):
        self.change("pin",vid=1)
        free=self.state()["free"]
        p=self.batch("prune",[1],keep=0)
        self.assertEqual(self.state()["free"]-free,p["total"])
        self.assertEqual([v["id"] for v in self.history()["versions"]],[1])
        self.batch("trash",[1])
        self.assertEqual(post(self.c,"library/batch",**self.args("purge",[1])).status_code,409)
        self.batch("restore",[1])
        self.assertEqual(self.history()["versions"][0]["pinned"],1)

    def test_purge_keeps_copy_and_reserved_id(self):
        self.batch("copy",[3],dest=1)
        self.batch("trash",[6])
        args=self.args("purge",[6])
        p=self.ok("library/batch",**args)
        self.assertEqual(p["shared"],p["total"])
        self.assertEqual(post(self.c,"library/batch",**args,confirm=p["token"]).status_code,400)
        self.batch("purge",[6])
        self.batch("copy",[3],dest=1)
        self.assertEqual(self.c.get("/api/download/6").status_code,404)
        self.assertNotIn("6",self.state()["library"])
        self.assertEqual(self.history(7)["text"],self.history(3)["text"])

    def test_backup_preserves_history(self):
        dest=self.root.parent/"restore"
        self.change("pin",vid=1)
        snapshot(self.root,dest)
        copy=create_app(dest).test_client()
        post(copy,"login",name="admin",password=self.password)
        self.assertEqual(copy.get("/api/library/1").json,self.history())
        with copy.get("/api/library/1/1/download") as r:
            self.assertIn(b"08:00",r.data)

    def test_snapshot_still_recovers_after_purge(self):
        self.ok("jobs/snapshot",sid=2)
        self.assertTrue(protection.tick(self.root))
        self.batch("trash",[3])
        p=self.batch("purge",[3])
        self.assertGreater(p["shared"],0)
        self.ok("jobs/restore",point=1,name="快照恢复",pool=1)
        self.assertTrue(protection.tick(self.root))
        restored=next(f for f in self.state()["files"] if f["sid"]==3 and f["name"]=="行前检查.txt")
        self.assertIn("船票",self.history(restored["id"])["text"])

    def test_quota_refuses_historical_growth(self):
        self.ok("pools",volume="simulation",name="测试池",quota=1,disk=["SIM-A"])
        self.ok("shares",name="测试共享",pool=2)
        self.ok("upload",sid=3,file=(io.BytesIO(b"x"*700000),"x.bin"))
        result=post(self.c,"library/6/upload",stamp=self.history(6)["stamp"],
                    file=(io.BytesIO(b"y"*700000),"new.bin"))
        self.assertEqual(result.status_code,409)
        self.assertFalse(self.history(6)["versions"])

    def test_offline_or_corrupt_object(self):
        with self.assertLogs(self.app.logger,level="ERROR"), patch("src.organize.checked_path",side_effect=OSError("test")):
            self.assertEqual(post(self.c,"library/1/recover",stamp=self.state()["library"]["1"]["stamp"],vid=1).status_code,503)
        self.assertEqual(len(self.history()["versions"]),2)

