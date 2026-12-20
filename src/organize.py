"""Version-aware file management. All mutations run in app.py's IMMEDIATE transaction."""
from contextlib import ExitStack
import hashlib
import io
import json
from pathlib import Path
import re
import time

from flask import abort, g, jsonify, request, send_file

from src import assistant
from src import storage
from src.transfers import title_for


def sql(query, *args):
    return g.db.execute(query, args)


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def version_stats():
    return {row["fid"]: dict(row) for row in sql("""SELECT fid,count(*) AS count,
        sum(size) AS bytes,sum(pinned) AS pins,max(id) AS latest FROM versions GROUP BY fid""")}


def describe(f, stats):
    meta = stats.get(f["id"], {})
    return dict(count=meta.get("count", 0), bytes=meta.get("bytes", 0),
                pins=meta.get("pins", 0), stamp=fingerprint(
                    [[f[k] for k in ("id","sid","name","size","sha","mtime","deleted")], meta]))


def summary(files):
    stats = version_stats()
    return {f["id"]: describe(f, stats) for f in files}


def checked_path(folder, item):
    if not re.fullmatch("[0-9a-f]{40}", item["blob"]):
        abort(409, "对象标识无效")
    path = folder / item["blob"]
    if path.is_symlink() or not path.is_file() or path.stat().st_size != item["size"]:
        abort(409, "原件不可用")
    with path.open("rb") as source:
        if hashlib.file_digest(source, "sha256").hexdigest() != item["sha"]:
            abort(409, "原件校验失败")
    return path


def retained(pool, removed):
    """Estimate unique bytes retained by other database references, without scanning disks."""
    refs = {}
    for row in sql("""SELECT f.blob,count(*) n FROM files f JOIN shares s ON s.id=f.sid
                      WHERE s.pool=? GROUP BY f.blob""", pool):
        refs[row[0]] = row[1]
    for blob, n in sql("""SELECT v.blob,count(*) FROM versions v JOIN files f ON f.id=v.fid
                          JOIN shares s ON s.id=f.sid WHERE s.pool=? GROUP BY v.blob""", pool):
        refs[blob] = refs.get(blob, 0)+n
    for blob, n in sql("""SELECT json_extract(j.value,'$.blob'),count(*) FROM points p
                 JOIN shares s ON s.id=p.sid,json_each(p.manifest) j
                 WHERE p.kind='snapshot' AND s.pool=? GROUP BY 1""", pool):
        refs[blob] = refs.get(blob, 0)+n
    unique = {}
    for r in removed:
        refs[r["blob"]] -= 1
        unique[r["blob"]] = r["size"]
    return sum(size for blob, size in unique.items() if refs[blob] > 0)


