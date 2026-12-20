"""Bounded, on-demand retrieval over live shared files. No outbound requests."""
from collections import Counter
from contextlib import ExitStack
from difflib import SequenceMatcher
import hashlib
import io
from pathlib import Path
import re
import threading
import time
from xml.parsers import expat
import zipfile
import zlib

from flask import abort, g, jsonify, request
from werkzeug.exceptions import ServiceUnavailable

from src import storage
from src import accounts


SCHEMA = """
CREATE TABLE IF NOT EXISTS file_stars(
 uid INTEGER, fid INTEGER, added INTEGER, PRIMARY KEY(uid,fid));
CREATE TABLE IF NOT EXISTS queries(
 id INTEGER PRIMARY KEY, uid INTEGER, query TEXT, mode TEXT, UNIQUE(uid,query,mode));
"""
TEXT = {"txt", "md", "markdown", "log", "json", "yaml", "yml", "ini", "rst", "srt"}
SHEETS = {"csv", "tsv"}
MAX_FILE = 256 * 1024
MAX_BYTES = 8 * storage.MIB
MAX_FILES = 500
MAX_LINES = 12000
SECONDS = 5
CLIP = 240
SAMPLES = {
    "海岛观测 · 出行手册.md": """# 海岛观测计划
周六的集合时间为早上 07:30，地点在东码头候船厅。
08:00 乘船前往灯塔岛，09:10 开始潮间带观察。
午餐在海洋站食堂，餐费已包含在活动预算中。
返程船票为下午 16:40，请于 16:20 前到达西码头。
遇到大风停航时，改在海洋馆参加室内课程。""",
    "行前会议纪要.txt": """海洋社 · 周四例会
集合时间已和船班确认，周六 07:30 在东码头签到，领队分发观测卡。
每组携带一台相机和两副望远镜，午餐后轮换记录员。
物资预算由记录组统一登记，凭票报销。
遇到大风停航，由领队在出发前一天通知所有小组。""",
    "活动预算.csv": """项目,人数,单价,金额
往返船票,12,80,960
午餐,12,35,420
场地,1,300,300
活动预算合计, , ,1680 元""",
    "物资清单 v1.txt": """观测器材
望远镜 4 副
相机 2 台
记录板 6 块
纸质地图 2 张""",
    "物资清单 v2.txt": """观测器材
望远镜 6 副
相机 3 台
记录板 6 块
备用电池 12 节
防水袋 12 个""",
    "现场记录模板.md": """# 潮间带观察
记录员姓名与小组编号
记录观测时间、潮位与天气。
记录物种名称、数量与发现位置。
将相机照片编号填入对应观察条目。""",
}
DEMO_SHARE = "海岛观测队"
VISIBLE = """SELECT f.*,s.name AS folder,s.pool,
             EXISTS(SELECT 1 FROM file_stars WHERE uid=:uid AND fid=f.id) AS starred
             FROM files f JOIN shares s ON s.id=f.sid
             WHERE f.deleted=0 AND (:admin OR EXISTS
               (SELECT 1 FROM access WHERE uid=:uid AND sid=f.sid AND mode IN ('read','write')))"""


def visible(where="", **args):
    return g.db.execute(VISIBLE + " " + where,
                        dict(uid=g.user["id"], admin=g.user["role"] == "admin", **args))


def kind(title):
    suffix = Path(title).suffix.lower().lstrip(".")
    if suffix in TEXT:
        return "text"
    if suffix in SHEETS:
        return "sheet"
    return "docx" if suffix == "docx" else "other"


def info(row):
    return dict({key: row[key] for key in ("id", "sid", "name", "folder", "sha", "size", "mtime")},
                kind=kind(row["name"]), starred=bool(row["starred"]))


def summary():
    stars = visible("AND starred=1 ORDER BY (SELECT added FROM file_stars WHERE uid=:uid AND fid=f.id) DESC")
    queries = g.db.execute("SELECT id,query,mode FROM queries WHERE uid=? ORDER BY id DESC",
                           (g.user["id"],))
    return dict(stars=[r["id"] for r in stars], history=[dict(r) for r in queries],
                sample=any(s[0] == DEMO_SHARE for s in g.db.execute("SELECT name FROM shares"))
                if g.user["role"] == "admin" else False)


def directory(root, row):
    return storage.objects(root, storage.pool(g.db, row["pool"]))


