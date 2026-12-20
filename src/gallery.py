"""Account-owned photo libraries. No filesystem paths are accepted from clients."""
from contextlib import ExitStack
from datetime import date, datetime
import hashlib
import io
import json
import re
import secrets
import tempfile
import threading
import time
import zipfile

from flask import abort, g, jsonify, request, send_file
from PIL import Image, ImageOps
from werkzeug.exceptions import BadRequest

from src import storage
from src import accounts

MAX_SIZE = 15 * storage.MIB
CHUNK = 1024 * 512
MAX_PIXELS = 25_000_000
ZIP_LIMIT = 128 * storage.MIB
ZIP_COUNT = 2000
META_LIMIT = 2 * storage.MIB
FORMATS = {"JPEG": (".jpeg", ".jpg"), "PNG": (".png",), "WEBP": (".webp",)}
DECODERS = threading.BoundedSemaphore(2)
SCHEMA = """
CREATE TABLE IF NOT EXISTS photos(
 id INTEGER PRIMARY KEY AUTOINCREMENT, uid INTEGER NOT NULL, name TEXT NOT NULL,
 blob TEXT NOT NULL, sha TEXT NOT NULL, size INTEGER NOT NULL, width INTEGER, height INTEGER,
 taken TEXT NOT NULL, source TEXT NOT NULL, added INTEGER NOT NULL, favorite INTEGER DEFAULT 0,
 deleted INTEGER DEFAULT 0, UNIQUE(uid,sha));
CREATE TABLE IF NOT EXISTS thumbnails(pid INTEGER PRIMARY KEY, jpeg BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS albums(
 id INTEGER PRIMARY KEY AUTOINCREMENT, uid INTEGER NOT NULL, name TEXT COLLATE NOCASE NOT NULL,
 UNIQUE(uid,name));
CREATE TABLE IF NOT EXISTS album_items(aid INTEGER,pid INTEGER,PRIMARY KEY(aid,pid));
CREATE INDEX IF NOT EXISTS photo_albums ON album_items(pid,aid);
CREATE TABLE IF NOT EXISTS album_viewers(aid INTEGER,uid INTEGER,PRIMARY KEY(aid,uid));
CREATE TABLE IF NOT EXISTS photo_uploads(
 token TEXT PRIMARY KEY,uid INTEGER,name TEXT,sha TEXT,size INTEGER,day TEXT,updated INTEGER,
 offset INTEGER DEFAULT 0, UNIQUE(uid,sha));
CREATE TABLE IF NOT EXISTS photo_chunks(
 token TEXT,offset INTEGER,content BLOB NOT NULL,PRIMARY KEY(token,offset));
CREATE TRIGGER IF NOT EXISTS drop_photo_parts AFTER DELETE ON photo_uploads
 BEGIN DELETE FROM photo_chunks WHERE token=OLD.token; END;
"""


def capture_day(image, fallback):
    try:
        exif = image.getexif()
        nested = exif.get_ifd(0x8769)
        for value in (nested.get(36867), exif.get(36867), nested.get(36868), exif.get(306)):
            try:
                return datetime.strptime(str(value)[:10], "%Y:%m:%d").date().isoformat(), "拍摄日期"
            except ValueError:
                pass
    except (OSError, TypeError, ValueError, KeyError):
        pass
    try:
        return date.fromisoformat(fallback).isoformat(), "文件日期"
    except (ValueError, TypeError):
        return date.today().isoformat(), "上传日期"


def render_photo(stream, title, fallback, edge):
    """Decode only supported stills, apply orientation, then strip metadata on output."""
    try:
        with DECODERS, Image.open(stream, formats=list(FORMATS)) as src:
            if not title.lower().endswith(FORMATS[src.format]):
                abort(400, "文件扩展名与图片内容不一致")
            if src.width * src.height > MAX_PIXELS or max(src.size) > 16000:
                abort(400, "照片不能超过 2500 万像素，单边不能超过 16000 像素")
            if getattr(src, "is_animated", False):
                abort(400, "暂不支持动图")
            day, source = capture_day(src, fallback)
            # Force full decoding before accepting the original.
            src.load()
            ImageOps.exif_transpose(src, in_place=True)
            width, height = src.size
            src.thumbnail((edge, edge), Image.Resampling.LANCZOS)
            if src.has_transparency_data:
                rgba = src.convert("RGBA")
                rgb = Image.new("RGB", src.size, "white")
                rgb.paste(rgba, mask=rgba.getchannel("A"))
            else:
                rgb = src.convert("RGB")
            rgb.info.clear()
            buf = io.BytesIO()
            rgb.save(buf, "JPEG", quality=86)
            return buf.getvalue(), width, height, day, source
    except (OSError, SyntaxError, TypeError, ValueError, KeyError, Image.DecompressionBombError):
        abort(400, "图片损坏或格式不支持，请选择静态 JPEG、PNG、WebP")


