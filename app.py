import subprocess
from src import storage
from src import protection
from src import applications
from src import gallery
from src import assistant
from src import transfers
from src import organize
from src import accounts
from src import delivery
from src import operations
from contextlib import ExitStack
import os
import secrets
import sqlite3
import time
from datetime import timedelta
from pathlib import Path

from flask import Flask, abort, g, jsonify, render_template, request, send_file, session
from werkzeug.exceptions import HTTPException
from werkzeug.security import check_password_hash, generate_password_hash

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY,name TEXT UNIQUE COLLATE NOCASE,
 password TEXT,role TEXT,revision INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS shares(id INTEGER PRIMARY KEY,name TEXT UNIQUE COLLATE NOCASE);
CREATE TABLE IF NOT EXISTS access(uid INTEGER,sid INTEGER,mode TEXT,PRIMARY KEY(uid,sid));
CREATE TABLE IF NOT EXISTS files(id INTEGER PRIMARY KEY,sid INTEGER,name TEXT COLLATE NOCASE,
 blob TEXT,size INTEGER,sha TEXT,mtime INTEGER,deleted INTEGER DEFAULT 0);
CREATE UNIQUE INDEX IF NOT EXISTS live ON files(sid,name) WHERE deleted=0;
CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY,actor TEXT,action TEXT,target TEXT,ts INTEGER);
"""


def create_app(directory):
    app = Flask(__name__)
    app.config.update(SECRET_KEY=secrets.token_bytes(32), SESSION_COOKIE_SAMESITE="Strict",
                      PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
                      SESSION_COOKIE_SECURE=os.getenv("NAS_HTTPS") == "1",
                      MAX_CONTENT_LENGTH=(16 if storage.demo() else 512) * storage.MIB)
    root = Path(directory).resolve()
    objects = root / "objects"
    objects.mkdir(parents=True, exist_ok=True)
    db = root / "nas.db"
    con = sqlite3.connect(db)
    con.executescript(SCHEMA)
    con.executescript(protection.SCHEMA)
    con.executescript(applications.SCHEMA)
    con.executescript(gallery.SCHEMA)
    con.executescript(assistant.SCHEMA)
    con.executescript(transfers.SCHEMA)
    con.executescript(operations.SCHEMA)
    con.executescript(delivery.SCHEMA)
    con.execute("DELETE FROM web_sessions")
    con.execute("DELETE FROM login_errors")
    con.commit()
    storage.migrate(con)
    accounts.migrate(con)
    storage.volumes(root)
    con.close()

    def run(sql, *args):
        return g.db.execute(sql, args)

    def one(sql, *args):
        return run(sql, *args).fetchone()

    def rows(sql, *args):
        return [dict(r) for r in run(sql, *args)]

    def audit(action, target):
        run("INSERT INTO events(actor,action,target,ts) VALUES(?,?,?,?)",
            g.user["name"], action, target, int(time.time()))
        g.db.commit()
        return jsonify(ok=True)

    def admin():
        if g.user["role"] != "admin":
            abort(403)

    def mode(sid):
        if not one("SELECT id FROM shares WHERE id=?", sid):
            abort(404)
        if g.user["role"] == "admin":
            return "write"
        a = one("SELECT mode FROM access WHERE uid=? AND sid=?", g.user["id"], sid)
        return a["mode"] if a else "none"

    def allow(sid, write=False):
        permission = mode(sid)
        if permission == "none" or (write and permission != "write"):
            abort(403)

    def name(value):
        value = value.strip()
        if (not value or len(value.encode()) > 240 or value in (".", "..")
                or any(c in '/\\:*?"<>|' or not c.isprintable() for c in value)):
            abort(400, "名称为空、过长或含有特殊字符")
        return value

    def add_user(role):
        username = name(request.form["name"])
        password = request.form["password"]
        if not 10 <= len(password) <= 128 or len(username) > 32:
            abort(400, "用户名最多 32 个字符，密码需 10 至 128 个字符")
        run("INSERT INTO users(name,password,role) VALUES(?,?,?)",
            username, generate_password_hash(password), role)
        return username

    @app.before_request
    def authenticate():
        if request.endpoint in ("static", "index"):
            return
        if request.method == "POST" and request.headers.get("X-NAS") != "1":
            abort(403)
        g.db = sqlite3.connect(db, timeout=10)
        g.db.row_factory = sqlite3.Row
        if request.method == "POST" and request.endpoint not in (
                "upload", "import_archive", "import_gallery", "assistant_search", "assistant_cancel"):
            run("BEGIN IMMEDIATE")
        g.user = accounts.identify(g.db)
        if not g.user and request.endpoint not in ("state", "login", "setup"):
            abort(401)
        g.services = operations.settings(g.db)["services"]
        service = request.path.split("/")[2] if request.path.startswith("/api/") else ""
        if not g.services.get(service,True):
            abort(503, operations.SERVICES[service]+"服务已暂停")

    @app.teardown_request
    def close(error):
        if "db" in g:
            g.db.close()

    @app.after_request
    def headers(response):
        response.headers.update({"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
                                 "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer",
                                 "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
                                 "Content-Security-Policy": "default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'"})
        return response

    @app.errorhandler(sqlite3.IntegrityError)
    def conflict(error):
        return jsonify(error="名称已存在，请换一个名称"), 409

    @app.errorhandler(OSError)
    def disk_error(error):
        app.logger.exception("Storage error")
        return jsonify(error="无法读写存储，请检查挂载状态、权限和剩余容量"), 503

    @app.errorhandler(HTTPException)
    def failure(error):
        if error.code==416:
            return jsonify(error="请求的下载范围无效"),416,{"Content-Range":f"bytes */{error.length}"}
        messages = {401: "请重新登录", 403: "没有操作权限", 404: "未找到该项目", 413: "文件过大"}
        return jsonify(error=messages.get(error.code, error.description)), error.code

    @app.get("/mobile")
    @app.get("/")
    def index():
        return render_template("index.html")

    @app.get("/api/state")
    def state():
        if not g.user:
            return jsonify(setup=not one("SELECT id FROM users"), demo=storage.demo())
        shares = []
        for s in rows("SELECT * FROM shares"):
            s["mode"] = mode(s["id"])
            if s["mode"] != "none":
                shares.append(s)
        files = rows("""SELECT id,sid,name,size,mtime,deleted,sha FROM files WHERE sid IS NOT NULL AND (sid IN
                     (SELECT sid FROM access WHERE uid=? AND mode!='none') OR ?='admin')
                     ORDER BY mtime DESC,id DESC""", g.user["id"], g.user["role"])
        extra = {}
        if g.user["role"] == "admin":
            extra = dict(users=rows("SELECT id,name,role FROM users"),
                         protection=protection.summary(g.db),
                         pools=storage.report(root, g.db),
                         volumes=list(storage.volumes(root)),
                         simulation=storage.simulated_disks(g.db) if storage.demo() else [],
                         gateway=not storage.demo() and os.path.ismount("/srv/yucun"),
                         acl=rows("SELECT * FROM access"),
                         events=rows("SELECT * FROM events ORDER BY id DESC LIMIT 100"))
            if request.args.get("users") == "1":
                extra.update(teams=accounts.teams(),direct=rows("SELECT * FROM direct_acl"))
            if request.args.get("ops") == "1":
                extra["ops"] = operations.overview(g.db,extra["pools"])
        if request.args.get("account") == "1":
            extra["sessions"] = accounts.sessions()
            extra["tickets"] = delivery.summary()
        if request.args.get("gallery") == "1" and g.services["gallery"]:
            extra["gallery"] = gallery.summary()
        if request.args.get("assistant") == "1" and g.services["assistant"]:
            extra["assistant"] = assistant.summary()
        if request.args.get("transfers") == "1":
            extra["transfers"] = transfers.summary()
        if request.args.get("organize") == "1":
            extra["library"] = organize.summary(files)
        total, free = storage.capacity(root, g.db, storage.pool(g.db, 1))
        return jsonify(user=dict(g.user), shares=shares, files=files,
                       services=g.services,apps=applications.summary(g.db, g.user) if g.services["apps"] else dict(entries=[]),
                       total=total, free=free, demo=storage.demo(), **extra)

    @app.post("/api/setup")
    def setup():
        if one("SELECT id FROM users"):
            abort(409)
        username = add_user("admin")
        run("INSERT INTO shares(name) VALUES('家庭共享')")
        return sign_in(one("SELECT * FROM users WHERE name=?", username))

    def sign_in(user):
        accounts.begin(g.db,user)
        g.user = user
        return audit("登录", "Web 控制台")

    @app.post("/api/login")
    def login():
        user,error = accounts.authenticate_login(g.db)
        if error:
            return error
        return sign_in(user)

    @app.post("/api/logout")
    def logout():
        run("DELETE FROM web_sessions WHERE uid=?",g.user["id"])
        run("UPDATE users SET revision=revision+1 WHERE id=?", g.user["id"])
        session.clear()
        return audit("退出", "Web 控制台")

    @app.post("/api/users")
    def users():
        admin()
        role = request.form["role"]
        if role not in ("member", "guest"):
            abort(400)
        return audit("创建账号", add_user(role))

    @app.post("/api/shares")
    def shares():
        admin()
        title = name(request.form["name"])
        p = storage.pool(g.db, request.form.get("pool", 1))
        storage.objects(root, p)
        run("INSERT INTO shares(name,pool) VALUES(?,?)", title, p["id"])
        return audit("创建共享", title)

    @app.get("/api/disks")
    def disks():
        admin()
        if storage.demo():
            return jsonify(disks=storage.simulated_disks(g.db), size=storage.DISK_SIZE, arrays=[])
        try:
            return jsonify(disks=storage.inventory(), arrays=storage.arrays())
        except (OSError, subprocess.SubprocessError, ValueError, KeyError):
            abort(503, "未能读取磁盘信息，请检查 lsblk")

    @app.post("/api/simulation/<device>")
    def simulate(device):
        admin()
        value = request.form["online"]
        if not storage.demo() or device not in storage.DRIVES or value not in ("0", "1"):
            abort(400)
        run("UPDATE simulated SET online=? WHERE device=?", value, device)
        pid=one("SELECT pid FROM simulated WHERE device=?", device)[0]
        if pid:
            run("DELETE FROM acknowledged WHERE code IN (?,?)", f"offline-{pid}", f"degraded-{pid}")
        return audit("模拟接入" if value == "1" else "模拟掉盘", device)

    def quota():
        value = request.form["quota"]
        if not value.isdecimal() or len(value) > 9:
            abort(400, "配额应为 0 至 999999999 的整数，单位 MiB")
        return int(value) * 1024**2

    @app.post("/api/pools")
    def pools():
        admin()
        title = name(request.form["name"])
        storage.register(root, g.db, title, request.form["volume"], quota(), request.form.getlist("disk"))
        return audit("创建存储池", title)

    @app.post("/api/pools/<int:pid>/quota")
    def resize(pid):
        admin()
        p = storage.pool(g.db, pid)
        limit = quota()
        if p["volume"] == "simulation" and limit > storage.DISK_SIZE:
            abort(400, "不能超过模拟盘容量")
        if limit and storage.usage(g.db, pid) > limit:
            abort(409, "配额不能低于已使用容量")
        run("UPDATE pools SET quota=? WHERE id=?", limit, pid)
        return audit("修改配额", f"{p['name']} / {limit // 1024**2} MiB")

    @app.post("/api/shares/<int:sid>/smb")
    def publish(sid):
        admin()
        s = one("SELECT * FROM shares WHERE id=?", sid)
        if not s:
            abort(404)
        enabled = request.form["enabled"]
        if enabled not in ("0", "1"):
            abort(400)
        run("UPDATE shares SET smb=? WHERE id=?", enabled, sid)
        return audit("开启 SMB" if enabled == "1" else "关闭 SMB", s["name"])

    @app.get("/api/smb/preview/<int:uid>")
    def preview(uid):
        from src.gateway import Gateway
        admin()
        if not one("SELECT id FROM users WHERE id=?", uid):
            abort(404)
        account = f"yc{uid}"
        fs = Gateway(root, lambda: (account, uid))
        try:
            _, visible, _ = fs.resolve("/" + account)
            result = []
            for title, s in visible.items():
                p = storage.share_pool(fs.db, s["id"])
                try:
                    storage.objects(root, p)
                    status = s["perm"]
                except HTTPException:
                    status = "offline"
                result.append(dict(name=title, status=status))
            return jsonify(shares=result)
        finally:
            fs.db.close()

    @app.post("/api/access")
    def access():
        admin()
        uid, sid, level = (request.form[k] for k in ("uid", "sid", "mode"))
        user = one("SELECT * FROM users WHERE id=? AND role!='admin'", uid)
        share = one("SELECT * FROM shares WHERE id=?", sid)
        if not user or not share or level not in ("none", "read", "write", "inherit"):
            abort(400)
        if level == "write" and user["role"] == "guest":
            abort(403)
        if level=="inherit":
            run("DELETE FROM direct_acl WHERE uid=? AND sid=?",uid,sid)
        else:
            run("INSERT OR REPLACE INTO direct_acl VALUES(?,?,?)",uid,sid,level)
        accounts.refresh_access(user["id"],[share["id"]],force=True)
        return audit("修改权限", f"{user['name']} / {share['name']} / {level}")

    @app.post("/api/upload")
    def upload():
        sid = request.form["sid"]
        allow(sid, True)
        f = request.files["file"]
        title = name(f.filename)
        p = storage.share_pool(g.db, sid)
        with storage.store(root, p, f.stream) as (blob, size, sha):
            run("BEGIN IMMEDIATE")
            if not accounts.identify(g.db):
                abort(401)
            allow(sid, True)
            p = storage.share_pool(g.db, sid)
            storage.check_quota(g.db, p, size)
            storage.objects(root, p)
            run("INSERT INTO files(sid,name,blob,size,sha,mtime) VALUES(?,?,?,?,?,?)",
                sid, title, blob, size, sha, int(time.time()))
            return audit("上传", title)

    @app.get("/api/download/<int:fid>")
    def download(fid):
        f = one("SELECT * FROM files WHERE id=? AND deleted=0", fid)
        if not f:
            abort(404)
        allow(f["sid"])
        folder = storage.objects(root, storage.share_pool(g.db, f["sid"]))
        return send_file(folder / f["blob"], as_attachment=True, download_name=f["name"],
                         mimetype="application/octet-stream")

    @app.post("/api/files/<int:fid>/<op>")
    def change(fid, op):
        f = one("SELECT * FROM files WHERE id=? AND sid IS NOT NULL", fid)
        actions = dict(trash="移至回收站", restore="恢复", rename="重命名", move="移动", copy="复制")
        if not f or op not in actions or bool(f["deleted"]) != (op == "restore"):
            abort(404)
        allow(f["sid"], op != "copy")
        if op == "move" and one("SELECT 1 FROM versions WHERE fid=?", fid):
            abort(409, "文件有历史版本，请复制当前内容，历史保留在原共享")
        storage.objects(root, storage.share_pool(g.db, f["sid"]))
        now = int(time.time())
        if op in ("trash", "restore"):
            run("UPDATE files SET deleted=?,mtime=? WHERE id=?", int(op == "trash"), now, fid)
        elif op == "rename":
            run("UPDATE files SET name=?,mtime=? WHERE id=?", name(request.form["name"]), now, fid)
        else:
            sid = request.form["sid"]
            allow(sid, True)
            src, dest = storage.share_pool(g.db, f["sid"]), storage.share_pool(g.db, sid)
            cross = src["id"] != dest["id"]
            if cross or op == "copy":
                storage.check_quota(g.db, dest, f["size"])
            blob = f["blob"]
            source = storage.objects(root, src) / blob
            with ExitStack() as stack:
                if cross:
                    stream = stack.enter_context(source.open("rb"))
                    blob, _, _ = stack.enter_context(storage.store(root, dest, stream, f["sha"]))
                if op == "move":
                    run("UPDATE files SET sid=?,blob=?,mtime=? WHERE id=?", sid, blob, now, fid)
                else:
                    run("INSERT INTO files(sid,name,blob,size,sha,mtime) VALUES(?,?,?,?,?,?)",
                        sid, f["name"], blob, f["size"], f["sha"], now)
                return audit(actions[op], f["name"])
        return audit(actions[op], f["name"])

    protection.install(app, root, admin, audit, name)
    applications.install(app, root, admin, audit, name)
    gallery.install(app, root, audit, name)
    assistant.install(app, root, admin, audit)
    transfers.install(app, root, allow, name, audit)
    organize.install(app, root, allow, admin, audit, name)
    accounts.install(app,admin,audit)
    accounts.install_teams(app,admin,audit,name)
    operations.install(app,root,admin,audit)
    delivery.install(app,root,allow,audit)
    return app


if __name__ == "__main__":
    from waitress import serve

    def launch(directory, host, port):
        app = create_app(directory)
        with protection.worker(directory):
            serve(app, host=host, port=port,
                  max_request_body_size=(132 if storage.demo() else 512) * storage.MIB)

    if storage.demo():
        import tempfile
        with tempfile.TemporaryDirectory(prefix="yucun-demo-") as temp:
            print("临时演示模式 http://127.0.0.1:8120 · 停止后清除演示数据", flush=True)
            launch(temp, "127.0.0.1", 8120)
    else:
        launch(os.getenv("NAS_DATA", "data"), os.getenv("NAS_HOST", "127.0.0.1"),
               int(os.getenv("NAS_PORT", "8120")))


