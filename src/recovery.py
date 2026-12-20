"""Administrator recovery tools. No in-place writes or archive extraction."""
import hashlib
import json
import re
import tempfile
import zipfile
from pathlib import Path

from flask import abort, g, jsonify, request
from src import storage


SCHEMA = """
CREATE TABLE IF NOT EXISTS point_locks(point INTEGER PRIMARY KEY, note TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS recovery_items(job INTEGER PRIMARY KEY, indices TEXT NOT NULL);
CREATE TRIGGER IF NOT EXISTS locked_point BEFORE DELETE ON points
 WHEN EXISTS(SELECT 1 FROM point_locks WHERE point=OLD.id)
 BEGIN SELECT RAISE(ABORT,'protected point'); END;
CREATE TRIGGER IF NOT EXISTS clear_recovery_items AFTER UPDATE OF status ON jobs
 WHEN NEW.status IN ('failed','cancelled','done')
 BEGIN DELETE FROM recovery_items WHERE job=NEW.id; END;
"""


def indices(count):
    values = request.form.getlist("items")
    if not values and "batch" in request.form:
        abort(400, "请选择需要恢复的文件")
    if not values:
        return []
    if (request.form.get("selection") or len(values) > 500 or
            any(not re.fullmatch("[0-9]{1,8}", v) or int(v) >= count for v in values)):
        abort(400, "请选择最多 500 个有效文件，或使用原有的全部恢复")
    result = sorted(set(map(int, values)))
    if len(result) != len(values):
        abort(400, "文件选择重复")
    return result


def selected(db, job, items):
    row = db.execute("SELECT indices FROM recovery_items WHERE job=?", (job["id"],)).fetchone()
    if row:
        return [(n, items[n]) for n in json.loads(row[0])]
    return [(n, item) for n, item in enumerate(items) if job["selection"] in (None, n)]


def source(folder, item):
    token = item.get("blob")
    if not isinstance(token, str) or not re.fullmatch("[0-9a-f]{40}", token):
        raise ValueError("快照引用无效")
    path = folder / token
    if path.is_symlink() or not path.is_file() or path.stat().st_size != item["size"]:
        raise ValueError("快照对象缺失或长度异常")
    return path.open("rb")


def drill(root, db, job, stack, progress):
    from src.protection import point, archive_path, verify, check, MAX_BYTES
    p = point(db, job["point"])
    items = json.loads(p["manifest"])
    check(items and sum(i["size"] for i in items) <= MAX_BYTES, "演练限 128 MiB")
    archive = None
    if p["archive"]:
        archive = stack.enter_context(zipfile.ZipFile(archive_path(root, p["archive"])))
        verify(archive, lambda *_: None, items)
    else:
        folder = storage.objects(root, storage.share_pool(db, p["sid"]))
    # Keep at most one file in the isolated workspace, using no client-supplied names.
    with tempfile.TemporaryDirectory(prefix="yucun-drill-") as tmp:
        path = Path(tmp) / "object"
        for n, item in enumerate(items):
            with (archive.open(f"files/{n}") if archive else source(folder, item)) as reader:
                with path.open("xb") as out:
                    length = 0
                    while chunk := reader.read(storage.MIB):
                        length += len(chunk)
                        check(length <= item["size"], "内容超出登记长度")
                        out.write(chunk)
            with path.open("rb") as copy:
                check(length == item["size"] and hashlib.file_digest(copy, "sha256").hexdigest()
                      == item["sha"], f"第 {n+1} 份副本校验失败")
            path.unlink()
            progress(n+1, len(items))
    return f"恢复点 #{p['id']} · {len(items)} 份临时副本回读通过，已清理"


def install(app, admin, audit, point):
    @app.post("/api/points/<int:key>/lock")
    def point_lock(key):
        admin()
        point(g.db, key)
        action = request.form["action"]
        if action == "lock":
            note = request.form.get("note", "").strip()
            if not note or len(note) > 80 or not note.isprintable():
                abort(400, "请填写 1 至 80 字的锁定原因")
            if not g.db.execute("INSERT OR IGNORE INTO point_locks VALUES(?,?)", (key,note)).rowcount:
                abort(409, "此恢复点已经锁定")
        elif action == "unlock":
            if not g.db.execute("DELETE FROM point_locks WHERE point=? AND note=?",
                                (key,request.form["note"])).rowcount:
                abort(409, "锁定信息已变化，请刷新")
        else:
            abort(400)
        return audit("锁定恢复点" if action == "lock" else "解锁恢复点", f"#{key}")

    @app.get("/api/points/<int:key>/compare")
    def compare_point(key):
        admin()
        p = point(g.db, key)
        target = request.args.get("other")
        if target:
            other = point(g.db, target)
            if not p["sid"] or p["sid"] != other["sid"] or p["id"] == other["id"]:
                abort(400, "仅可对比同一共享的不同恢复点")
            current = json.loads(other["manifest"])
        elif p["sid"]:
            current = g.db.execute("SELECT name,size,sha FROM files WHERE sid=? AND deleted=0",
                                   (p["sid"],)).fetchall()
        else:
            current = []
        by_name = {i["name"]:i for i in current}
        rows = []
        for n, item in enumerate(json.loads(p["manifest"])):
            other = by_name.pop(item["name"], None)
            status = "导入" if not p["sid"] else "仅此处" if not other else (
                "相同" if (other["sha"],other["size"]) == (item["sha"],item["size"]) else "有变化")
            rows.append(dict(index=n,name=item["name"],size=item["size"],status=status,
                             other=other["size"] if other else None))
        rows.extend(dict(index=None,name=i["name"],size=None,status="仅对方",other=i["size"])
                    for i in by_name.values())
        return jsonify(rows=rows)

