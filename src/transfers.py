"""Resumable shared uploads and verified, same-share ZIP downloads."""
import hashlib
import re
import secrets
import tempfile
import time
import zipfile
from pathlib import Path

from flask import abort, g, jsonify, request, send_file
from werkzeug.exceptions import Conflict

from src import storage

CHUNK = 512 * 1024
LIMIT = 64 * storage.MIB
LIFETIME = 86400
SCHEMA = """
CREATE TABLE IF NOT EXISTS transfers(
 token TEXT PRIMARY KEY, uid INTEGER NOT NULL, sid INTEGER NOT NULL,
 name TEXT NOT NULL COLLATE NOCASE, size INTEGER NOT NULL, sha TEXT NOT NULL, policy TEXT NOT NULL,
 offset INTEGER DEFAULT 0, updated INTEGER NOT NULL, fid INTEGER);
CREATE UNIQUE INDEX IF NOT EXISTS pending_file ON transfers(uid,sid,name,sha) WHERE fid IS NULL;
CREATE INDEX IF NOT EXISTS transfer_age ON transfers(updated);
CREATE TABLE IF NOT EXISTS transfer_chunks(
 token TEXT, offset INTEGER, content BLOB NOT NULL, PRIMARY KEY(token,offset));
CREATE TRIGGER IF NOT EXISTS drop_transfer_chunks AFTER DELETE ON transfers
 BEGIN DELETE FROM transfer_chunks WHERE token=OLD.token; END;
"""


def expire(db):
    db.execute("DELETE FROM transfers WHERE updated<?", (int(time.time()) - LIFETIME,))


def summary():
    rows = g.db.execute("""SELECT t.token,t.sid,t.name,t.size,t.sha,t.offset,t.updated,t.fid,t.policy
        FROM transfers t LEFT JOIN files f ON f.id=t.fid
        WHERE t.uid=? AND t.updated>=? AND
        (? OR EXISTS(SELECT 1 FROM access a WHERE a.uid=t.uid AND a.sid=t.sid AND a.mode='write'))
        AND (t.fid IS NULL OR (f.sid=t.sid AND f.sha=t.sha AND f.deleted=0 AND f.name=t.name))
        ORDER BY t.fid IS NOT NULL, t.updated DESC, t.rowid DESC LIMIT 40""",
        (g.user["id"], int(time.time())-LIFETIME, g.user["role"] == "admin"))
    return dict(items=[dict(r) for r in rows], chunk=CHUNK, limit=LIMIT)


def integer(key):
    raw = request.form[key]
    if not re.fullmatch("[0-9]{1,18}", raw):
        abort(400)
    return int(raw)


def owner():
    if integer("uid") != g.user["id"]:
        abort(403)
    return g.user["id"]


def lookup(token):
    row = g.db.execute("SELECT * FROM transfers WHERE token=? AND uid=?", (token, owner())).fetchone()
    if row is None:
        abort(404)
    if row["updated"] < time.time()-LIFETIME:
        abort(410, "暂存已过期，请重新添加文件")
    return row


def title_for(title, exists, policy):
    """Select a non-overwriting title within the shared filename byte limit."""
    if policy not in ("skip", "keep"):
        abort(400)
    if not exists(title):
        return title
    if policy == "skip":
        return None
    ext = Path(title).suffix
    if len(ext.encode()) > 80:
        ext = ""
    stem = title.removesuffix(ext)
    for number in range(2, 1002):
        tail = f" ({number}){ext}"
        prefix = stem.encode()[:240-len(tail.encode())].decode("utf-8", "ignore")
        candidate = prefix + tail
        if not exists(candidate):
            return candidate
    abort(409, "同名文件过多，请先改名")


class Parts:
    """Stream one committed chunk at a time to storage.store."""
    def __init__(self, task):
        self.cursor = g.db.execute("SELECT offset,content FROM transfer_chunks WHERE token=? ORDER BY offset",
                                   (task["token"],))
        self.position = 0

    def read(self, size):
        row = self.cursor.fetchone()
        if row is None:
            return b""
        pos, data = row
        if pos != self.position or not 0 < len(data) <= min(size, CHUNK):
            raise Conflict("分块顺序异常")
        self.position += len(data)
        return data


