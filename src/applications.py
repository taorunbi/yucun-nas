"""Built-in tools with a simulated container lifecycle. No external code is loaded."""
import hashlib
import io
import json
import secrets
import time
from collections import Counter
from pathlib import Path

from flask import abort, g, jsonify, request, send_file

from src import storage

# CPU is stored in quarter-core units. These budgets are independent of the host.
CPU_LIMIT = 8
MEMORY_LIMIT = 2048
BASE = "1.0.0"
LATEST = "1.1.0"
MAX_NOTE = 64 * 1024
CATALOG = {
    "notes": dict(name="轻便签", description="把想法保存为共享目录中的纯文本文件。", write=True),
    "finder": dict(name="文件检索", description="按文件名或扩展名查找共享文件。", write=False),
    "twins": dict(name="重复文件", description="对比内容摘要，找出重复文件和占用空间。", write=False),
    "space": dict(name="空间分析", description="按文件类型统计数量和逻辑容量。", write=False),
    "check": dict(name="完整性检查", description="重新计算文件摘要，核对存储内容。", write=False),
    "recent": dict(name="更新日历", description="按日期回顾文件变动，查看最近更新。", write=False),
}
SCHEMA = """
CREATE TABLE IF NOT EXISTS applications(
 slug TEXT PRIMARY KEY, version TEXT NOT NULL, running INTEGER NOT NULL,
 cpu INTEGER NOT NULL, memory INTEGER NOT NULL, remark TEXT NOT NULL,
 instance TEXT NOT NULL, starts INTEGER NOT NULL, started INTEGER, revision TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS app_grants(
 slug TEXT, sid INTEGER, mode TEXT NOT NULL, PRIMARY KEY(slug,sid));
CREATE TABLE IF NOT EXISTS app_settings(
 slug TEXT PRIMARY KEY, cpu INTEGER, memory INTEGER, remark TEXT);
"""
ACTIONS = {"install": "安装", "configure": "配置", "start": "启动", "stop": "停止",
           "restart": "重启", "upgrade": "升级", "rollback": "回滚", "uninstall": "卸载"}


def allocation(db, exclude=""):
    cpu, memory = db.execute("""SELECT coalesce(sum(cpu),0),coalesce(sum(memory),0)
                                FROM applications WHERE running=1 AND slug!=?""", (exclude,)).fetchone()
    return dict(cpu=cpu, memory=memory, max_cpu=CPU_LIMIT, max_memory=MEMORY_LIMIT)


def grants(db, slug, user):
    # The user and the application must each have permission for the requested operation.
    result = []
    for r in db.execute("""SELECT a.sid,a.mode, u.mode AS user_mode FROM app_grants a
             JOIN shares s ON s.id=a.sid LEFT JOIN access u ON u.sid=a.sid AND u.uid=?
             WHERE a.slug=? ORDER BY a.sid""", (user["id"], slug)):
        user_mode = "write" if user["role"] == "admin" else r["user_mode"]
        if user_mode not in ("read", "write") or r["mode"] not in ("read", "write"):
            continue
        writable = (user["role"] != "guest" and CATALOG[slug]["write"]
                    and r["mode"] == user_mode == "write")
        result.append(dict(sid=r["sid"], mode="write" if writable else "read"))
    return result


def summary(db, user):
    is_admin = user["role"] == "admin"
    entries = []
    for slug, spec in CATALOG.items():
        current = db.execute("SELECT * FROM applications WHERE slug=?", (slug,)).fetchone()
        access = grants(db, slug, user) if current else []
        if not is_admin and not (current and current["running"] and access):
            continue
        record = dict(slug=slug, **spec, installed=bool(current), grants=access)
        if is_admin:
            if current:
                record.update(dict(current))
            else:
                saved = db.execute("SELECT * FROM app_settings WHERE slug=?", (slug,)).fetchone()
                record.update(dict(saved) if saved else dict(cpu=1, memory=256, remark=""))
                record.update(retained=bool(saved), version=BASE)
        else:
            record.update(version=current["version"], running=True)
        entries.append(record)
    result = dict(entries=entries, latest=LATEST)
    if is_admin:
        result["resources"] = allocation(db)
    return result