def live(fid, sha=None):
    if not isinstance(fid, int) or not 0 < fid < 2**63:
        abort(400)
    row = visible("AND f.id=:fid", fid=fid).fetchone()
    if row is None:
        abort(404)
    if sha is not None and row["sha"] != sha:
        abort(409, "文件内容已变更，请重新查询")
    return row


def word_paragraphs(data):
    """Read only the main Word document, without extracting or following links."""
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        try:
            part = archive.getinfo("word/document.xml")
        except KeyError:
            raise ValueError from None
        if (part.file_size > MAX_FILE * 4 or part.flag_bits & 1 or
                part.compress_type not in (zipfile.ZIP_DEFLATED, zipfile.ZIP_STORED)):
            raise ValueError
        with archive.open(part) as stream:
            xml = stream.read(MAX_FILE * 4 + 1)
        if len(xml) != part.file_size:
            raise ValueError
    parser = expat.ParserCreate()
    output = []
    in_text = False

    def reject(*args):
        raise ValueError

    def start(tag, attrs):
        nonlocal in_text
        local = tag.rsplit(":", 1)[-1]
        in_text = local == "t"
        if local in ("tab", "br", "cr"):
            output.append(" ")

    def end(tag):
        nonlocal in_text
        in_text = False
        if tag.rsplit(":", 1)[-1] == "p":
            output.append("\n")

    parser.StartDoctypeDeclHandler = reject
    parser.StartElementHandler = start
    parser.EndElementHandler = end
    parser.CharacterDataHandler = lambda value: output.append(value.replace("\n", " ")) if in_text else None
    parser.Parse(xml, True)
    return "".join(output)


class Unreadable(ValueError):
    pass


def read_lines(folder, row):
    if kind(row["name"]) == "other":
        raise Unreadable("此格式仅支持文件名检索")
    if row["size"] > MAX_FILE:
        raise Unreadable("正文预览上限为 256 KiB")
    path = folder / row["blob"]
    if not re.fullmatch("[0-9a-f]{40}", row["blob"]) or path.is_symlink() or not path.is_file():
        raise Unreadable("文件对象不可用")
    with path.open("rb") as source:
        data = source.read(MAX_FILE + 1)
    if len(data) != row["size"] or hashlib.sha256(data).hexdigest() != row["sha"]:
        raise Unreadable("文件校验未通过")
    try:
        if kind(row["name"]) == "docx":
            content = word_paragraphs(data)
        else:
            try:
                content = data.decode("utf-8-sig")
            except UnicodeDecodeError:
                content = data.decode("gb18030")
        lines = content.splitlines()
        if len(lines) > MAX_LINES or len(content) > MAX_FILE or "\0" in content:
            raise ValueError
        return lines
    except (ValueError, zipfile.BadZipFile, RuntimeError, expat.ExpatError,
            LookupError, zlib.error, EOFError, OSError, OverflowError):
        raise Unreadable("无法提取正文，请检查文件格式、编码或行数") from None


def document(root, fid, sha):
    row = live(fid, sha)
    try:
        return row, read_lines(directory(root, row), row)
    except Unreadable as exc:
        abort(422, str(exc))


def terms_for(query, ask):
    # Preserve exact phrases. Only question mode adds overlapping Chinese pairs.
    value = query.lower()
    if ask:
        value = re.sub("请问|请帮我|告诉我|什么时候|在哪里|在哪儿|几点|如何|怎么办|怎么|多少钱|多少|什么|哪些|哪里|的|是|吗|呢|了", " ", value)
    words = re.findall(r"[\u3400-\u9fff]+|[a-z0-9]+|[^\W_]+", value)
    terms = dict.fromkeys(words, 6)
    if ask:
        for word in words:
            if len(word) > 2 and "\u3400" <= word[0] <= "\u9fff":
                for i in range(len(word) - 1):
                    terms.setdefault(word[i:i+2], 2)
    if not terms or len(terms) > 64:
        abort(400, "请填写具体关键词，或缩短问题")
    return terms


def excerpt(text, offset):
    return ("…" if offset else "") + text[offset:offset+CLIP] + ("…" if len(text) > offset+CLIP else "")