def archive_name(title, seen):
    title = title.rstrip(". ")
    if not title or re.fullmatch(r"(CON|NUL|AUX|PRN|COM[1-9]|LPT[1-9])", title.split(".")[0], re.I):
        title = "_" + title
    title = title_for(title, lambda s: s.casefold() in seen, "keep")
    seen.add(title.casefold())
    return title


def install(app, root, allow, name, audit):
    def target(sid, length):
        allow(sid, True)
        pool = storage.share_pool(g.db, sid)
        storage.objects(root, pool)
        storage.check_quota(g.db, pool, length)
        return pool

    def exists(sid):
        return lambda title: g.db.execute(
            "SELECT 1 FROM files WHERE sid=? AND name=? AND deleted=0", (sid, title)).fetchone()

    @app.post("/api/transfers/start")
    def transfer_start():
        uid, sid, size = owner(), integer("sid"), integer("size")
        title, sha = name(request.form["name"]), request.form["sha"]
        if size > LIMIT or not re.fullmatch("[0-9a-f]{64}", sha):
            abort(400, "单个文件最多 64 MiB，请核对文件和摘要")
        allow(sid, True)
        expire(g.db)
        now = int(time.time())
        task = g.db.execute("""SELECT * FROM transfers WHERE uid=? AND sid=? AND name=? AND sha=?
                               AND fid IS NULL""", (uid, sid, title, sha)).fetchone()
        policy = request.form["policy"]
        if not title_for(title, exists(sid), policy):
            if task:
                g.db.execute("DELETE FROM transfers WHERE token=?", (task["token"],))
            g.db.commit()
            return jsonify(status="skipped", name=title)
        target(sid, size)
        if task:
            if task["size"] != size:
                abort(409, "文件长度已变化")
            g.db.execute("UPDATE transfers SET updated=?,policy=? WHERE token=?", (now, policy, task["token"]))
            g.db.commit()
            return jsonify(status="resume", offset=task["offset"], token=task["token"])
        count, total = g.db.execute("""SELECT count(*),coalesce(sum(size),0) FROM transfers
                                       WHERE uid=? AND fid IS NULL""", (uid,)).fetchone()
        reserved = g.db.execute("SELECT coalesce(sum(size),0) FROM transfers WHERE fid IS NULL").fetchone()[0]
        if count >= 12 or total+size > 96*storage.MIB or reserved+size > 192*storage.MIB:
            abort(409, "暂存任务或容量已达上限，请先完成或取消未完成的传输")
        token = secrets.token_hex(16)
        g.db.execute("INSERT INTO transfers(token,uid,sid,name,size,sha,policy,updated) VALUES(?,?,?,?,?,?,?,?)",
                     (token, uid, sid, title, size, sha, policy, now))
        g.db.commit()
        return jsonify(status="new", token=token, offset=0)

    @app.post("/api/transfers/<token>/chunk")
    def transfer_chunk(token):
        request.max_content_length = CHUNK + 32768
        task = lookup(token)
        if task["fid"] is not None:
            abort(409, "文件已完成")
        target(task["sid"], task["size"])
        pos = integer("offset")
        data = request.files["chunk"].read(CHUNK+1)
        if not data or len(data) != min(CHUNK, task["size"]-pos):
            abort(400, "分块长度不正确")
        if pos < task["offset"]:
            prior = g.db.execute("SELECT content FROM transfer_chunks WHERE token=? AND offset=?",
                                 (token, pos)).fetchone()
            if prior and prior[0] == data:
                return jsonify(offset=task["offset"])
        if pos != task["offset"]:
            abort(409, "分块位置冲突，请重新续传")
        end = pos + len(data)
        g.db.execute("INSERT INTO transfer_chunks VALUES(?,?,?)", (token, pos, data))
        g.db.execute("UPDATE transfers SET offset=?,updated=? WHERE token=?", (end, int(time.time()), token))
        g.db.commit()
        return jsonify(offset=end)

    @app.post("/api/transfers/<token>/finish")
    def transfer_finish(token):
        task = lookup(token)
        sid, size = task["sid"], task["size"]
        allow(sid, True)
        if task["fid"] is not None:
            done = g.db.execute("SELECT name FROM files WHERE id=? AND sid=? AND sha=? AND deleted=0",
                                (task["fid"], sid, task["sha"])).fetchone()
            if not done:
                abort(409, "已完成的文件发生变化")
            return jsonify(status="done", name=done[0], fid=task["fid"])
        if task["offset"] != size:
            abort(409, "文件未传完")
        title = title_for(task["name"], exists(sid), task["policy"])
        if title is None:
            g.db.execute("DELETE FROM transfers WHERE token=?", (token,))
            g.db.commit()
            return jsonify(status="skipped", name=task["name"])
        pool = target(sid, size)
        try:
            with storage.store(root, pool, Parts(task), task["sha"]) as obj:
                if obj[1] != size:
                    raise Conflict("文件长度异常")
                now = int(time.time())
                fid = g.db.execute("""INSERT INTO files(sid,name,blob,size,sha,mtime)
                                   VALUES(?,?,?,?,?,?)""", (sid, title, *obj, now)).lastrowid
                g.db.execute("DELETE FROM transfer_chunks WHERE token=?", (token,))
                g.db.execute("UPDATE transfers SET fid=?,name=?,updated=? WHERE token=?",
                             (fid, title, now, token))
                audit("分块上传", title)
        except Conflict:
            g.db.rollback()
            g.db.execute("DELETE FROM transfers WHERE token=? AND fid IS NULL", (token,))
            g.db.commit()
            abort(422, "完整性校验失败，已清除异常分块，请重新上传")
        return jsonify(status="done", name=title, fid=fid)

    @app.post("/api/transfers/<token>/cancel")
    def transfer_cancel(token):
        task = lookup(token)
        if task["fid"] is not None:
            abort(409, "文件已完成，无法取消")
        g.db.execute("DELETE FROM transfers WHERE token=?", (token,))
        g.db.commit()
        return jsonify(ok=True)

    @app.post("/api/transfers/clear")
    def transfer_clear():
        g.db.execute("DELETE FROM transfers WHERE uid=? AND fid IS NOT NULL", (owner(),))
        g.db.commit()
        return jsonify(ok=True)

    @app.post("/api/transfers/archive")
    def transfer_archive():
        request.max_content_length = 65536
        owner()
        sid = integer("sid")
        allow(sid)
        refs = request.form.getlist("ref")
        if not 1 <= len(refs) <= 50:
            abort(400, "一次请选择 1 至 50 个文件")
        folder = storage.objects(root, storage.share_pool(g.db, sid))
        files, seen = {}, set()
        for ref in refs:
            if not re.fullmatch("[0-9]{1,18}:[0-9a-f]{64}", ref):
                abort(400)
            fid, sha = ref.split(":")
            row = g.db.execute("SELECT * FROM files WHERE id=? AND sid=? AND deleted=0 AND sha=?",
                               (fid, sid, sha)).fetchone()
            if not row or row["id"] in files:
                abort(409, "文件已变化或选择重复，请刷新列表")
            files[row["id"]] = row
        if sum(row["size"] for row in files.values()) > LIMIT:
            abort(400, "所选文件总量不能超过 64 MiB")
        output = tempfile.TemporaryFile()
        try:
            with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_STORED) as archive:
                for row in files.values():
                    path = folder / row["blob"]
                    if not re.fullmatch("[0-9a-f]{40}", row["blob"]) or path.is_symlink() or not path.is_file():
                        abort(409, "源文件不可用")
                    digest = hashlib.sha256()
                    title = archive_name(name(row["name"]), seen)
                    with path.open("rb") as source, archive.open(title, "w") as out:
                        remaining = row["size"]
                        while block := source.read(min(storage.MIB, remaining+1)):
                            remaining -= len(block)
                            if remaining < 0:
                                abort(409, "文件长度异常")
                            digest.update(block)
                            out.write(block)
                        if remaining or digest.hexdigest() != row["sha"]:
                            abort(409, "文件校验失败，已取消打包")
            output.seek(0)
            response = send_file(output, mimetype="application/zip", as_attachment=True, download_name="files.zip")
            audit("批量下载", f"{len(files)} 个文件")
            return response
        except Exception:
            output.close()
            raise