def configuration(db, slug):
    cpu = request.form.get("cpu", type=int)
    memory = request.form.get("memory", type=int)
    remark = request.form.get("remark", "").strip()
    if cpu not in range(1, CPU_LIMIT+1) or memory not in range(128, MEMORY_LIMIT+1, 128):
        abort(400, "CPU 配额须为 0.25 至 2 核，内存须为 128 MiB 的整数倍且不超过 2048 MiB")
    if len(remark) > 80 or not remark.isprintable():
        abort(400, "备注最多 80 个可打印字符")
    mounts = []
    for key in request.form:
        if not key.startswith("grant_"):
            continue
        sid = key[6:]
        value = request.form[key]
        if not sid.isdecimal() or len(sid) > 18 or str(int(sid)) != sid or len(request.form.getlist(key)) != 1:
            abort(400, "无效的授权目录")
        if not db.execute("SELECT 1 FROM shares WHERE id=?", (sid,)).fetchone():
            abort(400, "共享目录不存在")
        if value == "none":
            continue
        if value not in ("read", "write") or (value == "write" and not CATALOG[slug]["write"]):
            abort(400, "授权超过应用声明的权限")
        mounts.append((slug, int(sid), value))
    return cpu, memory, remark, mounts


def check_budget(db, slug, cpu, memory):
    used = allocation(db, slug)
    if used["cpu"] + cpu > CPU_LIMIT or used["memory"] + memory > MEMORY_LIMIT:
        abort(409, "模拟资源不足，请降低配额或停止其他应用")


def admin_action(slug, op, audit):
    db = g.db
    if slug not in CATALOG or op not in ACTIONS:
        abort(404)
    old = db.execute("SELECT * FROM applications WHERE slug=?", (slug,)).fetchone()
    if op == "install" and old:
        abort(409, "应用已安装")
    if op != "install" and (not old or request.form.get("revision") != old["revision"]):
        abort(409, "应用状态已变化，请刷新后重试")
    ts = int(time.time())
    revision = secrets.token_hex(12)
    title = CATALOG[slug]["name"]
    label = ACTIONS[op]
    status, detail = "done", label + "完成"
    if op in ("install", "configure"):
        cpu, memory, remark, mounts = configuration(db, slug)
        running = old["running"] if old else int(request.form.get("start") == "1")
        if running:
            check_budget(db, slug, cpu, memory)
        if op == "install":
            db.execute("""INSERT INTO applications
                (slug,version,running,cpu,memory,remark,instance,starts,started,revision)
                VALUES(?,?,?,?,?,?,?,?,?,?)""",
                (slug, BASE, running, cpu, memory, remark, secrets.token_hex(5),
                 running, ts if running else None, revision))
            db.execute("DELETE FROM app_settings WHERE slug=?", (slug,))
            detail = "已安装并启动" if running else "已安装，尚未启动"
        else:
            db.execute("UPDATE applications SET cpu=?,memory=?,remark=?,revision=? WHERE slug=?",
                       (cpu, memory, remark, revision, slug))
        db.execute("DELETE FROM app_grants WHERE slug=?", (slug,))
        db.executemany("INSERT INTO app_grants(slug,sid,mode) VALUES(?,?,?)", mounts)
        detail += f" · 授权 {len(mounts)} 个目录"
    elif op in ("start", "stop", "restart"):
        running = op != "stop"
        if (op == "start" and old["running"]) or (op != "start" and not old["running"]):
            abort(409, "当前状态不支持该操作")
        if running:
            check_budget(db, slug, old["cpu"], old["memory"])
        db.execute("""UPDATE applications SET running=?,starts=starts+?,started=?,revision=?
                      WHERE slug=?""", (running, int(running), ts if running else None, revision, slug))
    elif op in ("upgrade", "rollback"):
        target = LATEST if op == "upgrade" else BASE
        if old["version"] == target:
            abort(409, "已经是目标版本")
        db.execute("SAVEPOINT release_change")
        db.execute("UPDATE applications SET version=?, revision=? WHERE slug=?", (target, revision, slug))
        if op == "upgrade" and request.form.get("fail") == "1":
            db.execute("ROLLBACK TO release_change")
            status, detail = "failed", "模拟健康检查失败，已自动回滚至 " + old["version"]
        else:
            detail = f"{label}完成 · {old['version']} → {target}"
        db.execute("RELEASE release_change")
    else:
        keep = request.form.get("keep")
        if keep not in ("0", "1"):
            abort(400, "请选择是否保留配置")
        if keep == "1":
            db.execute("INSERT OR REPLACE INTO app_settings VALUES(?,?,?,?)",
                       (slug, old["cpu"], old["memory"], old["remark"]))
        else:
            db.execute("DELETE FROM app_settings WHERE slug=?", (slug,))
        db.execute("DELETE FROM app_grants WHERE slug=?", (slug,))
        db.execute("DELETE FROM applications WHERE slug=?", (slug,))
        detail = "已卸载，保留配额和备注" if keep == "1" else "已卸载并清除配置"
    # The simulator finishes each state change within the same transaction.
    db.execute("""INSERT INTO jobs(op,actor,source,auto,status,detail,created,finished,done,total)
                  VALUES('application',?,?,0,?,?,?,?,1,1)""",
               (g.user["name"], title, status, detail, ts, ts))
    audit("应用" + label, title + " · " + detail)
    return jsonify(ok=status == "done", message=detail)