def best_lines(lines, terms, ask, title, check):
    title = title.lower()
    names = {term for term in terms if term in title}
    matches = set(names)
    best, score = [], 0
    for number, line in enumerate(lines, 1):
        if number % 128 == 0:
            check()
        lower = line.lower()
        found = [t for t in terms if t in lower]
        if not found:
            continue
        matches.update(found)
        anchor = max(found, key=lambda t: (terms[t], len(t)))
        offset = max(0, lower.index(anchor) - 60)
        clip = excerpt(line, offset)
        normalized = clip.lower()
        weight = sum(terms[t] for t in found if t in normalized)
        if weight > score:
            best = []
            score = weight
        if weight == score and len(best) < 2:
            best.append(dict(line=number, start=offset, text=clip))
    if ask:
        # Require an exact word or more than one Chinese pair. A title is not an answer.
        if not best or score < 4:
            return None
    elif len(matches) != len(terms):
        return None
    boost = int(bool(names)) if ask else 8 * len(names)
    return score + boost, best


def highlights(query, items):
    """Surface literal times and quantities while keeping each source independently traceable."""
    if re.search("时间|几点|何时|什么时候|时刻", query):
        pattern = r"(?<![0-9])(?:[01]?[0-9]|2[0-3])(?:[:：][0-5][0-9]|点(?:半|[0-5]?[0-9]分)?)"
        label = "时间"
    elif re.search("多少钱|金额|预算|费用|多少元|价格|花费", query):
        pattern = r"(?:[¥￥][ ]*[0-9][\d,]*(?:\.\d+)?|[0-9][\d,]*(?:\.\d+)?[ ]*(?:万元|元))"
        label = "金额"
    elif re.search("多少|几台|几副|几个|几张|数量|几人", query):
        pattern = r"[0-9]+[ ]*(?:台|副|个|张|人|件|套|节|份|块|本|条|箱|只)"
        label = "数量"
    else:
        return []
    found = []
    for i, item in enumerate(items[:6]):
        for j, hit in enumerate(item["hits"]):
            for match in re.finditer(pattern, hit["text"]):
                found.append(dict(label=label, value=match.group(), file=i, hit=j))
                if len(found) >= 6:
                    return found
    return found


def candidates(sid, starred, since, category):
    where = "AND (:sid=0 OR f.sid=:sid) AND (:stars=0 OR starred=1) AND f.mtime>=:since"
    if category != "all":
        # Apply type before the scan limit, including case-insensitive extensions.
        extensions = {"text": TEXT, "sheet": SHEETS, "docx": {"docx"}, "other": TEXT | SHEETS | {"docx"}}
        condition = " OR ".join(f"f.name LIKE '%.{ext}'" for ext in sorted(extensions[category]))
        where += (" AND NOT (" if category == "other" else " AND (") + condition + ")"
    return visible(where+" ORDER BY f.mtime DESC, f.id DESC LIMIT :limit",
                   sid=sid, stars=starred, since=since, limit=MAX_FILES+1).fetchall()


def integer(name, default="0"):
    raw = request.form.get(name, default)
    if not re.fullmatch("[0-9]{1,18}", raw):
        abort(400)
    return int(raw)