def run(sql, *params):
    return g.db.execute(sql, params)


def one(sql, *params):
    return run(sql, *params).fetchone()


def uid():
    return g.user["id"]


def owner():
    if g.user["role"] == "guest":
        abort(403)
    return uid()


def album(aid):
    row = one("SELECT * FROM albums WHERE id=? AND uid=?", aid, owner())
    if not row:
        abort(404)
    return row


def own_photo(pid):
    row = one("SELECT * FROM photos WHERE id=? AND uid=?", pid, owner())
    if not row:
        abort(404)
    return row


def visible_photo(pid):
    row = one("""SELECT p.* FROM photos p WHERE p.id=? AND
              (p.uid=? OR (p.deleted=0 AND EXISTS(
                SELECT 1 FROM album_items i JOIN albums a ON i.aid=a.id
                JOIN album_viewers v ON a.id=v.aid
                WHERE i.pid=p.id AND a.uid=p.uid AND v.uid=?)))""", pid, uid(), uid())
    if not row:
        abort(404)
    return row


def summary():
    albums = {}
    photos = {}
    for a in run("""SELECT a.id,a.name,u.name AS creator,a.uid FROM albums a
                  JOIN users u ON u.id=a.uid WHERE a.uid=? OR EXISTS(
                  SELECT 1 FROM album_viewers v WHERE v.aid=a.id AND v.uid=?) ORDER BY a.id DESC""",
                 uid(), uid()):
        albums[a["id"]] = dict(id=a["id"], name=a["name"], creator=a["creator"],
                               mine=a["uid"] == uid(), viewers=[], ids=[])
    for v in run("""SELECT a.id AS aid,u.id,u.name FROM albums a JOIN album_viewers v
                  ON a.id=v.aid JOIN users u ON v.uid=u.id WHERE a.uid=?""", uid()):
        albums[v["aid"]]["viewers"].append(dict(id=v["id"], name=v["name"]))
    for p in run("""SELECT id,name,width,height,taken,source,size,favorite,deleted FROM photos
                 WHERE uid=? ORDER BY taken DESC,id DESC""", uid()):
        photos[p["id"]] = dict(p, mine=True)
    for p in run("""SELECT a.id AS aid,p.id,p.width,p.height,p.taken,p.deleted FROM album_items i
                 JOIN albums a ON a.id=i.aid JOIN photos p ON p.id=i.pid AND p.uid=a.uid
                 WHERE a.uid=? OR (p.deleted=0 AND EXISTS(
                 SELECT 1 FROM album_viewers v WHERE v.aid=a.id AND v.uid=?))
                 ORDER BY p.taken DESC,p.id DESC""", uid(), uid()):
        if p["deleted"]:
            continue
        albums[p["aid"]]["ids"].append(p["id"])
        if p["id"] not in photos:
            photos[p["id"]] = dict(id=p["id"], mine=False, taken=p["taken"],
                                    width=p["width"], height=p["height"])
    return dict(photos=list(photos.values()), albums=list(albums.values()), chunk=CHUNK,
                max_size=MAX_SIZE)


def upload(token):
    row = one("SELECT * FROM photo_uploads WHERE token=? AND uid=?", token, owner())
    if not row:
        abort(404)
    if row["updated"] < time.time() - 86400:
        abort(409, "上传已过期，请重新选择")
    return row


def original(root, photo):
    return storage.objects(root, storage.pool(g.db, 1)) / photo["blob"]


def record_photo(title, obj, info, favorite=0):
    blob, size, sha = obj
    thumb, width, height, taken, source = info
    pid = run("""INSERT INTO photos(uid,name,blob,size,sha,width,height,taken,source,added,favorite)
              VALUES(?,?,?,?,?,?,?,?,?,?,?)""", uid(), title, blob, size, sha, width,
              height, taken, source, int(time.time()), favorite).lastrowid
    run("INSERT INTO thumbnails VALUES(?,?)", pid, thumb)
    return pid