def authorized(root, slug, sid, write=False):
    if slug not in CATALOG:
        abort(404)
    db = g.db
    current = db.execute("SELECT * FROM applications WHERE slug=? AND running=1", (slug,)).fetchone()
    if not current:
        abort(409, "应用未运行，请刷新应用中心")
    mode = next((v["mode"] for v in grants(db, slug, g.user) if v["sid"] == sid), None)
    if not mode or (write and mode != "write"):
        abort(403)
    pool = storage.share_pool(db, sid)
    folder = storage.objects(root, pool)
    return current, mode, pool, folder


def install(app, root, admin, audit, name):
    @app.post("/api/apps/<slug>/<op>")
    def manage_app(slug, op):
        admin()
        return admin_action(slug, op, audit)

    @app.get("/api/apps/<slug>/shares/<int:sid>")
    def open_tool(slug, sid):
        current, mode, _, _ = authorized(root, slug, sid)
        rows = [dict(r) for r in g.db.execute("""SELECT id,name,size,mtime,
              CASE WHEN ?='twins' THEN sha ELSE NULL END AS digest FROM files
              WHERE sid=? AND deleted=0 ORDER BY mtime DESC,id DESC""", (slug, sid))]
        if slug == "twins":
            counts = Counter(r["digest"] for r in rows)
            rows = [r for r in rows if counts[r["digest"]] > 1]
        elif slug == "space":
            types = {}
            for row in rows:
                ext = Path(row["name"]).suffix.lower() or "无扩展名"
                item = types.setdefault(ext, dict(name=ext, size=0, count=0))
                item["count"] += 1
                item["size"] += row["size"]
            rows = sorted(types.values(), key=lambda row: -row["size"])
        elif slug == "notes":
            rows = [r for r in rows if r["name"].lower().endswith(".txt")]
        if request.args.get("export") == "1":
            if current["version"] != LATEST:
                abort(409, "请升级到 1.1.0 后导出")
            data = json.dumps(rows, ensure_ascii=False, indent=2).encode()
            return send_file(io.BytesIO(data), mimetype="application/json", as_attachment=True,
                             download_name=f"{slug}-share-{sid}.json")
        return jsonify(mode=mode, version=current["version"], rows=rows)

    @app.post("/api/apps/notes/shares/<int:sid>")
    def write_note(sid):
        _, _, pool, _ = authorized(root, "notes", sid, write=True)
        title = name(request.form["name"])
        if not title.lower().endswith(".txt"):
            title = name(title + ".txt")
        content = request.form["content"].encode()
        if not content.strip() or len(content) > MAX_NOTE:
            abort(400, "便签内容不能为空，最大 64 KiB")
        storage.check_quota(g.db, pool, len(content))
        with storage.store(root, pool, io.BytesIO(content)) as obj:
            g.db.execute("INSERT INTO files(sid,name,blob,size,sha,mtime) VALUES(?,?,?,?,?,?)",
                         (sid, title, *obj, int(time.time())))
            return audit("轻便签写入", title)

    @app.get("/api/apps/notes/shares/<int:sid>/files/<int:fid>")
    def read_note(sid, fid):
        _, _, _, folder = authorized(root, "notes", sid)
        row = g.db.execute("""SELECT name,blob FROM files
                              WHERE id=? AND sid=? AND deleted=0""", (fid, sid)).fetchone()
        if not row or not row["name"].lower().endswith(".txt"):
            abort(404)
        with (folder / row["blob"]).open("rb") as stream:
            content = stream.read(MAX_NOTE + 1)
        if len(content) > MAX_NOTE:
            abort(400, "仅支持预览 64 KiB 以内的文本")
        try:
            return jsonify(text=content.decode("utf-8-sig"))
        except UnicodeDecodeError:
            abort(400, "仅支持预览 UTF-8 文本")

    @app.get("/api/apps/check/shares/<int:sid>/files/<int:fid>")
    def check_file(sid, fid):
        _, _, _, folder = authorized(root, "check", sid)
        row = g.db.execute("SELECT blob,sha FROM files WHERE id=? AND sid=? AND deleted=0",
                           (fid, sid)).fetchone()
        if not row:
            abort(404)
        with (folder / row["blob"]).open("rb") as stream:
            actual = hashlib.file_digest(stream, "sha256").hexdigest()
        return jsonify(valid=actual == row["sha"], sha=actual)

