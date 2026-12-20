"""Copy a verified NAS data directory to a new location."""
import argparse
import hashlib
import shutil
import sqlite3
import tempfile
import json
import zipfile
from contextlib import closing
from pathlib import Path
from src import storage
from src import protection
from src import applications
from src import gallery
from src import assistant
from src import transfers
from src import operations
from src import delivery


def snapshot(source, destination):
    src, dst = Path(source).resolve(), Path(destination).resolve()
    if dst.exists() or src in dst.parents or not (src / "nas.db").is_file():
        raise ValueError("源目录必须有效，目标需为源目录之外的全新路径")
    dst.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dst.parent) as temp:
        stage = Path(temp) / "data"
        (stage / "objects").mkdir(parents=True)
        with closing(sqlite3.connect((src / "nas.db").as_uri() + "?mode=ro", uri=True)) as db, \
                closing(sqlite3.connect(stage / "nas.db")) as out:
            db.backup(out)
            if out.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("数据库校验失败")
            out.row_factory = sqlite3.Row
            out.executescript(protection.SCHEMA)
            out.executescript(applications.SCHEMA)
            out.executescript(gallery.SCHEMA)
            out.executescript(assistant.SCHEMA)
            out.executescript(transfers.SCHEMA)
            out.executescript(operations.SCHEMA)
            out.executescript(delivery.SCHEMA)
            for table in ("web_sessions","login_errors","acknowledged","inspections","tickets"):
                out.execute("DELETE FROM "+table)
            out.execute("DELETE FROM options WHERE key='ups'")
            storage.migrate(out)
            out.execute("DELETE FROM photo_uploads")
            out.execute("DELETE FROM album_viewers")
            out.execute("DELETE FROM queries")
            out.execute("DELETE FROM transfers")
            out.execute("UPDATE jobs SET status='cancelled',detail='恢复后不重放' WHERE status IN ('queued','running')")
            out.execute("DELETE FROM plans")
            out.execute("UPDATE applications SET running=0,started=NULL,revision=lower(hex(randomblob(12)))")
            out.execute("DELETE FROM app_grants")
            for row in out.execute("SELECT archive,manifest FROM points WHERE kind='backup'"):
                target = protection.archive_path(stage, row["archive"])
                target.parent.mkdir(exist_ok=True)
                shutil.copyfile(protection.archive_path(src, row["archive"]), target)
                with zipfile.ZipFile(target) as archive:
                    protection.verify(archive, lambda *_: None, json.loads(row["manifest"]))
            # Backups are portable. Preserve logical pools, detach external volumes.
            for blob, sha, pid in out.execute("""SELECT DISTINCT f.blob,f.sha,s.pool
                        FROM files f JOIN shares s ON s.id=f.sid
                        UNION SELECT v.blob,v.sha,s.pool FROM versions v JOIN files f ON v.fid=f.id
                        JOIN shares s ON s.id=f.sid
                        UNION SELECT blob,sha,1 FROM photos
                        UNION
                        SELECT json_extract(j.value,'$.blob'), json_extract(j.value,'$.sha'),s.pool
                        FROM points p JOIN shares s ON s.id=p.sid, json_each(p.manifest) j
                        WHERE p.kind='snapshot'"""):
                if len(blob) != 40 or set(blob) - set("0123456789abcdef"):
                    raise ValueError("无效对象名")
                p = storage.pool(out, pid)
                folder = storage.objects(src, p)
                target = (stage if pid == 1 else stage / "pools" / p["token"]) / "objects" / blob
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(folder / blob, target)
                with target.open("rb") as f:
                    if hashlib.file_digest(f, "sha256").hexdigest() != sha:
                        raise ValueError(f"文件校验失败 {blob}")
            for p in out.execute("SELECT * FROM pools WHERE id!=1"):
                storage.objects(src, p)
                (stage / "pools" / p["token"] / "objects").mkdir(parents=True, exist_ok=True)
            out.execute("UPDATE pools SET volume='local' WHERE volume!='simulation'")
            out.execute("UPDATE shares SET smb=0")
            out.commit()
        stage.rename(dst)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="备份或恢复到新目录，逐文件校验 SHA-256")
    parser.add_argument("source")
    parser.add_argument("destination")
    args = parser.parse_args()
    snapshot(args.source, args.destination)
    print("校验通过", args.destination)