def search(root, cancel):
    query = request.form["q"].strip()
    mode, category = request.form["mode"], request.form.get("kind", "all")
    sid, days = integer("sid"), integer("days")
    if (not 1 <= len(query) <= 120 or not query.isprintable() or mode not in ("ask", "find")
            or category not in ("all", "text", "sheet", "docx", "other") or days not in (0, 7, 30, 365)):
        abort(400, "请检查检索条件，问题最多 120 字")
    ask = mode == "ask"
    terms = terms_for(query, ask)
    start = time.monotonic()

    def check():
        if cancel.is_set():
            abort(409, "本次查询已取消")
        if time.monotonic() - start > SECONDS:
            abort(408, "已到达检索时限，请缩小范围")

    since = int(time.time()) - days*86400 if days else 0
    args = (sid, request.form.get("stars") == "1", since, category)
    rows = candidates(*args)
    counts = Counter()
    folders, results = {}, []
    budget = MAX_BYTES
    for row in rows[:MAX_FILES]:
        check()
        pool = row["pool"]
        if pool not in folders:
            try:
                folders[pool] = directory(root, row)
            except ServiceUnavailable:
                folders[pool] = None
        if folders[pool] is None:
            counts["offline"] += 1
            continue
        lines, reason = [], ""
        if kind(row["name"]) == "other" or row["size"] > MAX_FILE:
            reason = "仅文件名"
        elif row["size"] > budget:
            reason = "已达读取上限"
            counts["over"] += 1
        else:
            budget -= row["size"]
            try:
                lines = read_lines(folders[pool], row)
            except (Unreadable, OSError):
                reason = "正文无法读取"
                counts["invalid"] += 1
        counts["names" if reason else "documents"] += 1
        match = best_lines(lines, terms, ask, row["name"], check)
        if match:
            score, best = match
            results.append(dict(info(row), score=score, hits=best, note=reason))

    # No write lock during extraction. Revalidate the session, files and mounts at publication.
    g.db.execute("BEGIN IMMEDIATE")
    check()
    uid = g.user["id"]
    accounts.recheck("assistant")
    if rows != candidates(*args):
        abort(409, "检索期间文件发生变化，请重新查询")
    for pid, folder in folders.items():
        if folder:
            storage.objects(root, storage.pool(g.db, pid))
    if request.form.get("remember") == "1":
        g.db.execute("INSERT OR REPLACE INTO queries(uid,query,mode) VALUES(?,?,?)", (uid, query, mode))
        g.db.execute("""DELETE FROM queries WHERE uid=? AND id NOT IN
                     (SELECT id FROM queries WHERE uid=? ORDER BY id DESC LIMIT 12)""", (uid, uid))
    check()
    g.db.commit()
    results.sort(key=lambda item: item["score"], reverse=True)
    return jsonify(q=query, terms=list(terms), mode=mode, items=results[:30], total=len(results),
                   highlights=highlights(query, results) if ask else [],
                   limited=len(rows) > MAX_FILES, stats=counts, personal=summary(),
                   ms=round(1000 * (time.monotonic() - start)))


def compare(root):
    a, left = document(root, integer("left"), request.form["left_sha"])
    b, right = document(root, integer("right"), request.form["right_sha"])
    if a["id"] == b["id"]:
        abort(400, "请选择两份不同的文件")
    if max(len(left), len(right)) > 600:
        abort(422, "每份对比文档最多 600 行")
    changes = []
    for action, i, end, j, stop in SequenceMatcher(None, left, right, autojunk=False).get_opcodes():
        if action == "equal":
            continue
        for n in range(max(end-i, stop-j)):
            changes.append(dict(before=[i+n+1, left[i+n]] if i+n < end else None,
                                after=[j+n+1, right[j+n]] if j+n < stop else None))
    return jsonify(changes=changes, left=info(a), right=info(b))


def report(root):
    question = request.form["q"].strip()
    selected = request.form.getlist("ref")
    if not 1 <= len(selected) <= 12 or len(question) > 120 or not question.isprintable():
        abort(400, "请选择 1 至 12 条原文")
    # Rebuild quotations from authorized, current objects. Indent external text as Markdown code.
    output = ["# 屿存 · 文件摘录", "", "## 查询", "", "    " + question, ""]
    loaded = {}
    for n, ref in enumerate(selected, 1):
        if not re.fullmatch(r"\d{1,18}:[0-9a-f]{64}:\d{1,6}:\d{1,6}", ref):
            abort(400)
        fid, sha, number, start = ref.split(":")
        key = (int(fid), sha)
        if key not in loaded:
            loaded[key] = document(root, *key)
        row, lines = loaded[key]
        line, offset = int(number), int(start)
        if not 1 <= line <= len(lines) or offset > len(lines[line-1]):
            abort(400)
        unit = "段" if kind(row["name"]) == "docx" else "行"
        output.extend([f"## 来源 {n}", "", f"    {row['folder']} / {row['name']} · 第 {line} {unit}",
                       f"    SHA-256 {sha}", "", "    " + excerpt(lines[line-1], offset), ""])
    return jsonify(markdown="\n".join(output))


