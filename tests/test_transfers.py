"""Synthetic files only. Exercise the API across clients, sessions and restarts."""
import hashlib
import io
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
import zipfile
from contextlib import closing

from app import create_app
from src.backup import snapshot
from src import protection
from src import transfers
from tests.test_app import post

CHUNK = transfers.CHUNK


def sha(data):
    return hashlib.sha256(data).hexdigest()


class TransferTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, NAS_PROFILE="demo", NAS_VOLUMES="invalid")
        env.start()
        self.addCleanup(env.stop)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "nas"
        self.app = create_app(self.root)
        self.app.testing = True
        self.web = self.app.test_client()
        self.other = self.app.test_client()
        self.password = "test-transfer"
        self.ok("setup", name="admin", password=self.password)
        self.data = b"A"*CHUNK+b"last"
        self.sid = 1

    def ok(self, path, **fields):
        r = post(self.web, path, **fields)
        self.assertEqual(r.status_code, 200, r.json)
        return r.json

    def grant(self, mode="write"):
        self.ok("users", name="reader", role="member", password=self.password)
        self.ok("access", sid=self.sid, uid=2, mode=mode)
        post(self.other, "login", name="reader", password=self.password)

    def state(self, client=None):
        return (client or self.web).get("/api/state?transfers=1").json

    def begin(self, data=None, title="海岛.bin", uid=1, policy="keep"):
        data = self.data if data is None else data
        r = post(self.web if uid == 1 else self.other, "transfers/start", uid=uid, name=title,
                 size=len(data), sid=self.sid, sha=sha(data), policy=policy)
        self.assertEqual(r.status_code, 200, r.json)
        return r.json

    def part(self, token, pos=0, data=None, uid=1):
        if data is None:
            data = self.data[pos:pos+CHUNK]
        return post(self.web if uid == 1 else self.other, f"transfers/{token}/chunk", uid=uid, offset=pos,
                    chunk=(io.BytesIO(data), "part"))

    def finish(self, token, policy="keep", uid=1):
        return post(self.web if uid == 1 else self.other, f"transfers/{token}/finish", uid=uid, policy=policy)

    def count(self, table):
        with closing(sqlite3.connect(self.root/"nas.db")) as db:
            return db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]

    def test_restart_resume_and_idempotent_completion(self):
        token = self.begin()["token"]
        self.assertEqual(self.part(token).json["offset"], CHUNK)
        self.assertFalse(self.state()["files"])
        self.assertEqual(self.finish(token).status_code, 409)
        self.web = create_app(self.root).test_client()
        self.ok("login", name="admin", password=self.password)
        self.assertEqual(self.begin(), dict(status="resume", token=token, offset=CHUNK))
        self.assertEqual(self.part(token, CHUNK).json["offset"], len(self.data))
        done = self.finish(token).json
        self.assertEqual(done["status"], "done")
        self.assertEqual(done, self.finish(token).json)
        self.assertEqual(len(self.state()["files"]), 1)
        self.assertEqual(self.count("transfer_chunks"), 0)
        with self.web.get("/api/download/1") as r:
            self.assertEqual(r.data, self.data)
        self.ok("transfers/clear", uid=1)
        self.assertFalse(self.state()["transfers"]["items"])
        self.assertEqual(len(self.state()["files"]), 1)

    def test_out_of_order_replays_and_bad_lengths(self):
        token = self.begin()["token"]
        self.assertEqual(self.part(token, CHUNK).status_code, 409)
        self.assertEqual(self.part(token, data=b"bad").status_code, 400)
        self.assertEqual(self.part(token).json["offset"], CHUNK)
        self.assertEqual(self.part(token).json["offset"], CHUNK)
        self.assertEqual(self.part(token, data=b"B"*CHUNK).status_code, 409)
        self.assertEqual(self.count("transfer_chunks"), 1)
        self.assertEqual(self.part(token, CHUNK, b"last!").status_code, 400)
        self.ok(f"transfers/{token}/cancel", uid=1)
        self.assertEqual(self.count("transfer_chunks"), 0)
        self.assertEqual(self.finish(token).status_code, 404)

    def test_file_larger_than_direct_upload_limit(self):
        self.data = b"".join(bytes([n])*CHUNK for n in range(34))
        token = self.begin()["token"]
        for offset in range(0, len(self.data), CHUNK):
            self.assertEqual(self.part(token, offset).json["offset"], offset+CHUNK)
        self.assertEqual(self.finish(token).status_code, 200)
        with self.web.get("/api/download/1") as response:
            self.assertEqual(response.data, self.data)

    def test_failed_integrity_cleans_partial_data_and_object(self):
        token = self.begin(b"right")["token"]
        self.part(token, data=b"wrong")
        self.assertEqual(self.finish(token).status_code, 422)
        self.assertFalse(self.state()["files"])
        self.assertFalse(list((self.root/"objects").iterdir()))
        self.assertEqual(self.count("transfer_chunks"), 0)
        self.assertEqual(self.count("transfers"), 0)

    def test_collision_at_commit_and_empty_file(self):
        token = self.begin(b"", "手册.md")["token"]
        self.ok("upload", sid=1, file=(io.BytesIO(b"keep"), "手册.md"))
        self.assertEqual(self.finish(token).json["name"], "手册 (2).md")
        self.assertEqual(self.begin(b"other", "手册.md", policy="skip")["status"], "skipped")
        self.assertEqual(len(self.state()["files"]), 2)
        with self.web.get("/api/download/1") as r:
            self.assertEqual(r.data, b"keep")
        title = "星"*78+".txt"
        for i in range(2):
            result = self.finish(self.begin(b"", title)["token"])
            self.assertEqual(result.status_code, 200)
            self.assertLessEqual(len(result.json["name"].encode()), 240)

    def test_owner_binding_and_revocation(self):
        self.grant()
        token = self.begin(uid=2)["token"]
        self.assertEqual(self.part(token, uid=2).status_code, 200)
        self.assertFalse(self.state()["transfers"]["items"])
        self.assertEqual(self.part(token, CHUNK).status_code, 404)
        self.assertEqual(self.finish(token).status_code, 404)
        self.assertEqual(post(self.web, f"transfers/{token}/cancel", uid=2).status_code, 403)
        self.ok("access", sid=1, uid=2, mode="read")
        self.assertEqual(self.finish(token, uid=2).status_code, 401)
        post(self.other, "login", name="reader", password=self.password)
        self.assertEqual(self.part(token, CHUNK, uid=2).status_code, 404)
        self.assertEqual(post(self.other, "transfers/start", uid=2, sid=1, name="test", size=1,
                              sha=sha(b"a"), policy="keep").status_code, 403)
        self.assertEqual(self.count("transfer_chunks"), 0)
        self.assertFalse(self.state()["files"])

    def test_offline_and_quota_rechecked(self):
        self.ok("pools", volume="simulation", name="测试池", quota=1, disk=["SIM-A"])
        self.ok("shares", name="测试", pool=2)
        self.sid = 2
        token = self.begin()["token"]
        self.part(token)
        self.ok("simulation/SIM-A", online=0)
        self.assertEqual(self.part(token, CHUNK).status_code, 503)
        self.ok("simulation/SIM-A", online=1)
        self.assertEqual(self.part(token, CHUNK).status_code, 200)
        self.ok("upload", sid=2, file=(io.BytesIO(b"1"*CHUNK), "占用.bin"))
        self.assertEqual(self.finish(token).status_code, 409)
        self.assertEqual(self.count("transfer_chunks"), 2)
        self.ok("pools/2/quota", quota=2)
        self.assertEqual(self.finish(token).status_code, 200)

    def test_limits_and_unknown_fields(self):
        args = dict(uid=1, sid=1, name="x", size=1, sha=sha(b"1"), policy="keep")
        for change in [dict(size=-1), dict(size=transfers.LIMIT+1), dict(sha="no"),
                       dict(policy="replace"), dict(name="../path")]:
            self.assertEqual(post(self.web, "transfers/start", **(args|change)).status_code, 400)
        for i in range(12):
            self.begin(b"1", f"{i}.bin")
        self.assertEqual(post(self.web, "transfers/start", **args).status_code, 409)
        self.assertEqual(self.count("transfers"), 12)

    def test_backup_excludes_staging_and_expiry(self):
        token = self.begin()["token"]
        self.part(token)
        copy = self.root.parent/"restore"
        snapshot(self.root, copy)
        with closing(sqlite3.connect(copy/"nas.db")) as db:
            for table in ("transfers", "transfer_chunks"):
                self.assertFalse(db.execute(f"SELECT * FROM {table}").fetchall())
        with closing(sqlite3.connect(self.root/"nas.db")) as db:
            db.execute("UPDATE transfers SET updated=0")
            db.commit()
        self.assertEqual(self.finish(token).status_code, 410)
        protection.tick(self.root)
        self.assertEqual(self.count("transfer_chunks"), 0)

    def test_download_selection_and_isolation(self):
        self.grant("read")
        self.ok("shares", name="私有")
        refs = []
        for title, sid, data in [("手册.txt", 1, b"one"), ("CON.txt", 1, b"two"), ("秘密", 2, b"hidden")]:
            self.ok("upload", sid=sid, file=(io.BytesIO(data), title))
            refs.append(f"{len(refs)+1}:{sha(data)}")

        def archive(items, sid=1):
            return post(self.other, "transfers/archive", uid=2, sid=sid, ref=items)

        self.assertEqual(archive(refs).status_code, 409)
        self.assertEqual(archive([refs[2]], 2).status_code, 403)
        self.assertEqual(archive([refs[0]]*2).status_code, 409)
        self.assertEqual(archive([refs[0]]*51).status_code, 400)
        self.assertEqual(archive(["1:"+sha(b"wrong")]).status_code, 409)
        with archive(refs[:2]) as r:
            self.assertEqual(r.status_code, 200)
            with zipfile.ZipFile(io.BytesIO(r.data)) as z:
                self.assertEqual(z.namelist(), ["手册.txt", "_CON.txt"])
                self.assertEqual(z.read("手册.txt"), b"one")
                self.assertEqual(z.read("_CON.txt"), b"two")
        self.ok("files/2/trash")
        self.assertEqual(archive(refs[:2]).status_code, 409)

    def test_tampered_download_aborts(self):
        self.ok("upload", sid=1, file=(io.BytesIO(b"one"), "file"))
        next((self.root/"objects").iterdir()).write_bytes(b"two")
        self.assertEqual(post(self.web, "transfers/archive", uid=1, sid=1, ref="1:"+sha(b"one")).status_code, 409)


if __name__ == "__main__":
    unittest.main()
