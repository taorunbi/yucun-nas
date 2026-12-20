"""Account sessions, login throttling and permission explanations."""
import hashlib
import secrets
import time

from flask import abort, current_app, g, jsonify, request, session
from werkzeug.security import check_password_hash, generate_password_hash


def now():
    return int(time.time())


def identify(db):
    return db.execute("""SELECT u.id,u.name,u.role,u.revision FROM users u JOIN web_sessions w
        ON w.uid=u.id AND w.revision=u.revision WHERE u.id=? AND u.revision=? AND w.nonce=?
        AND w.expires>?""",(session.get("uid"),session.get("rev"),session.get("nonce"),now())).fetchone()


def recheck(service=None):
    if not identify(g.db):
        abort(401)
    if service and g.db.execute("SELECT 1 FROM options WHERE key=? AND value=0",(service,)).fetchone():
        abort(503,"服务已暂停")


def begin(db,user):
    agent = request.user_agent.string.lower()
    device = next((label for text,label in (("edg/","Edge"),("firefox","Firefox"),
                  ("chrome","Chrome"),("safari","Safari")) if text in agent),"Web 客户端")
    db.execute("DELETE FROM web_sessions WHERE expires<=? OR nonce=?",(now(),session.get("nonce")))
    nonce=secrets.token_hex(24)
    db.execute("INSERT INTO web_sessions(uid,revision,nonce,started,expires,device) VALUES(?,?,?,?,?,?)",
               (user["id"],user["revision"],nonce,now(),now()+28800,device))
    session.clear()
    session.permanent=True
    session.update(uid=user["id"],rev=user["revision"],nonce=nonce)


def authenticate_login(db):
    username=request.form["name"].strip()
    key=hashlib.sha256(current_app.secret_key + repr((username.casefold(),request.remote_addr)).encode()).hexdigest()
    db.execute("DELETE FROM login_errors WHERE ts<=?",(now()-60,))
    row=db.execute("SELECT count(*),max(ts) FROM login_errors WHERE bucket=?",(key,)).fetchone()
    if row[0]>=5:
        wait=max(1,row[1]+60-now())
        return None,(jsonify(error=f"尝试过多，请在 {wait} 秒后重试"),429,{"Retry-After":str(wait)})
    user=db.execute("SELECT * FROM users WHERE name=?",(username,)).fetchone()
    password=request.form["password"]
    if not user or not 10<=len(password)<=128 or not check_password_hash(user["password"],password):
        db.execute("INSERT INTO login_errors VALUES(?,?)",(key,now()))
        db.commit()
        return None,(jsonify(error="账号或密码错误"),401)
    db.execute("DELETE FROM login_errors WHERE bucket=?",(key,))
    return user,None


def sessions():
    return [dict(r) for r in g.db.execute("""SELECT id,started,expires,device,nonce=? AS active
        FROM web_sessions WHERE uid=? AND revision=? AND expires>? ORDER BY active DESC,id DESC""",
        (session["nonce"],g.user["id"],g.user["revision"],now()))]


def install(app,admin,audit):
    @app.post("/api/account/revoke")
    def revoke_session():
        key=request.form["id"]
        changed=g.db.execute("DELETE FROM web_sessions WHERE uid=? AND nonce<>? AND (id=? OR ?='others')",
                             (g.user["id"],session["nonce"],key,key)).rowcount
        if not changed and key!="others":
            abort(404)
        return audit("结束其他会话",f"{changed} 个会话")

    @app.post("/api/account/password")
    def update_password():
        old,new=request.form["old"],request.form["new"]
        uid=g.user["id"]
        current=g.db.execute("SELECT password FROM users WHERE id=?",(uid,)).fetchone()[0]
        if len(old)>128 or not check_password_hash(current,old):
            abort(400,"当前密码不正确")
        if not 10<=len(new)<=128 or new==old or new!=request.form["confirm"]:
            abort(400,"新密码须为 10 至 128 字符，两次输入一致且与原密码不同")
        g.db.execute("UPDATE users SET password=?,revision=revision+1 WHERE id=?",
                     (generate_password_hash(new),uid))
        g.db.execute("DELETE FROM web_sessions WHERE uid=?",(uid,))
        begin(g.db,g.db.execute("SELECT * FROM users WHERE id=?",(uid,)).fetchone())
        return audit("修改个人密码","已结束其他会话")

    @app.get("/api/account/permissions/<int:uid>")
    def trace_permissions(uid):
        admin()
        user=g.db.execute("SELECT name,role FROM users WHERE id=?",(str(uid),)).fetchone()
        if not user:
            abort(404)
        result=[]
        for s in g.db.execute("""SELECT s.id,s.name,s.smb,a.mode FROM shares s LEFT JOIN access a
                              ON a.sid=s.id AND a.uid=?""",(str(uid),)):
            privileged=user["role"]=="admin"
            mode,reason=decision(uid,s["id"],user["role"])
            write=mode=="write"
            read=mode in ("read","write")
            result.append(dict(name=s["name"],mode=mode,
                       reason=reason,
                       rights={"查看文件":read,"下载原件":read,"读取历史":read,"上传":write,
                               "写入版本":write,"改名":write,"移入回收站":write,"恢复":write,
                               "永久移除":privileged,"管理授权":privileged,"数据保护":privileged,
                               "发布 SMB":privileged,"SMB 授权":bool(s["smb"] and read)}))
        return jsonify(name=user["name"],shares=result)