def space_report(root, sid):
    """Use recorded file metadata only. Never traverse a volume or count hidden copies."""
    rows = visible("AND (:sid=0 OR f.sid=:sid) ORDER BY f.size DESC,f.id DESC LIMIT 5001", sid=sid).fetchall()
    pools, groups, largest = {}, {}, []
    types = Counter()
    offline = count = 0
    for row in rows[:5000]:
        pid = row["pool"]
        if pid not in pools:
            try:
                directory(root, row)
                pools[pid] = True
            except ServiceUnavailable:
                pools[pid] = False
        if not pools[pid]:
            offline += 1
            continue
        count += 1
        size = row["size"]
        suffix = Path(row["name"]).suffix.lower()
        if suffix in (".mp4", ".mkv", ".mov", ".mp3", ".flac", ".avi", ".wav"):
            category = "影音"
        elif suffix in (".png", ".jpg", ".jpeg", ".webp", ".gif", ".heic"):
            category = "图片"
        elif suffix in (".zip", ".7z", ".gz", ".tar", ".rar"):
            category = "压缩包"
        elif kind(row["name"]) != "other" or suffix in (".pdf", ".xls", ".xlsx", ".doc", ".ppt", ".pptx"):
            category = "文档"
        else:
            category = "其他"
        types[category] += size
        if len(largest) < 10:
            largest.append(info(row))
        groups.setdefault((row["sha"], size), []).append(row)
    duplicates = []
    for (_, size), entries in groups.items():
        if len(entries) > 1:
            duplicates.append(dict(count=len(entries), redundant=(len(entries)-1)*size,
                                   files=[info(row) for row in entries[:12]]))
    duplicates.sort(key=lambda group: group["redundant"], reverse=True)
    return jsonify(total=sum(types.values()), count=count, offline=offline, limited=len(rows) > 5000,
                   categories=types.most_common(), largest=largest, group_count=len(duplicates),
                   repeated=sum(d["redundant"] for d in duplicates), duplicates=duplicates[:20])


def install(app, root, admin, audit):
    active, lock = {}, threading.Lock()

    @app.post("/api/assistant/search")
    def assistant_search():
        token = request.form["token"]
        if not re.fullmatch("[a-f0-9]{32}", token):
            abort(400)
        uid = g.user["id"]
        stop = threading.Event()
        with lock:
            if uid in active or len(active) >= 2:
                abort(429, "正在处理其他查询，请稍后重试")
            active[uid] = (token, stop)
        try:
            return search(root, stop)
        finally:
            with lock:
                del active[uid]

    @app.post("/api/assistant/cancel")
    def assistant_cancel():
        with lock:
            entry = active.get(g.user["id"])
            cancelled = bool(entry and entry[0] == request.form["token"])
            if cancelled:
                entry[1].set()
        return jsonify(cancelled=cancelled)

    @app.post("/api/assistant/history")
    def assistant_history():
        qid = integer("id")
        g.db.execute("DELETE FROM queries WHERE uid=? AND (?=0 OR id=?)", (g.user["id"], qid, qid))
        g.db.commit()
        return jsonify(summary())

    @app.post("/api/assistant/star")
    def assistant_star():
        fid = integer("id")
        row = live(fid)
        uid = g.user["id"]
        if request.form["value"] == "1":
            directory(root, row)
            g.db.execute("INSERT OR REPLACE INTO file_stars VALUES(?,?,?)", (uid, fid, time.time_ns()))
        elif request.form["value"] == "0":
            g.db.execute("DELETE FROM file_stars WHERE uid=? AND fid=?", (uid, fid))
        else:
            abort(400)
        g.db.commit()
        return jsonify(summary())

    @app.post("/api/assistant/preview")
    def assistant_preview():
        row, lines = document(root, integer("id"), request.form["sha"])
        focus = integer("line", "1")
        if not 1 <= focus <= max(1, len(lines)):
            abort(400)
        start = (focus-1) // 60 * 60
        return jsonify(file=info(row), start=start, count=len(lines), lines=lines[start:start+60])

    @app.post("/api/assistant/compare")
    def assistant_compare():
        return compare(root)

    @app.post("/api/assistant/space")
    def assistant_space():
        return space_report(root, integer("sid"))

    @app.post("/api/assistant/report")
    def assistant_report():
        return report(root)

    @app.post("/api/assistant/samples")
    def assistant_samples():
        admin()
        if not storage.demo():
            abort(403)
        pool = storage.pool(g.db, 1)
        storage.check_quota(g.db, pool, sum(len(text.encode()) for text in SAMPLES.values()))
        sid = g.db.execute("INSERT INTO shares(name,pool) VALUES(?,1)", (DEMO_SHARE,)).lastrowid
        with ExitStack() as stack:
            for title, text in SAMPLES.items():
                obj = stack.enter_context(storage.store(root, pool, io.BytesIO(text.encode())))
                g.db.execute("INSERT INTO files(sid,name,blob,size,sha,mtime) VALUES(?,?,?,?,?,?)",
                             (sid, title, *obj, int(time.time())))
            return audit("创建演示资料", DEMO_SHARE)