def archive_items(archive, name):
    entries = archive.infolist()
    if not 2 <= len(entries) <= ZIP_COUNT+1 or entries[-1].filename != "photos.json":
        raise ValueError
    if entries[-1].file_size > META_LIMIT or any(
            i.compress_type != zipfile.ZIP_STORED or i.compress_size != i.file_size
            or i.flag_bits & 1 for i in entries):
        raise ValueError
    items = json.loads(archive.read(entries[-1]))
    if not isinstance(items, list) or len(items) != len(entries)-1:
        raise ValueError
    total = 0
    seen = set()
    for item, entry in zip(items, entries):
        if not isinstance(item, dict) or not all(isinstance(item.get(k), str)
                for k in ("path", "sha", "name", "taken")):
            raise ValueError
        if (not re.fullmatch(r"originals/[0-9]+\.(jpg|jpeg|png|webp)", entry.filename)
                or entry.filename != item["path"] or entry.filename in seen
                or not 0 < entry.file_size <= MAX_SIZE or not re.fullmatch("[0-9a-f]{64}", item["sha"])
                or name(item["name"]) != item["name"] or item.get("favorite") not in (0, 1)
                or not isinstance(item.get("albums"), list)
                or any(not isinstance(a, str) or name(a) != a for a in item["albums"])):
            raise ValueError
        total += entry.file_size
        seen.add(entry.filename)
    if total > ZIP_LIMIT:
        raise ValueError
    return items


def private_copy(title):
    # Never add imported images to a pre-existing (possibly shared) album.
    candidate = title
    n = 1
    while one("SELECT 1 FROM albums WHERE uid=? AND name=?", uid(), candidate):
        n += 1
        candidate = title.encode()[:208].decode("utf-8", errors="ignore") + f" (导入 {n})"
    return run("INSERT INTO albums(uid,name) VALUES(?,?)", uid(), candidate).lastrowid


