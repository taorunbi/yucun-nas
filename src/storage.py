"""Volume-bound object storage. Pool paths never come from HTTP."""
import hashlib
import json
import os
import secrets
import shutil
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path

from werkzeug.exceptions import BadRequest, Conflict, ServiceUnavailable


def demo():
    return not (sys.platform == "linux" and os.getenv("NAS_PROFILE") == "debian")


MIB = 1024**2
DRIVES = ("SIM-A", "SIM-B", "SIM-C")
DISK_SIZE = 64 * MIB
LOCAL_SIZE = 128 * MIB


def migrate(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS versions(
      id INTEGER PRIMARY KEY AUTOINCREMENT,fid INTEGER NOT NULL,blob TEXT NOT NULL,
      size INTEGER NOT NULL,sha TEXT NOT NULL,mtime INTEGER NOT NULL,
      saved INTEGER NOT NULL,pinned INTEGER DEFAULT 0,note TEXT DEFAULT '');
    CREATE INDEX IF NOT EXISTS file_versions ON versions(fid);
    CREATE TRIGGER IF NOT EXISTS save_old_content BEFORE UPDATE OF sha ON files
      WHEN OLD.sha<>NEW.sha AND NEW.deleted=0
      BEGIN
        INSERT INTO versions(fid,blob,size,sha,mtime,saved)
        VALUES(OLD.id,OLD.blob,OLD.size,OLD.sha,OLD.mtime,CAST(strftime('%s','now') AS INTEGER));
      END;
    """)
    db.execute("BEGIN IMMEDIATE")
    db.execute("""CREATE TABLE IF NOT EXISTS pools(
        id INTEGER PRIMARY KEY, name TEXT UNIQUE COLLATE NOCASE,
        volume TEXT NOT NULL, token TEXT UNIQUE, quota INTEGER NOT NULL)""")
    db.execute("INSERT OR IGNORE INTO pools VALUES(1,'默认存储池','local',NULL,0)")
    db.execute("""CREATE TABLE IF NOT EXISTS simulated(
               device TEXT PRIMARY KEY, pid INTEGER, online INTEGER NOT NULL DEFAULT 1)""")
    db.executemany("INSERT OR IGNORE INTO simulated(device) VALUES(?)", [(d,) for d in DRIVES])
    columns = {r[1] for r in db.execute("PRAGMA table_info(shares)")}
    if 'pool' not in columns:
        db.execute("ALTER TABLE shares ADD COLUMN pool INTEGER NOT NULL DEFAULT 1")
    if 'smb' not in columns:
        db.execute("ALTER TABLE shares ADD COLUMN smb INTEGER NOT NULL DEFAULT 0")
    db.commit()


def volumes(root):
    if demo():
        return {"local": root}
    mapping = json.loads(os.environ.get("NAS_VOLUMES", "{}"))
    if not isinstance(mapping, dict) or "local" in mapping:
        raise ValueError("NAS_VOLUMES 必须是别名到挂载点的映射，local 为保留名")
    result = {"local": root}
    for alias, value in mapping.items():
        path = Path(value)
        if not alias or not path.is_absolute() or path == root:
            raise ValueError("请指定有效的存储卷别名和绝对路径")
        result[alias] = path
    return result


def usage(db, pid):
    files = db.execute("""SELECT COALESCE(SUM(size),0) FROM files f JOIN shares s
                         ON f.sid=s.id WHERE s.pool=?""", (pid,)).fetchone()[0]
    files += db.execute("""SELECT COALESCE(SUM(v.size),0) FROM versions v
                        JOIN files f ON f.id=v.fid JOIN shares s ON f.sid=s.id
                        WHERE s.pool=?""", (pid,)).fetchone()[0]
    if pid == 1:
        files += db.execute("SELECT COALESCE(SUM(size),0) FROM photos").fetchone()[0]
    return files


def pool(db, pid):
    p = db.execute("SELECT * FROM pools WHERE id=?", (pid,)).fetchone()
    if not p:
        raise BadRequest("存储池不存在")
    result = dict(p)
    if p["volume"] == "simulation":
        members = [d for d in simulated_disks(db) if d["pid"] == p["id"]]
        online = sum(d["online"] for d in members)
        result.update(members=members, offline=not online, degraded=0 < online < len(members))
    return result


def share_pool(db, sid):
    row = db.execute("SELECT pool FROM shares WHERE id=?", (sid,)).fetchone()
    if not row:
        raise BadRequest("共享不存在")
    return pool(db, row[0])


def base(root, alias):
    if demo() and alias == "simulation":
        return root
    path = volumes(root).get(alias)
    if not path or (alias != "local" and not os.path.ismount(path)):
        raise ServiceUnavailable("存储卷未挂载，请检查设备和挂载点")
    return path


def objects(root, p):
    if "offline" in p.keys() and p["offline"]:
        raise ServiceUnavailable("模拟磁盘全部离线，存储池不可用")
    path = base(root, p["volume"])
    if p["id"] == 1:
        target = path / "objects"
    else:
        token = p["token"]
        if not token or len(token) != 32 or set(token) - set("0123456789abcdef"):
            raise ServiceUnavailable("存储池标识异常")
        target = path / "pools" / token / "objects"
    if not target.is_dir() or target.is_symlink() or target.resolve() != target:
        raise ServiceUnavailable("存储池离线，请核对挂载点和存储池标识")
    return target


def register(root, db, title, alias, quota, devices=()):
    if alias == "simulation":
        if not demo() or len(devices) not in (1, 2) or len(set(devices)) != len(devices):
            raise BadRequest("请选择一块模拟盘或两块不同的模拟盘")
        for device in devices:
            if device not in DRIVES or not db.execute(
                    "SELECT 1 FROM simulated WHERE device=? AND pid IS NULL AND online=1",
                    (device,)).fetchone():
                raise Conflict("模拟盘已被占用或离线")
        if quota > DISK_SIZE:
            raise BadRequest("配额不能超过模拟盘容量")
    elif devices:
        raise BadRequest("请先选择模拟磁盘模式")
    if db.execute("SELECT 1 FROM pools WHERE name=?", (title,)).fetchone():
        raise Conflict("存储池名称已存在")
    path = base(root, alias) / "pools"
    if path.resolve() != path:
        raise BadRequest("存储卷路径不能包含符号链接")
    token = secrets.token_hex(16)
    (path / token / "objects").mkdir(mode=0o700, parents=True)
    pid = db.execute("INSERT INTO pools(name,volume,token,quota) VALUES(?,?,?,?)",
                     (title, alias, token, quota)).lastrowid
    db.executemany("UPDATE simulated SET pid=? WHERE device=?", [(pid, d) for d in devices])


def simulated_disks(db):
    return [dict(r) for r in db.execute("SELECT * FROM simulated ORDER BY device")]


def capacity(root, db, p):
    if not demo():
        disk = shutil.disk_usage(objects(root, p))
        return disk.total, disk.free
    if p["volume"] == "simulation":
        return DISK_SIZE, max(0, DISK_SIZE - usage(db, p["id"]))
    used = sum(usage(db, r[0]) for r in db.execute("SELECT id FROM pools WHERE volume='local'"))
    return LOCAL_SIZE, max(0, LOCAL_SIZE - used)


def check_quota(db, p, increase):
    if demo() and increase > capacity(None, db, p)[1]:
        raise Conflict("模拟卷容量不足")
    if p["quota"] and usage(db, p["id"]) + increase > p["quota"]:
        raise Conflict("超出存储池配额，回收站也占用配额")


def report(root, db):
    result = []
    for row in db.execute("SELECT * FROM pools ORDER BY id"):
        p = pool(db, row["id"])
        p.update(used=usage(db, row["id"]), online=False)
        try:
            objects(root, p)
            total, free = capacity(root, db, p)
            p.update(free=free, total=total, online=True)
        except (OSError, ServiceUnavailable):
            pass
        del p["token"]
        result.append(p)
    return result


@contextmanager
def store(root, p, stream, expected=None):
    """Only call outside an uncommitted publication, or commit inside this block."""
    blob = secrets.token_hex(20)
    path = objects(root, p) / blob
    digest = hashlib.sha256()
    out = path.open("xb")
    try:
        with out:
            while chunk := stream.read(1024**2):
                out.write(chunk)
                digest.update(chunk)
            out.flush()
            os.fsync(out.fileno())
            size = out.tell()
        sha = digest.hexdigest()
        if expected is not None and sha != expected:
            raise Conflict("源文件校验失败，已取消操作")
        yield blob, size, sha
    except Exception:
        path.unlink(missing_ok=True)
        raise


def inventory():
    if demo():
        raise RuntimeError("演示模式禁止探测设备")
    cmd = ["lsblk", "-J", "-b", "-o", "NAME,TYPE,SIZE,MODEL,RO,STATE,MOUNTPOINTS"]
    raw = json.loads(subprocess.check_output(cmd, timeout=10, encoding="utf-8"))

    def mounts(d):
        yield from filter(None, d.get("mountpoints") or [])
        for child in d.get("children", []):
            yield from mounts(child)

    return [dict(device="/dev/" + d["name"], model=d["model"] or "—", size=int(d["size"]),
                 status="只读" if d["ro"] else d["state"] or "未知", mounts=sorted(set(mounts(d))))
            for d in raw["blockdevices"] if d["type"] == "disk"]


def arrays(sys_path=Path("/sys/block")):
    if demo():
        raise RuntimeError("演示模式禁止探测设备")
    result = []
    for md in sys_path.glob("md*/md"):
        def read(key):
            try:
                return (md / key).read_text().strip()
            except OSError:
                return "—"
        result.append(dict(device=md.parent.name, level=read("level"), state=read("array_state"),
                           degraded=read("degraded"), action=read("sync_action"),
                           progress=read("sync_completed")))
    return result