TEAM_SCHEMA="""
CREATE TABLE IF NOT EXISTS direct_acl(uid INTEGER,sid INTEGER,mode TEXT,PRIMARY KEY(uid,sid));
CREATE TABLE IF NOT EXISTS teams(id INTEGER PRIMARY KEY AUTOINCREMENT,name TEXT UNIQUE COLLATE NOCASE,
 revision INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS membership(gid INTEGER,uid INTEGER,PRIMARY KEY(gid,uid));
CREATE TABLE IF NOT EXISTS team_acl(gid INTEGER,sid INTEGER,mode TEXT,PRIMARY KEY(gid,sid));
"""


def migrate(db):
    db.executescript(TEAM_SCHEMA)
    db.execute("BEGIN IMMEDIATE")
    if db.execute("INSERT OR IGNORE INTO options VALUES('acl_migrated',1)").rowcount:
        db.execute("INSERT OR IGNORE INTO direct_acl SELECT uid,sid,mode FROM access")
    db.commit()


def decision(uid,sid,role):
    if role=="admin":
        return "write","管理员角色"
    direct=g.db.execute("SELECT mode FROM direct_acl WHERE uid=? AND sid=?",(uid,sid)).fetchone()
    groups=g.db.execute("""SELECT t.name,a.mode FROM teams t JOIN team_acl a ON t.id=a.gid
        JOIN membership m ON m.gid=t.id WHERE a.sid=? AND m.uid=? ORDER BY t.id""",(sid,uid)).fetchall()
    sources="、".join(r["name"]+("（读写）" if r["mode"]=="write" else "（只读）") for r in groups)
    if direct:
        return direct[0],"个人设置优先"+("，覆盖 "+sources if sources else "")
    if not groups:
        return "none","未授予权限"
    can_write=any(r["mode"]=="write" for r in groups)
    if role=="guest" and can_write:
        return "read","访客上限为只读 · "+sources
    return ("write" if can_write else "read"),"继承自 "+sources


def refresh_access(uid,sids,force=False):
    """One effective ACL consumed by every existing reader, including the simulated gateway."""
    db=g.db
    role=db.execute("SELECT role FROM users WHERE id=?",(uid,)).fetchone()[0]
    changed=False
    for sid in sids:
        old=db.execute("SELECT mode FROM access WHERE uid=? AND sid=?",(uid,sid)).fetchone()
        level,_=decision(uid,sid,role)
        if (old[0] if old else "none")==level and not force:
            continue
        changed=True
        db.execute("INSERT OR REPLACE INTO access VALUES(?,?,?)",(uid,sid,level))
        if level!="write":
            db.execute("UPDATE tickets SET revoked=1 WHERE sid=? AND (creator=? OR (recipient=? AND ?='none'))",
                       (sid,uid,uid,level))
            db.execute("DELETE FROM transfers WHERE uid=? AND sid=?",(uid,sid))
    if changed:
        db.execute("UPDATE users SET revision=revision+1 WHERE id=?",(uid,))
        db.execute("DELETE FROM web_sessions WHERE uid=?",(uid,))


def teams():
    result=[]
    for row in g.db.execute("SELECT * FROM teams ORDER BY id"):
        gid=row["id"]
        result.append(dict(row,members=[m[0] for m in g.db.execute("SELECT uid FROM membership WHERE gid=?",(gid,))],
                           grants=dict(g.db.execute("SELECT sid,mode FROM team_acl WHERE gid=?",(gid,)))))
    return result


def install_teams(app,admin,audit,name):
    @app.post("/api/teams")
    def save_team():
        admin()
        db=g.db
        gid=request.form.get("gid","")
        remove=request.form.get("remove")=="1"
        if gid:
            group=db.execute("SELECT * FROM teams WHERE id=?",(gid,)).fetchone()
            if not group or str(group["revision"])!=request.form["revision"]:
                abort(409,"用户组已变化，请刷新")
            gid=group["id"]
        elif remove:
            abort(400)
        else:
            gid=db.execute("INSERT INTO teams(name) VALUES(?)",(name(request.form["name"]),)).lastrowid
        users={r[0] for r in db.execute("SELECT uid FROM membership WHERE gid=?",(gid,))}
        affected={r[0] for r in db.execute("SELECT sid FROM team_acl WHERE gid=?",(gid,))}
        db.execute("DELETE FROM membership WHERE gid=?",(gid,))
        db.execute("DELETE FROM team_acl WHERE gid=?",(gid,))
        if remove:
            title=group["name"]
            db.execute("DELETE FROM teams WHERE id=?",(gid,))
        else:
            title=name(request.form["name"])
            if len(title)>32:
                abort(400,"用户组名称最多 32 字")
            db.execute("UPDATE teams SET name=?,revision=revision+1 WHERE id=?",(title,gid))
            valid={str(r[0]):r[0] for r in db.execute("SELECT id FROM users WHERE role!='admin'")}
            for uid in set(request.form.getlist("member")):
                if uid not in valid:
                    abort(400,"成员无效")
                db.execute("INSERT INTO membership VALUES(?,?)",(gid,valid[uid]))
                users.add(valid[uid])
            for row in db.execute("SELECT id FROM shares"):
                sid=row[0]
                mode=request.form.get(f"share_{sid}","none")
                if mode not in ("read","write","none"):
                    abort(400)
                if mode!="none":
                    db.execute("INSERT INTO team_acl VALUES(?,?,?)",(gid,sid,mode))
                    affected.add(sid)
        for uid in users:
            refresh_access(uid,affected)
        return audit("移除用户组" if remove else "保存用户组",title)

