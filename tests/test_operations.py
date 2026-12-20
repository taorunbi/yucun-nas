"""Local-only integration tests for the operational and account controls."""
import io
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from contextlib import closing

from app import create_app
from src.backup import snapshot
from src import protection
from tests.test_app import post


class ControlTests(unittest.TestCase):
    def setUp(self):
        env=patch.dict(os.environ,NAS_PROFILE="demo")
        env.start()
        self.addCleanup(env.stop)
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)/"demo"
        self.app=create_app(self.root)
        self.app.testing=True
        self.c=self.app.test_client()
        self.other=self.app.test_client()
        self.password="test-control"
        self.ok("setup",name="tester",password=self.password)

    def ok(self,path,**values):
        r=post(self.c,path,**values)
        self.assertEqual(r.status_code,200,r.json)
        return r.json

    def state(self,client=None):
        return (client or self.c).get("/api/state?ops=1&account=1").json

    def login(self,name="tester"):
        self.assertEqual(post(self.other,"login",name=name,password=self.password).status_code,200)

    def guest(self):
        self.ok("users",role="guest",name="reader",password=self.password)
        self.ok("access",uid=2,sid=1,mode="read")
        self.login("reader")

    def upload(self):
        self.ok("upload",sid=1,file=(io.BytesIO(b"hello"),"private.txt"))
        return self.state()["files"][0]

    def inspect(self):
        self.ok("jobs/scrub")
        self.assertEqual(post(self.c,"jobs/scrub").status_code,409)
        self.assertTrue(protection.tick(self.root))
        return self.state()["ops"]["checks"][0]

    def test_rate_and_headers(self):
        with patch("src.accounts.now",return_value=100):
            for i in range(5):
                self.assertEqual(post(self.other,"login",name="TESTER",password="bad").status_code,401)
            r=post(self.other,"login",name="tester",password=self.password)
            self.assertEqual(r.status_code,429)
            self.assertEqual(r.headers["Retry-After"],"60")
        self.login()
        r=self.other.get("/")
        self.assertEqual(r.headers["Referrer-Policy"],"no-referrer")
        self.assertEqual(r.headers["X-Frame-Options"],"DENY")

    def test_group_inheritance_and_personal_denial(self):
        self.upload()
        self.ok("users",name="reader",role="member",password=self.password)
        self.ok("users",name="visitor",role="guest",password=self.password)
        self.ok("teams",name="editors",member=[2,3],share_1="write")
        self.ok("teams",name="viewers",member=[2],share_1="read")
        self.login("reader")
        self.assertEqual(self.state(self.other)["shares"][0]["mode"],"write")
        trace=self.c.get("/api/account/permissions/3").json["shares"][0]
        self.assertEqual(trace["mode"],"read")
        self.ok("access",uid=2,sid=1,mode="none")
        self.assertFalse(self.state(self.other).get("user"))
        self.login("reader")
        self.assertEqual(self.state(self.other)["files"],[])
        self.ok("access",uid=2,sid=1,mode="inherit")
        self.login("reader")
        self.ok("teams",gid=1,revision=2,remove=1)
        self.assertFalse(self.state(self.other).get("user"))
        self.login("reader")
        self.assertEqual(self.state(self.other)["shares"][0]["mode"],"read")
        self.assertEqual(post(self.other,"teams",name="forbidden").status_code,403)
        self.assertEqual(post(self.c,"teams",gid=2,revision=1,remove=1).status_code,409)

    def test_revoke_and_password(self):
        self.login()
        sessions=self.state()["sessions"]
        self.assertEqual(len(sessions),2)
        self.assertNotIn("nonce",str(sessions))
        self.ok("account/revoke",id=sessions[1]["id"])
        self.assertFalse(self.state(self.other).get("user"))
        self.login()
        new="new-control123"
        self.assertEqual(post(self.c,"account/password",old="invalid",new=new,confirm=new).status_code,400)
        self.ok("account/password",old=self.password,new=new,confirm=new)
        self.assertEqual(len(self.state()["sessions"]),1)
        self.assertFalse(self.state(self.other).get("user"))
        self.assertEqual(post(self.other,"login",name="tester",password=self.password).status_code,401)
        self.assertEqual(post(self.other,"login",name="tester",password=new).status_code,200)

    def test_scope_and_trace(self):
        self.guest()
        self.assertNotIn("ops",self.state(self.other))
        for path in ("ops/routes","ops/diagnostics","account/permissions/2","openapi.json"):
            self.assertEqual(self.other.get("/api/"+path).status_code,403)
        for path in ("ops/config","ops/ack","jobs/scrub"):
            self.assertEqual(post(self.other,path).status_code,403)
        trace=self.c.get("/api/account/permissions/2").json["shares"][0]
        self.assertEqual(len(trace["rights"]),13)
        self.assertTrue(trace["rights"]["下载原件"])
        self.assertFalse(trace["rights"]["上传"])
        self.assertEqual(post(self.other,"account/revoke",id=self.state()["sessions"][0]["id"]).status_code,404)

    def test_isolation_and_range(self):
        self.upload()
        for key,path in [("apps","apps/notes/install"),("gallery","gallery/uploads"),("assistant","assistant/search")]:
            self.ok("ops/config",key=key,value=0)
            self.assertEqual(post(self.c,path).status_code,503)
        data=self.c.get("/api/state?assistant=1&gallery=1").json
        self.assertFalse(data["apps"]["entries"])
        self.assertNotIn("gallery",data)
        self.assertNotIn("assistant",data)
        with self.c.get("/api/download/1",headers={"Range":"bytes=1-3"}) as r:
            self.assertEqual(r.status_code,206)
            self.assertEqual(r.data,b"ell")
        with self.c.get("/api/download/1",headers={"Range":"bytes=11-"}) as r:
            self.assertEqual(r.status_code,416)
            self.assertEqual(r.headers["Content-Range"],"bytes */5")
        self.ok("ops/config",key="assistant",value=1)
        self.assertIn("assistant",self.c.get("/api/state?assistant=1").json)
        self.assertEqual(post(self.c,"ops/config",key="files",value=0).status_code,400)

    def test_corruption_and_shared_references(self):
        self.upload()
        self.ok("shares",name="duplicate")
        self.ok("files/1/copy",sid=2)
        self.ok("jobs/snapshot",sid=1)
        protection.tick(self.root)
        self.ok("files/1/trash")
        check=self.inspect()
        self.assertEqual(check["objects"],1)
        self.assertEqual(check["references"],{"文件":1,"快照":1,"回收站":1})
        obj=next((self.root/"objects").iterdir())
        obj.write_bytes(b"wrong")
        self.assertEqual(self.inspect()["errors"],{"摘要不符":1})
        self.assertEqual(obj.read_bytes(),b"wrong")
        obj.unlink()
        self.assertEqual(self.inspect()["errors"],{"缺失或链接":1})
        self.assertTrue(self.state()["ops"]["alerts"])

    def test_versions_and_offline_report(self):
        self.ok("library/samples")
        self.assertEqual(self.inspect()["references"]["历史"],3)
        self.ok("pools",name="simulation",volume="simulation",quota=1,disk=["SIM-A"])
        self.ok("shares",name="local",pool=2)
        self.ok("files/1/copy",sid=3)
        self.ok("simulation/SIM-A",online=0)
        self.assertEqual(self.inspect()["errors"],{"存储池离线":1})
        self.ok("simulation/SIM-A",online=1)
        self.assertEqual(self.inspect()["issues"],0)

    def test_alert_lifecycle_and_diagnostics(self):
        self.upload()
        self.ok("ops/config",key="ups",value=15)
        self.assertEqual(self.state()["ops"]["alerts"][0]["code"],"ups-low")
        self.ok("ops/ack",code="all")
        self.assertTrue(self.state()["ops"]["alerts"][0]["ack"])
        self.ok("ops/config",key="ups",value=100)
        self.assertFalse(self.state()["ops"]["alerts"])
        self.ok("ops/config",key="ups",value=15)
        self.assertIsNone(self.state()["ops"]["alerts"][0]["ack"])
        self.inspect()
        with self.c.get("/api/ops/diagnostics") as r:
            self.assertTrue(r.json["checks"])
            for value in ("tester","private.txt","nonce","password","hello",str(self.root)):
                self.assertNotIn(value,r.get_data(as_text=True))

    def deliver(self):
        f=self.upload()
        self.guest()
        self.ok("tickets",recipient="reader",ttl=600,uses=1,fid=1,sid=1,sha=f["sha"])
        return self.state()["tickets"][0]["id"]

    def test_delivery_single_use(self):
        key=self.deliver()
        url=f"tickets/{key}/receive"
        self.assertEqual(post(self.c,url).status_code,403)
        with post(self.other,url) as response:
            self.assertEqual(response.data,b"hello")
        self.assertEqual(post(self.other,url).status_code,410)
        self.assertFalse(self.state()["tickets"])

    def test_delivery_revoked_after_content_change(self):
        key=self.deliver()
        stamp=self.c.get("/api/library/1").json["stamp"]
        self.ok("library/1/edit",text="replacement",stamp=stamp)
        self.assertEqual(post(self.other,f"tickets/{key}/receive").status_code,410)

    def test_delivery_revoke_regrant(self):
        key=self.deliver()
        self.ok("access",sid=1,uid=2,mode="none")
        self.ok("access",sid=1,uid=2,mode="read")
        self.login("reader")
        self.assertEqual(post(self.other,f"tickets/{key}/receive").status_code,410)
        self.assertFalse(self.state(self.other)["tickets"])

    def test_offline_cli_and_clean_backup(self):
        self.deliver()
        self.ok("jobs/backup",sid=1)
        protection.tick(self.root)
        target=self.root.parent/"restored"
        snapshot(self.root,target)
        with closing(sqlite3.connect(target/"nas.db")) as db:
            for table in ("web_sessions","tickets","login_errors"):
                self.assertEqual(db.execute("SELECT count(*) FROM "+table).fetchone()[0],0)
        cmd=[sys.executable,"-X","utf8","-m","src.operations",str(target)]
        result=subprocess.run(cmd,capture_output=True,check=True)
        self.assertEqual(json.loads(result.stdout)["archives"],1)
        next((target/"archives").glob("*.zip")).write_bytes(b"damaged")
        result=subprocess.run(cmd,capture_output=True)
        self.assertEqual(result.returncode,1)
        self.assertEqual(json.loads(result.stdout)["invalid_archives"],1)

    def test_upgrade_preserves_files(self):
        self.upload()
        self.guest()
        with closing(sqlite3.connect(self.root/"nas.db")) as db:
            for table in ("web_sessions","acknowledged","tickets","inspections","login_errors","options","direct_acl","teams","membership","team_acl"):
                db.execute("DROP TABLE "+table)
            db.commit()
        self.other=create_app(self.root).test_client()
        self.login()
        with self.other.get("/api/download/1") as r:
            self.assertEqual(r.data,b"hello")
        self.assertIn("ops",self.state(self.other))
        self.assertEqual(self.other.get("/api/state?users=1").json["direct"][0]["mode"],"read")
        self.assertIn("/api/download/{fid}",self.other.get("/api/openapi.json").json["paths"])

