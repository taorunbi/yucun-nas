"""Short-lived, recipient-bound download tickets. No anonymous file route."""
import time
from flask import abort, g, jsonify, request, send_file

from src import storage
from src.organize import checked_path

SCHEMA = """
CREATE TABLE IF NOT EXISTS tickets(
 id INTEGER PRIMARY KEY AUTOINCREMENT, creator INTEGER,recipient INTEGER,fid INTEGER,sid INTEGER,
 blob TEXT,expires INTEGER,uses INTEGER,revoked INTEGER DEFAULT 0);
CREATE TRIGGER IF NOT EXISTS invalidate_ticket AFTER UPDATE OF deleted,blob,sid ON files
 WHEN NEW.deleted<>0 OR NEW.blob<>OLD.blob OR NEW.sid<>OLD.sid
 BEGIN UPDATE tickets SET revoked=1 WHERE fid=OLD.id; END;
CREATE TRIGGER IF NOT EXISTS revoke_ticket AFTER DELETE ON access
 BEGIN UPDATE tickets SET revoked=1 WHERE sid=OLD.sid AND (creator=OLD.uid OR recipient=OLD.uid); END;
"""


def readable(uid,sid,write=False):
    user=g.db.execute("""SELECT role,mode FROM users u LEFT JOIN access a ON u.id=a.uid
                         AND a.sid=? WHERE u.id=?""",(sid,uid)).fetchone()
    return user and (user["role"]=="admin" or user["mode"]=="write" or
                     (not write and user["mode"]=="read"))


def ticket(key):
    t=g.db.execute("""SELECT t.*,f.name,f.size,f.sha,f.blob AS live,f.sid AS folder,f.deleted,
                    a.name AS sender,b.name AS receiver FROM tickets t
                    JOIN files f ON f.id=t.fid JOIN users a ON a.id=t.creator
                    JOIN users b ON b.id=t.recipient WHERE t.id=?""",(str(key),)).fetchone()
    if not t or g.user["id"] not in (t["creator"],t["recipient"]):
        abort(404)
    return t


def available(t):
    return (not t["revoked"] and t["uses"]>0 and t["expires"]>time.time() and not t["deleted"]
            and t["folder"]==t["sid"] and t["blob"]==t["live"]
            and readable(t["creator"],t["sid"],True) and readable(t["recipient"],t["sid"]))


def summary():
    uid=g.user["id"]
    out=[]
    for row in g.db.execute("""SELECT id FROM tickets WHERE (creator=? OR recipient=?)
                             AND revoked=0 AND uses>0 AND expires>? ORDER BY id DESC LIMIT 60""",
                             (uid,uid,int(time.time()))):
        t=ticket(row[0])
        if available(t):
            out.append(dict({k:t[k] for k in ("id","name","size","expires","uses")},
                        sent=t["creator"]==uid,other=t["receiver"] if t["creator"]==uid else t["sender"]))
    return out


def install(app,root,allow,audit):
    @app.post("/api/tickets")
    def create_ticket():
        target=g.db.execute("SELECT id FROM users WHERE name=?",(request.form["recipient"].strip(),)).fetchone()
        f=g.db.execute("SELECT * FROM files WHERE id=? AND deleted=0",(request.form["fid"],)).fetchone()
        if not f:
            abort(404)
        uid=g.user["id"]
        allow(f["sid"],True)
        if not target or target[0]==uid or not readable(target[0],f["sid"]):
            abort(400,"请选择另一位已获该共享读取权限的账号")
        if f["sha"]!=request.form["sha"] or str(f["sid"])!=request.form["sid"]:
            abort(409,"文件已变化，请刷新")
        ttl=request.form.get("ttl",type=int)
        uses=request.form.get("uses",type=int)
        if ttl not in (600,3600,86400) or uses not in (1,3,10):
            abort(400)
        storage.objects(root,storage.share_pool(g.db,f["sid"]))
        now=int(time.time())
        g.db.execute("DELETE FROM tickets WHERE expires<=? OR revoked=1 OR uses=0",(now,))
        if g.db.execute("SELECT count(*) FROM tickets WHERE creator=?",(uid,)).fetchone()[0]>=30:
            abort(409,"已有 30 个有效交付，请先撤回部分交付")
        g.db.execute("""INSERT INTO tickets(creator,recipient,fid,sid,blob,expires,uses)
                     VALUES(?,?,?,?,?,?,?)""",(uid,target[0],f["id"],f["sid"],f["blob"],now+ttl,uses))
        return audit("创建限时交付",f["name"])

    @app.post("/api/tickets/<int:key>/revoke")
    def revoke_ticket(key):
        t=ticket(key)
        if t["creator"]!=g.user["id"]:
            abort(403)
        g.db.execute("UPDATE tickets SET revoked=1 WHERE id=?",(key,))
        return audit("撤回限时交付",f"#{key}")

    @app.post("/api/tickets/<int:key>/receive")
    def receive(key):
        t=ticket(key)
        if t["recipient"]!=g.user["id"]:
            abort(403)
        if not available(t):
            abort(410,"交付已失效")
        path=checked_path(storage.objects(root,storage.share_pool(g.db,t["sid"])),t)
        response=send_file(path,as_attachment=True,download_name=t["name"],conditional=False,
                           mimetype="application/octet-stream")
        g.db.execute("UPDATE tickets SET uses=uses-1 WHERE id=?",(key,))
        audit("领取限时交付",f"#{key}")
        return response

