"""Application snapshots, portable share archives and a single SQLite-backed worker."""
import hashlib
import json
import logging
import re
import secrets
import sqlite3
import threading
import time
import zipfile
from contextlib import ExitStack, closing, contextmanager
from pathlib import Path

from flask import abort, g, jsonify, request, send_file
from werkzeug.exceptions import HTTPException

from src import storage
from src import transfers
from src import operations
from src import accounts
from src import recovery

SCHEMA = """
CREATE TABLE IF NOT EXISTS points(
 id INTEGER PRIMARY KEY AUTOINCREMENT,sid INTEGER,source TEXT,kind TEXT,created INTEGER,
 auto INTEGER,manifest TEXT,archive TEXT,bytes INTEGER,count INTEGER);
CREATE TABLE IF NOT EXISTS plans(sid INTEGER PRIMARY KEY,period INTEGER,keep INTEGER,due INTEGER);
CREATE TABLE IF NOT EXISTS jobs(
 id INTEGER PRIMARY KEY AUTOINCREMENT,op TEXT,sid INTEGER,source TEXT,actor TEXT,auto INTEGER,
 point INTEGER,pid INTEGER,target TEXT,selection INTEGER,status TEXT,detail TEXT,created INTEGER,
 finished INTEGER,done INTEGER DEFAULT 0,total INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS job_queue ON jobs(status,id);
""" + recovery.SCHEMA
LABELS = {"drill": "恢复演练", "snapshot": "创建快照", "backup": "创建备份", "restore": "恢复文件", "verify": "校验备份", "scrub": "完整性巡检"}
MAX_BYTES = 128 * storage.MIB
MAX_COUNT = 2000
MAX_META = 2 * storage.MIB
INTERVALS = (60, 3600, 86400)
NOCASE = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")
LOG = logging.getLogger(__name__)


def now():
    return int(time.time())


def check(condition, message):
    if not condition:
        raise ValueError(message)


def archive_path(root, token):
    check(re.fullmatch("[a-f0-9]{32}", token or ""), "备份标识无效")
    folder = root / "archives"
    path = folder / (token + ".zip")
    check(path.resolve() == path and not path.is_symlink(), "备份路径异常")
    return path


def point(db, key):
    p = db.execute("SELECT * FROM points WHERE id=?", (key,)).fetchone()
    if not p:
        abort(404)
    return p


def add_point(db, sid, source, kind, auto, items, token=None):
    db.execute("""INSERT INTO points(sid,source,kind,created,auto,manifest,archive,bytes,count)
                  VALUES(?,?,?,?,?,?,?,?,?)""",
               (sid, source, kind, now(), auto, json.dumps(items, ensure_ascii=False),
                token, sum(i["size"] for i in items), len(items)))


def archive_capacity(db, size):
    if storage.demo():
        used = db.execute("SELECT coalesce(sum(bytes),0) FROM points WHERE archive IS NOT NULL").fetchone()[0]
        check(used + size <= 384 * storage.MIB, "演示备份空间不足，请先下载并移除旧备份")


def verify(z, progress, expected=None):
    """Read only numbered members. Never extract client filenames to the host."""
    infos = z.infolist()
    check(1 <= len(infos) <= MAX_COUNT + 1 and
          all(i.compress_type == zipfile.ZIP_STORED and not i.flag_bits & 1 for i in infos),
          "仅支持屿存生成的未压缩备份")
    check(infos[0].filename == "manifest.json" and infos[0].file_size <= MAX_META,
          "缺少有效备份清单")
    meta = json.loads(z.read(infos[0]))
    check(isinstance(meta, dict) and meta.get("format") == "yucun-1", "无法识别备份版本")
    items = meta.get("files")
    check(isinstance(items, list) and 0 < len(items) == len(infos) - 1, "文件数量不符")
    if expected is not None:
        check(items == expected, "备份清单已变化")
    seen = set()
    total = 0
    for n, item in enumerate(items):
        info = infos[n+1]
        check(isinstance(item, dict) and set(item) == {"name", "size", "sha"}, "文件信息异常")
        title = item["name"]
        check(isinstance(title, str) and title.strip() == title and title not in ("", ".", "..")
              and len(title.encode()) <= 240 and title.isprintable()
              and not any(c in '/\\:*?"<>|' for c in title) and title.translate(NOCASE) not in seen,
              "文件名无效或重复")
        seen.add(title.translate(NOCASE))
        check(info.filename == f"files/{n}" and type(item["size"]) is int
              and info.file_size == info.compress_size == item["size"], "备份内容不完整")
        total += info.file_size
        check(total <= MAX_BYTES, "备份超过 128 MiB")
        with z.open(info) as f:
            check(hashlib.file_digest(f, "sha256").hexdigest() == item["sha"],
                  f"校验失败 · {title}")
        progress(n+1, len(items))
    return items