def install(app, root, audit, name):
    @app.post("/api/gallery/uploads")
    def start_photo():
        user = owner()
        if request.form.get("uid", type=int) != user:
            abort(403)
        title = name(request.form["name"])
        if not title.lower().endswith(sum(FORMATS.values(), ())):
            abort(400, "仅支持 JPG、PNG、WebP")
        size = request.form.get("size", type=int)
        digest = request.form["sha"]
        if not size or not 0 < size <= MAX_SIZE or not re.fullmatch("[0-9a-f]{64}", digest):
            abort(400, "照片大小或校验信息无效")
        now = int(time.time())
        run("DELETE FROM photo_uploads WHERE updated<?", now-86400)
        exists = one("SELECT id,deleted FROM photos WHERE uid=? AND sha=?", user, digest)
        if exists:
            g.db.commit()
            return jsonify(status="trash" if exists["deleted"] else "duplicate", id=exists["id"])
        existing = one("SELECT * FROM photo_uploads WHERE uid=? AND sha=?", user, digest)
        if existing:
            if existing["size"] != size:
                abort(409, "续传文件长度不符")
            run("UPDATE photo_uploads SET updated=? WHERE token=?", now, existing["token"])
            g.db.commit()
            return jsonify(status="resume", token=existing["token"], offset=existing["offset"])
        storage.check_quota(g.db, storage.pool(g.db, 1), size)
        if one("SELECT count(*) FROM photo_uploads WHERE uid=?", user)[0] >= 4:
            abort(409, "已有 4 个未完成上传，请继续上传或清理暂存")
        token = secrets.token_hex(16)
        run("""INSERT INTO photo_uploads(token,uid,name,sha,size,day,updated)
               VALUES(?,?,?,?,?,?,?)""", token, user, title, digest, size, request.form.get("day", "")[:10], now)
        g.db.commit()
        return jsonify(status="new", token=token, offset=0)

    @app.post("/api/gallery/uploads/<token>/chunk")
    def send_chunk(token):
        task = upload(token)
        pos = request.form.get("offset", type=int)
        if pos != task["offset"]:
            abort(409, "上传进度已变化，请重试")
        data = request.files["chunk"].stream.read(CHUNK+1)
        if not data or len(data) != min(CHUNK, task["size"] - pos):
            abort(400, "分块长度不符")
        run("INSERT INTO photo_chunks VALUES(?,?,?)", token, pos, data)
        run("UPDATE photo_uploads SET offset=?,updated=? WHERE token=?",
            pos+len(data), int(time.time()), token)
        g.db.commit()
        return jsonify(offset=pos+len(data))

    @app.post("/api/gallery/uploads/clear")
    def clear_staging():
        run("DELETE FROM photo_uploads WHERE uid=?", owner())
        return audit("清理照片暂存", "未完成的上传")

    @app.post("/api/gallery/uploads/<token>/finish")
    def finish_photo(token):
        task = upload(token)
        if task["offset"] != task["size"]:
            abort(409, "照片尚未上传完成")
        buf = io.BytesIO()
        digest = hashlib.sha256()
        for row in run("SELECT content FROM photo_chunks WHERE token=? ORDER BY offset", token):
            buf.write(row[0])
            digest.update(row[0])
        if digest.hexdigest() != task["sha"] or buf.tell() != task["size"]:
            run("DELETE FROM photo_uploads WHERE token=?", token)
            g.db.commit()
            abort(400, "原件校验失败，请重新选择照片")
        try:
            info = render_photo(buf, task["name"], task["day"], 480)
        except BadRequest:
            run("DELETE FROM photo_uploads WHERE token=?", token)
            g.db.commit()
            raise
        pool = storage.pool(g.db, 1)
        storage.check_quota(g.db, pool, task["size"])
        buf.seek(0)
        with storage.store(root, pool, buf, task["sha"]) as obj:
            pid = record_photo(task["name"], obj, info)
            run("DELETE FROM photo_uploads WHERE token=?", token)
            audit("照片备份", "私人图库")
            return jsonify(status="saved", id=pid)

    @app.get("/api/gallery/photos/<int:pid>/<kind>")
    def photo_data(pid, kind):
        if kind == "original":
            photo = own_photo(pid)
            return send_file(original(root, photo), as_attachment=True,
                             mimetype="application/octet-stream", download_name=photo["name"])
        photo = visible_photo(pid)
        if kind == "thumb":
            data = one("SELECT jpeg FROM thumbnails WHERE pid=?", pid)[0]
        elif kind == "preview":
            with original(root, photo).open("rb") as f:
                data = render_photo(f, photo["name"], None, 1600)[0]
        else:
            abort(404)
        return send_file(io.BytesIO(data), mimetype="image/jpeg")

    @app.post("/api/gallery/photos/<int:pid>/<op>")
    def update_photo(pid, op):
        p = own_photo(pid)
        if op == "favorite" and not p["deleted"]:
            run("UPDATE photos SET favorite=1-favorite WHERE id=?", pid)
        elif op == "trash" and not p["deleted"]:
            run("UPDATE photos SET deleted=1 WHERE id=?", pid)
            run("DELETE FROM album_items WHERE pid=?", pid)
        elif op == "restore" and p["deleted"]:
            run("UPDATE photos SET deleted=0 WHERE id=?", pid)
        else:
            abort(409, "照片状态已变化")
        return audit({"favorite": "切换照片收藏", "trash": "移入照片回收站", "restore": "恢复照片"}[op],
                     "私人图库")

    @app.post("/api/gallery/albums")
    def create_album():
        aid = run("INSERT INTO albums(uid,name) VALUES(?,?)", owner(), name(request.form["name"])).lastrowid
        audit("创建相册", "私人图库")
        return jsonify(ok=True, album=aid)

    @app.post("/api/gallery/albums/<int:aid>/<op>")
    def change_album(aid, op):
        album(aid)
        if op == "rename":
            run("UPDATE albums SET name=? WHERE id=?", name(request.form["name"]), aid)
        elif op == "delete":
            run("DELETE FROM album_items WHERE aid=?", aid)
            run("DELETE FROM album_viewers WHERE aid=?", aid)
            run("DELETE FROM albums WHERE id=?", aid)
        elif op in ("add", "remove"):
            ids = request.form.getlist("id")
            if not ids or len(ids) > 500:
                abort(400, "每次请选择 1 至 500 张照片")
            for pid in ids:
                if not pid.isascii() or not pid.isdigit() or len(pid) > 18 or own_photo(int(pid))["deleted"]:
                    abort(400, "无效的照片")
                if op == "add":
                    run("INSERT OR IGNORE INTO album_items VALUES(?,?)", aid, pid)
                else:
                    run("DELETE FROM album_items WHERE aid=? AND pid=?", aid, pid)
        elif op == "share":
            target = one("SELECT id FROM users WHERE name=?", request.form["username"].strip())
            if not target or target["id"] == uid():
                abort(400, "请输入其他已存在的账号")
            run("INSERT OR IGNORE INTO album_viewers VALUES(?,?)", aid, target["id"])
        elif op == "revoke":
            run("DELETE FROM album_viewers WHERE aid=? AND uid=?", aid, request.form["uid"])
        else:
            abort(404)
        return audit({"rename": "重命名相册", "delete": "删除相册", "add": "照片加入相册",
                      "remove": "从相册移除", "share": "分享相册", "revoke": "撤销相册分享"}[op],
                     "私人图库")

    @app.get("/api/gallery/export")
    def export_photos():
        user = owner()
        photos = run("""SELECT id,name,blob,sha,size,taken,favorite FROM photos
                        WHERE uid=? AND deleted=0 ORDER BY id""", user).fetchall()
        if not photos:
            abort(409, "没有可导出的照片")
        if len(photos) > ZIP_COUNT or sum(p["size"] for p in photos) > ZIP_LIMIT:
            abort(409, "批量导出限 128 MiB、2000 张，请单独下载原图")
        target = tempfile.SpooledTemporaryFile(max_size=4 * storage.MIB)
        try:
            items = []
            with zipfile.ZipFile(target, "w") as z:
                for p in photos:
                    item = {k: p[k] for k in ("name", "taken", "favorite", "sha")}
                    item["path"] = f"originals/{p['id']}." + p["name"].rsplit(".", 1)[1].lower()
                    item["albums"] = [r[0] for r in run("""SELECT a.name FROM albums a
                                      JOIN album_items i ON i.aid=a.id WHERE i.pid=? AND a.uid=?""",
                                      p["id"], user)]
                    with original(root, p).open("rb") as src, z.open(item["path"], "w") as out:
                        digest = hashlib.sha256()
                        while block := src.read(storage.MIB):
                            digest.update(block)
                            out.write(block)
                        if digest.hexdigest() != p["sha"]:
                            abort(409, "原图校验失败，导出已取消")
                    items.append(item)
                meta = json.dumps(items, ensure_ascii=False, indent=2).encode()
                if len(meta) > META_LIMIT:
                    abort(409, "图库清单超过 2 MiB")
                z.writestr("photos.json", meta)
            target.seek(0)
            return send_file(target, mimetype="application/zip", as_attachment=True, download_name="photos.zip")
        except Exception:
            target.close()
            raise

    @app.post("/api/gallery/import")
    def import_gallery():
        user = owner()
        request.max_content_length = 132 * storage.MIB
        file = request.files["file"]
        if request.form.get("uid", type=int) != user:
            abort(403)
        try:
            with zipfile.ZipFile(file.stream) as archive, ExitStack() as stack:
                items = archive_items(archive, name)
                g.db.execute("BEGIN IMMEDIATE")
                accounts.recheck("gallery")
                pool = storage.pool(g.db, 1)
                created = 0
                albums = {}
                for item in items:
                    data = archive.read(item["path"])
                    if hashlib.sha256(data).hexdigest() != item["sha"]:
                        raise ValueError
                    if one("SELECT 1 FROM photos WHERE uid=? AND sha=?", user, item["sha"]):
                        continue
                    storage.check_quota(g.db, pool, len(data))
                    with io.BytesIO(data) as stream:
                        info = render_photo(stream, item["name"], item["taken"], 480)
                        stream.seek(0)
                        obj = stack.enter_context(storage.store(root, pool, stream, item["sha"]))
                    pid = record_photo(item["name"], obj, info, item["favorite"])
                    created += 1
                    for title in item["albums"]:
                        if title not in albums:
                            albums[title] = private_copy(title)
                        run("INSERT OR IGNORE INTO album_items VALUES(?,?)", albums[title], pid)
                audit("导入图库", "私人图库")
                return jsonify(ok=True, message=f"导入 {created} 张，跳过 {len(items)-created} 张重复照片")
        except (ValueError, zipfile.BadZipFile, EOFError, RecursionError, NotImplementedError):
            abort(400, "图库包格式不正确或校验失败，未导入照片")