def install(app, root, allow, admin, audit, name):
    def current(fid, write=False):
        if not 0 < fid < 2**63:
            abort(400)
        row = sql("SELECT * FROM files WHERE id=? AND sid IS NOT NULL", fid).fetchone()
        if not row:
            abort(404)
        allow(row["sid"], write)
        return row

    def version(fid, vid):
        if not 0 < vid < 2**63:
            abort(400)
        v = sql("SELECT * FROM versions WHERE id=? AND fid=?", vid, fid).fetchone()
        if not v:
            abort(404)
        return v

    def require_live(fid, write=False):
        row = current(fid, write)
        if row["deleted"]:
            abort(404)
        pool = storage.share_pool(g.db, row["sid"])
        return row, pool, storage.objects(root, pool)

    @app.get("/api/library/<int:fid>")
    def timeline(fid):
        sql("BEGIN")
        f, _, folder = require_live(fid)
        versions = [dict(v) for v in sql("""SELECT id,size,sha,mtime,saved,note,pinned
                     FROM versions WHERE fid=? ORDER BY id DESC""", fid)]
        text = None
        if assistant.kind(f["name"]) in ("text", "sheet") and f["size"] <= 65536:
            try:
                raw = checked_path(folder, f).read_bytes().decode("utf-8")
                if "\0" not in raw:
                    text = raw
            except UnicodeDecodeError:
                pass
        return jsonify(versions=versions, text=text, stamp=describe(f, version_stats())["stamp"],
                       name=f["name"], sha=f["sha"], sid=f["sid"], size=f["size"])

    @app.get("/api/library/<int:fid>/<int:vid>/download")
    def historical_download(fid, vid):
        sql("BEGIN")
        f, _, folder = require_live(fid)
        v = version(fid, vid)
        return send_file(checked_path(folder, v), as_attachment=True, mimetype="application/octet-stream",
                         download_name=f"v{vid}-"+f["name"])

    @app.post("/api/library/<int:fid>/<op>")
    def revision_change(fid, op):
        f, pool, folder = require_live(fid, op != "diff")
        if request.form["stamp"] != describe(f, version_stats())["stamp"]:
            abort(409, "文件已变化，请重新打开版本记录")
        note = request.form.get("note", "").strip()
        if len(note) > 100 or not note.isprintable():
            abort(400, "备注最多 100 字")
        if op in ("recover", "pin", "diff"):
            v = version(fid, request.form.get("vid", 0, type=int))
            if op == "pin":
                sql("UPDATE versions SET pinned=1-pinned WHERE id=?", v["id"])
                return audit("切换版本保护", f["name"])
            if op == "diff":
                import difflib
                try:
                    left = assistant.read_lines(folder, dict(v, name=f["name"]))
                    right = assistant.read_lines(folder, f)
                except assistant.Unreadable as exc:
                    abort(422, str(exc))
                if max(len(left), len(right)) > 600:
                    abort(422, "每版最多对比 600 行")
                return jsonify(diff=list(difflib.unified_diff(left, right, "历史版本", "当前版本", lineterm="")))
        with ExitStack() as stack:
            if op == "recover":
                checked_path(folder, v)
                obj = (v["blob"], v["size"], v["sha"])
            elif op in ("upload", "edit"):
                if op == "edit":
                    data = request.form["text"].encode()
                    if (assistant.kind(f["name"]) not in ("text","sheet") or len(data)>65536
                            or f["size"]>65536 or b"\0" in data):
                        abort(400, "仅支持 64 KiB 内的 UTF-8 文本")
                    existing = checked_path(folder,f).read_bytes()
                    try:
                        existing.decode("utf-8")
                    except UnicodeDecodeError:
                        abort(400,"仅支持 UTF-8 文本")
                    if b"\0" in existing:
                        abort(400,"不支持二进制内容")
                    if b"\r\n" in existing:
                        data = data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
                    if len(data)>65536:
                        abort(400,"正文超过 64 KiB")
                    stream = io.BytesIO(data)
                else:
                    part = request.files["file"]
                    if Path(part.filename).suffix.lower() != Path(f["name"]).suffix.lower():
                        abort(400, "新版本的扩展名须与原文件相同")
                    stream = part.stream
                obj = stack.enter_context(storage.store(root, pool, stream))
            else:
                abort(404)
            if obj[2] == f["sha"]:
                abort(409, "内容与当前版本相同")
            checked_path(folder, f)
            storage.check_quota(g.db, pool, obj[1])
            sql("UPDATE files SET blob=?,size=?,sha=?,mtime=? WHERE id=?", *obj, int(time.time()), fid)
            sql("UPDATE versions SET note=? WHERE id=(SELECT max(id) FROM versions WHERE fid=?)", note, fid)
            return audit("还原历史版本" if op=="recover" else "保存新版本", f["name"])

    @app.post("/api/library/batch")
    def batch():
        op, refs = request.form["op"], request.form.getlist("ref")
        labels = dict(copy="批量复制", move="批量移动", rename="批量重命名", trash="批量移入回收站",
                      restore="批量恢复", purge="永久移除", prune="清理历史版本")
        if not 1 <= len(refs) <= 50 or op not in labels:
            abort(400, "请选择 1 至 50 份文件")
        cleanup = op in ("purge","prune")
        if cleanup:
            admin()
        stats, files = version_stats(), {}
        for ref in refs:
            if not re.fullmatch("[0-9]{1,18}:[0-9a-f]{64}", ref):
                abort(400)
            fid, stamp = ref.split(":")
            f = current(int(fid), op!="copy")
            if (f["id"] in files or describe(f, stats)["stamp"] != stamp
                    or bool(f["deleted"]) != (op in ("purge","restore"))):
                abort(409, "选择已过期或重复，请刷新")
            files[f["id"]] = f
        source = next(iter(files.values()))["sid"]
        if any(f["sid"] != source for f in files.values()):
            abort(400, "请选择同一共享的文件")
        dest = source
        if op in ("copy","move"):
            dest = request.form.get("dest", type=int)
            if not dest or not 0 < dest < 2**63 or dest == source:
                abort(400, "请选择其他目标共享")
            allow(dest, True)
        src, dst = storage.share_pool(g.db, source), storage.share_pool(g.db, dest)
        folder = storage.objects(root, src)
        storage.objects(root, dst)
        cross = src["id"] != dst["id"]
        total = sum(f["size"] for f in files.values())
        if op in ("move","copy"):
            if cross and total > 64*storage.MIB:
                abort(400, "跨池批次最多 64 MiB")
            if cross or op == "copy":
                storage.check_quota(g.db, dst, total)
        prefix = name(request.form["prefix"]) if op=="rename" else ""
        keep = request.form.get("keep", 1, type=int)
        if op=="prune" and request.form.get("keep") not in ("0","1","3","5"):
            abort(400)
        plan, removed, reserved = [], [], set()
        for fid,f in files.items():
            if op=="move" and fid in stats:
                abort(409, "含历史版本，请复制当前内容，历史保留在原共享")
            title = f["name"]
            if op in ("copy","move","restore","rename"):
                def exists(candidate):
                    return candidate.lower() in reserved or sql(
                        "SELECT 1 FROM files WHERE sid=? AND name=? AND deleted=0",dest,candidate).fetchone()
                title = title_for(name(prefix+title), exists, "keep")
                reserved.add(title.lower())
            old = []
            if cleanup:
                history = sql("SELECT * FROM versions WHERE fid=? ORDER BY id DESC",fid).fetchall()
                if op=="purge":
                    if any(v["pinned"] for v in history):
                        abort(409,"有受保护的历史版本，请先恢复文件并解除保护")
                    old = [f,*history]
                else:
                    old = [v for v in history[keep:] if not v["pinned"]]
                removed.extend(old)
            plan.append(dict(id=fid, before=f["name"], after=title, count=len(old),
                             bytes=sum(r["size"] for r in old) if cleanup else f["size"]))
        preview = dict(items=plan, total=sum(p["bytes"] for p in plan),
                       shared=retained(src["id"],removed) if removed else 0)
        token = fingerprint([g.user["id"],op,refs,dest,keep,preview,[r["id"] for r in removed]])
        if "confirm" not in request.form:
            return jsonify(**preview, token=token)
        if request.form["confirm"] != token:
            abort(409,"预览已变化，请重新核对")
        if cleanup and request.form.get("ack") != "确认清理":
            abort(400,"请输入确认清理")
        now = int(time.time())
        with ExitStack() as stack:
            if op=="prune":
                g.db.executemany("DELETE FROM versions WHERE id=? AND pinned=0",[(v["id"],) for v in removed])
            for p in plan:
                fid, title = p["id"],p["after"]
                f = files[fid]
                if op=="purge":
                    sql("DELETE FROM versions WHERE fid=?",fid)
                    sql("DELETE FROM file_stars WHERE fid=?",fid)
                    sql("DELETE FROM transfers WHERE fid=?",fid)
                    # Reserve the old ID so that stale links cannot resolve to another file.
                    sql("UPDATE files SET sid=NULL,name=NULL,blob=NULL,size=0,sha=NULL,mtime=0,deleted=2 WHERE id=?",fid)
                elif op in ("restore","trash","rename"):
                    sql("UPDATE files SET name=?,deleted=?,mtime=? WHERE id=?",title,int(op=="trash"),now,fid)
                elif op in ("move","copy"):
                    blob = f["blob"]
                    if cross:
                        with checked_path(folder,f).open("rb") as stream:
                            blob = stack.enter_context(storage.store(root,dst,stream,f["sha"]))[0]
                    if op=="move":
                        sql("UPDATE files SET sid=?,name=?,blob=?,mtime=? WHERE id=?",dest,title,blob,now,fid)
                    else:
                        sql("INSERT INTO files(sid,name,blob,size,sha,mtime) VALUES(?,?,?,?,?,?)",
                            dest,title,blob,f["size"],f["sha"],now)
            return audit(labels[op],f"{len(plan)} 份文件")


    @app.post("/api/library/samples")
    def library_samples():
        admin()
        if not storage.demo():
            abort(403)
        examples = {
            "观测计划.md": ["# 周末观测\n时间 08:00\n地点 南码头", "# 周末观测\n时间 07:30\n地点 东码头",
                        "# 周末观测\n时间 07:30\n地点 东码头\n携带观测记录表"],
            "物资预算.csv": ["器材,数量\n相机,2\n望远镜,4", "器材,数量\n相机,3\n望远镜,6"],
            "行前检查.txt": ["核对船票\n检查电池\n收好记录板"],
            "天气记录.txt": ["晴，微风，能见度良好"],
            "旧草稿.txt": ["活动方案草稿，仅供演示"],
        }
        pool = storage.pool(g.db,1)
        storage.check_quota(g.db,pool,sum(len(t.encode()) for group in examples.values() for t in group))
        sid = sql("INSERT INTO shares(name) VALUES('版本实验室')").lastrowid
        with ExitStack() as stack:
            for title, group in examples.items():
                for i, text in enumerate(group):
                    obj = stack.enter_context(storage.store(root,pool,io.BytesIO(text.encode())))
                    ts = int(time.time())-(len(group)-1-i)*86400
                    if not i:
                        fid = sql("INSERT INTO files(sid,name,blob,size,sha,mtime,deleted) VALUES(?,?,?,?,?,?,?)",
                                  sid,title,*obj,ts,int(title=="旧草稿.txt")).lastrowid
                    else:
                        sql("UPDATE files SET blob=?,size=?,sha=?,mtime=? WHERE id=?",*obj,ts,fid)
            audit("创建版本样例","版本实验室")
            return jsonify(sid=sid)