def enqueue(db, op, actor, sid=None, source=None, auto=0, ref=None, pid=None, target=None, selection=None):
    if db.execute("SELECT count(*) FROM jobs WHERE status='queued'").fetchone()[0] >= 32:
        abort(409, "任务队列已满，请稍后重试")
    return db.execute("""INSERT INTO jobs(op,actor,sid,source,auto,point,pid,target,selection,
        status,detail,created) VALUES(?,?,?,?,?,?,?,?,?,'queued','等待执行',?)""",
        (op, actor, sid, source, auto, ref, pid, target, selection, now())).lastrowid


def schedule(db, ts):
    for plan in db.execute("""SELECT plans.*,shares.name FROM plans JOIN shares ON shares.id=plans.sid
                              WHERE due<=? ORDER BY due""", (ts,)).fetchall():
        pending = db.execute("""SELECT 1 FROM jobs WHERE sid=? AND op='snapshot'
                            AND status IN ('queued','running')""", (plan["sid"],)).fetchone()
        if not pending:
            if db.execute("SELECT count(*) FROM jobs WHERE status='queued'").fetchone()[0] >= 32:
                break
            enqueue(db, "snapshot", "定时计划", plan["sid"], plan["name"], 1)
        db.execute("UPDATE plans SET due=? WHERE sid=?", (ts + plan["period"], plan["sid"]))


def finish(db, job, status, message):
    db.execute("UPDATE jobs SET status=?,detail=?,finished=? WHERE id=?",
               (status, message, now(), job["id"]))
    db.execute("INSERT INTO events(actor,action,target,ts) VALUES(?,?,?,?)",
               (job["actor"], LABELS[job["op"]] + ("失败" if status == "failed" else "完成"),
                job["target"] or job["source"], now()))
    db.commit()


@contextmanager
def staged(path):
    with path.open("xb"):
        pass
    try:
        yield path
    except Exception:
        path.unlink(missing_ok=True)
        raise


def capture(root, db, job, stack, progress):
    sid = job["sid"]
    folder = storage.objects(root, storage.share_pool(db, sid))
    items = [dict(r) for r in db.execute("""SELECT name,size,sha,blob FROM files
                         WHERE sid=? AND deleted=0 ORDER BY id""", (sid,))]
    check(items, "共享中没有可保护的文件")
    token = None
    if job["op"] == "backup":
        total = sum(i["size"] for i in items)
        check(total <= MAX_BYTES and len(items) <= MAX_COUNT, "备份限 128 MiB、2000 个文件")
        archive_capacity(db, total)
        token = secrets.token_hex(16)
        path = archive_path(root, token)
        path.parent.mkdir(mode=0o700, exist_ok=True)
        blobs = [i.pop("blob") for i in items]
        meta = json.dumps(dict(format="yucun-1", files=items), ensure_ascii=False).encode()
        check(len(meta) <= MAX_META, "清单过大")
        stack.enter_context(staged(path))
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("manifest.json", meta)
            for n, blob in enumerate(blobs):
                z.write(folder / blob, f"files/{n}")
                progress(n+1, 2*len(items))
        with zipfile.ZipFile(path) as z:
            verify(z, lambda n, count: progress(count+n, 2*count), items)
    else:
        for i in items:
            check((folder / i["blob"]).stat().st_size == i["size"], "源文件大小异常")
        progress(len(items), len(items))
    db.execute("BEGIN IMMEDIATE")
    if token:
        archive_capacity(db, total)
    add_point(db, sid, job["source"], job["op"], job["auto"], items, token)
    if job["auto"]:
        plan = db.execute("SELECT keep FROM plans WHERE sid=?", (sid,)).fetchone()
        if plan:
            db.execute("""DELETE FROM points WHERE id IN (
                SELECT id FROM points WHERE sid=? AND auto=1 AND id NOT IN (SELECT point FROM point_locks) ORDER BY id DESC LIMIT -1 OFFSET ?)
                AND id NOT IN (SELECT point FROM jobs WHERE point IS NOT NULL
                               AND status IN ('queued','running'))""", (sid, plan[0]))
    return f"已保存 {len(items)} 个文件"


