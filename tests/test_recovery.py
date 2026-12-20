import json
import unittest

from src import protection
from tests import test_protection
from src.backup import snapshot
from tests.test_app import post,create_app


class RecoveryTests(unittest.TestCase):
    base = test_protection.ProtectionTests
    setUp, ok, upload = base.setUp, base.ok, base.upload
    state, records, run_job = base.state, base.records, base.run_job

    def prepare(self):
        self.upload("b",b"2")
        self.upload("c",b"3")
        self.run_job("snapshot",sid=1)

    def test_compare_versions(self):
        self.prepare()
        self.ok("files/1/trash")
        self.ok("files/2/trash")
        self.upload("b",b"4")
        self.upload("d",b"5")
        self.run_job("backup",sid=1)
        for query in ("","?other=2"):
            r=self.web.get("/api/points/1/compare"+query).json["rows"]
            self.assertEqual([i["status"] for i in r],["仅此处","有变化","相同","仅对方"])
            self.assertNotIn("blob",json.dumps(r))

    def test_admin_only(self):
        self.prepare()
        self.ok("users",name="view",role="guest",password="guest-sample")
        self.ok("login",name="view",password="guest-sample")
        self.assertEqual(self.web.get("/api/points/1/compare").status_code,403)
        for path in ["jobs/restore","jobs/drill","points/1/lock"]:
            self.assertEqual(post(self.web,path,point=1).status_code,403)

    def test_lock_rotation(self):
        self.ok("plan",sid=1,period=10,keep=3)
        due=self.records()["plans"][0]["due"]
        protection.tick(self.root,due)
        self.ok("points/1/lock",action="lock",note="留存")
        for n in range(1,6):
            protection.tick(self.root,due+n*10)
        self.assertEqual([r["id"] for r in self.records()["points"]],[6,5,4,1])
        self.assertEqual(post(self.web,"remove/1").status_code,409)
        self.assertEqual(post(self.web,"points/1/lock",action="unlock",note="旧").status_code,409)
        self.ok("points/1/lock",action="unlock",note="留存")
        self.ok("remove/1")

    def test_lock_portable(self):
        self.prepare()
        self.ok("points/1/lock",action="lock",note="保留")
        copy=self.root.parent/"copy"
        snapshot(self.root,copy)
        other=create_app(copy).test_client()
        post(other,"login",**self.credentials)
        self.assertEqual(post(other,"remove/1").status_code,409)

    def test_multi_snapshot(self):
        self.prepare()
        self.run_job("restore",point=1,items=["2","0"],pool=1,name="test")
        self.assertEqual([i["name"] for i in self.state()["files"] if i["sid"]==2],["c","日报.txt"])
        self.assertFalse(self.state()["shares"][-1]["smb"])

    def test_reject_invalid_indices(self):
        self.prepare()
        for values in ([],["0","0"],["-1"],["3"],["x"]):
            self.assertEqual(post(self.web,"jobs/restore",point=1,pool=1,name="test",
                                  items=values,batch=1).status_code,400)
        self.assertEqual(len(self.records()["jobs"]),1)

    def test_drill_snapshot_and_backup(self):
        self.prepare()
        self.run_job("backup",sid=1)
        before=self.state()["files"]
        for key in (1,2):
            self.run_job("drill",point=key)
        self.assertEqual(before,self.state()["files"])
        self.assertEqual(len(self.state()["shares"]),1)
        self.assertTrue(all(p["drill"]=="done" for p in self.records()["points"]))

    def test_drill_damage_and_rollback(self):
        self.prepare()
        for path in (self.root/"objects").iterdir():
            if path.read_bytes()==b"3":
                path.write_bytes(b"x")
        self.run_job("drill","failed",point=1)
        count=len(list((self.root/"objects").iterdir()))
        self.run_job("restore","failed",point=1,pool=1,items=["0","2"],name="fail")
        self.assertEqual(len(self.state()["shares"]),1)
        self.assertEqual(len(list((self.root/"objects").iterdir())),count)

    def test_drill_bad_archive(self):
        self.run_job("backup",sid=1)
        next((self.root/"archives").glob("*.zip")).write_bytes(b"bad")
        self.run_job("drill","failed",point=1)

    def test_pending_protection(self):
        self.prepare()
        self.ok("jobs/drill",point=1)
        self.assertEqual(post(self.web,"jobs/drill",point=1).status_code,409)
        self.assertEqual(post(self.web,"remove/1").status_code,409)

    def test_only_known_object_paths(self):
        self.prepare()
        folder=self.root/"objects"
        path=folder/("a"*40)
        path.write_bytes(b"test")
        (folder/"unknown").write_bytes(b"ignore")
        self.run_job("scrub")
        report=self.web.get("/api/state?ops=1").json["ops"]["checks"][0]
        self.assertEqual(report["unreferenced"],[dict(pool=1,count=1,bytes=4)])
        self.assertEqual(path.read_bytes(),b"test")
        self.assertEqual(report["issues"],0)