def recover(root, db, job, stack, progress):
    p = point(db, job["point"])
    items = json.loads(p["manifest"])
    z = None
    if p["archive"]:
        z = stack.enter_context(zipfile.ZipFile(archive_path(root, p["archive"])))
        if job["op"] == "verify":
            verify(z, progress, items)
            return f"{len(items)} 个文件校验通过"
    else:
        folder = storage.objects(root, storage.share_pool(db, p["sid"]))
    selected = recovery.selected(db, job, items)
    check(selected, "未选择有效的文件版本")
    dest = storage.pool(db, job["pid"])
    increase = sum(i["size"] for _, i in selected)
    storage.check_quota(db, dest, increase)
    rows = []
    for index, (n, i) in enumerate(selected):
        with (z.open(f"files/{n}") if z else recovery.source(folder, i)) as src:
            obj = stack.enter_context(storage.store(root, dest, src, i["sha"]))
        check(obj[1] == i["size"], "文件长度校验失败")
        rows.append((i["name"], *obj, now()))
        progress(index+1, len(selected))
    db.execute("BEGIN IMMEDIATE")
    dest = storage.pool(db, job["pid"])
    storage.objects(root, dest)
    storage.check_quota(db, dest, increase)
    sid = db.execute("INSERT INTO shares(name,pool) VALUES(?,?)",
                     (job["target"], dest["id"])).lastrowid
    db.executemany("INSERT INTO files(sid,name,blob,size,sha,mtime) VALUES(?,?,?,?,?,?)",
                   [(sid, *r) for r in rows])
    return f"已恢复 {len(rows)} 个文件到 {job['target']}"


def tick(root, ts=None):
    # Match create_app and worker when Windows TEMP uses a short path alias.
    root = Path(root).resolve()
    with closing(sqlite3.connect(root / "nas.db", timeout=10)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN IMMEDIATE")
        transfers.expire(db)
        if db.execute("SELECT count(*) FROM jobs WHERE status='queued'").fetchone()[0] < 32:
            schedule(db, ts or now())
        job = db.execute("SELECT * FROM jobs WHERE status='queued' ORDER BY id LIMIT 1").fetchone()
        if not job:
            db.commit()
            return False
        db.execute("UPDATE jobs SET status='running',detail='执行中' WHERE id=?", (job["id"],))
        db.commit()

        def progress(done, total):
            if done == total or done % max(1, total // 50) == 0:
                db.execute("UPDATE jobs SET done=?,total=? WHERE id=?", (done, total, job["id"]))
                db.commit()

        try:
            with ExitStack() as stack:
                fn = capture if job["op"] in ("backup", "snapshot") else recover
                if job["op"] == "scrub":
                    fn = operations.scrub
                elif job["op"] == "drill":
                    fn = recovery.drill
                message = fn(root, db, job, stack, progress)
                finish(db, job, "done", message)
        except Exception as err:
            db.rollback()
            message = failure(err)
            finish(db, job, "failed", message)
        return True


def failure(err):
    if isinstance(err, HTTPException):
        return err.description
    if isinstance(err, sqlite3.IntegrityError):
        return "共享名称已存在，请换一个名称"
    if isinstance(err, (zipfile.BadZipFile, EOFError, UnicodeError, json.JSONDecodeError)):
        return "备份包损坏或格式不正确"
    if isinstance(err, ValueError):
        return str(err)
    if isinstance(err, OSError):
        return "文件不可用，请检查存储池和备份包"
    LOG.exception("任务执行异常")
    return "执行失败，请检查服务日志"


@contextmanager
def worker(root):
    root = Path(root).resolve()
    stop = threading.Event()
    with closing(sqlite3.connect(root / "nas.db")) as db:
        db.execute("""UPDATE jobs SET status='failed',detail='服务中断，请重新提交',finished=?
                      WHERE status='running'""", (now(),))
        db.commit()

    def loop():
        while not stop.is_set():
            try:
                if tick(root):
                    continue
            except Exception:
                LOG.exception("调度失败")
            stop.wait(1)

    thread = threading.Thread(target=loop, name="protection-worker", daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join()


def summary(db):
    def rows(sql, args=()):
        return [dict(r) for r in db.execute(sql, args)]
    ts = now()
    points = rows("""SELECT id,sid,source,kind,created,auto,bytes,count,
                     (SELECT note FROM point_locks WHERE point=points.id) AS locked,
                     (SELECT status FROM jobs WHERE point=points.id AND op='drill'
                      ORDER BY id DESC LIMIT 1) AS drill
                     FROM points ORDER BY id DESC""")
    jobs = rows("SELECT * FROM jobs ORDER BY id DESC LIMIT 100")
    events = rows("""SELECT CAST((?-ts)/60 AS INTEGER) AS age,count(*) AS amount
                     FROM events WHERE ts>? GROUP BY age""", (ts, ts-600))
    counts = {r["age"]: r["amount"] for r in events}
    return dict(points=points, jobs=jobs, plans=rows("SELECT * FROM plans"),
                activity=[counts.get(i, 0) for i in range(9,-1,-1)], sampled=ts)


def install(app, root, admin, audit, name):
    recovery.install(app, admin, audit, point)

    @app.post("/api/plan")
    def plan():
        admin()
        sid = request.form["sid"]
        s = g.db.execute("SELECT * FROM shares WHERE id=?", (sid,)).fetchone()
        if not s:
            abort(404)
        period = request.form.get("period", type=int)
        keep = request.form.get("keep", type=int)
        if period == 0:
            g.db.execute("DELETE FROM plans WHERE sid=?", (sid,))
            return audit("关闭定时快照", s["name"])
        allowed = (10, *INTERVALS) if storage.demo() else INTERVALS
        if period not in allowed or keep not in (3, 7, 14):
            abort(400, "快照周期或保留数量无效")
        g.db.execute("INSERT OR REPLACE INTO plans VALUES(?,?,?,?)", (sid, period, keep, now()+period))
        return audit("设置定时快照", f"{s['name']} / {period} 秒 / {keep} 份")

    @app.post("/api/jobs/<op>")
    def submit(op):
        admin()
        if op not in LABELS:
            abort(404)
        args = {}
        picks = []
        if op == "scrub":
            if g.db.execute("SELECT 1 FROM jobs WHERE op='scrub' AND status IN ('queued','running')").fetchone():
                abort(409, "已有巡检在队列中")
            args.update(source="共享、历史、图库与快照")
        elif op in ("snapshot", "backup"):
            s = g.db.execute("SELECT * FROM shares WHERE id=?", (request.form["sid"],)).fetchone()
            if not s:
                abort(404)
            args.update(sid=s["id"], source=s["name"])
        else:
            p = point(g.db, request.form["point"])
            args.update(ref=p["id"], source=p["source"], sid=p["sid"])
            if op == "restore":
                pid = storage.pool(g.db, request.form["pool"])["id"]
                target = name(request.form["name"])
                if g.db.execute("SELECT 1 FROM shares WHERE name=?", (target,)).fetchone():
                    abort(409, "请输入未使用的新共享名称")
                picks = recovery.indices(p["count"])
                index = request.form.get("selection", "")
                if index and (not index.isdecimal() or len(index) > 8 or int(index) >= p["count"]):
                    abort(400, "请选择有效文件")
                args.update(pid=pid, target=target, selection=int(index) if index else None)
                if picks:
                    # Do not silently restore everything if a queued selection is lost.
                    args["selection"] = -1
            elif op == "drill":
                if p["bytes"] > MAX_BYTES:
                    abort(400, "演练限 128 MiB")
                if g.db.execute("""SELECT 1 FROM jobs WHERE point=? AND op='drill'
                                   AND status IN ('queued','running')""", (p["id"],)).fetchone():
                    abort(409, "此恢复点已安排演练")
            elif not p["archive"]:
                abort(400, "只能校验备份包")
        key = enqueue(g.db, op, g.user["name"], **args)
        if picks:
            g.db.execute("INSERT INTO recovery_items VALUES(?,?)", (key,json.dumps(picks)))
        audit("提交" + LABELS[op], args["source"])
        return jsonify(ok=True, job=key)

    @app.post("/api/cancel/<int:key>")
    def cancel(key):
        admin()
        if not g.db.execute("""UPDATE jobs SET status='cancelled',finished=?,detail='管理员已取消'
                               WHERE id=? AND status='queued'""", (now(), key)).rowcount:
            abort(409, "仅可取消等待中的任务")
        return audit("取消任务", f"#{key}")

    @app.get("/api/points/<int:key>")
    def details(key):
        admin()
        items = json.loads(point(g.db, key)["manifest"])
        return jsonify(files=[dict(name=i["name"], size=i["size"], sha=i["sha"]) for i in items])

    @app.get("/api/points/<int:key>/download")
    def download_archive(key):
        admin()
        p = point(g.db, key)
        if not p["archive"]:
            abort(404)
        return send_file(archive_path(root, p["archive"]), as_attachment=True,
                         download_name=f"yucun-{p['created']}-{key}.zip")

    @app.post("/api/remove/<int:key>")
    def remove_point(key):
        admin()
        p = point(g.db, key)
        if g.db.execute("""SELECT id FROM jobs WHERE point=? AND status IN ('queued','running')""",
                        (key,)).fetchone():
            abort(409, "任务正在使用此恢复点")
        if g.db.execute("SELECT 1 FROM point_locks WHERE point=?", (key,)).fetchone():
            abort(409, "请先解锁恢复点")
        g.db.execute("DELETE FROM points WHERE id=?", (key,))
        if p["archive"]:
            archive_path(root, p["archive"]).unlink(missing_ok=True)
        return audit("移除恢复点", f"#{key} {p['source']}")

    @app.post("/api/import")
    def import_archive():
        admin()
        request.max_content_length = 132 * storage.MIB
        f = request.files["file"]
        token = secrets.token_hex(16)
        path = archive_path(root, token)
        path.parent.mkdir(mode=0o700, exist_ok=True)
        try:
            with staged(path):
                f.save(path)
                with zipfile.ZipFile(path) as z:
                    items = verify(z, lambda *_: None)
                # Eliminate padding, unused entries and extra fields from imported archives.
                with zipfile.ZipFile(path) as src, zipfile.ZipFile(path.with_suffix(".tmp"), "x") as dst:
                    dst.writestr("manifest.json", json.dumps(
                        dict(format="yucun-1", files=items), ensure_ascii=False).encode())
                    for n in range(len(items)):
                        key = f"files/{n}"
                        with src.open(key) as reader, dst.open(key, "w") as writer:
                            while chunk := reader.read(storage.MIB):
                                writer.write(chunk)
                path.with_suffix(".tmp").replace(path)
                g.db.execute("BEGIN IMMEDIATE")
                accounts.recheck()
                archive_capacity(g.db, sum(i["size"] for i in items))
                add_point(g.db, None, "外部导入", "backup", 0, items, token)
                return audit("导入并校验备份", f"{len(items)} 个文件")
        except (ValueError, zipfile.BadZipFile, EOFError, RecursionError, NotImplementedError):
            abort(400, "备份格式或校验错误，请使用屿存导出的原始 ZIP 包")
        finally:
            path.with_suffix(".tmp").unlink(missing_ok=True)

