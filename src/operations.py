"""Portable integrity checks and isolated optional features. No host discovery."""
import hashlib
import io
import json
import re
import sqlite3
import time
from collections import Counter
from contextlib import closing
from pathlib import Path

from flask import abort, g, jsonify, request, send_file
from werkzeug.exceptions import ServiceUnavailable
from src import storage

SERVICES = {"apps": "应用中心", "gallery": "照片图库", "assistant": "文件助手"}
SCHEMA = """
CREATE TABLE IF NOT EXISTS options(key TEXT PRIMARY KEY,value INTEGER);
CREATE TABLE IF NOT EXISTS inspections(id INTEGER PRIMARY KEY,ts INTEGER,report TEXT);
CREATE TABLE IF NOT EXISTS acknowledged(code TEXT PRIMARY KEY,ts INTEGER);
CREATE TABLE IF NOT EXISTS web_sessions(id INTEGER PRIMARY KEY AUTOINCREMENT,uid INTEGER,
 revision INTEGER,nonce TEXT UNIQUE,started INTEGER,expires INTEGER,device TEXT);
CREATE TABLE IF NOT EXISTS login_errors(bucket TEXT,ts INTEGER);
CREATE INDEX IF NOT EXISTS failures ON login_errors(bucket,ts);
"""


def settings(db):
    values = dict(db.execute("SELECT key,value FROM options"))
    return dict(services={k: bool(values.get(k,1)) for k in SERVICES},
                threshold=values.get("threshold",85), ups=values.get("ups",100))


def inspect_store(root, db, progress=lambda *_: None):
    """Verify a snapshot of known references. Only inspect server-generated object paths."""
    objects, counts = {}, Counter()
    errors = Counter()
    sample = []
    def issue(kind,pid,category,ref):
        errors[kind] += 1
        if len(sample) < 25:
            sample.append(dict(reason=kind,pool=pid,category=category,ref=ref))

    def include(pid, item, category, ref):
        counts[category] += 1
        key = (pid,item["blob"])
        meta = (item["size"], item["sha"])
        if key in objects and objects[key][:2] != meta:
            issue("元数据冲突",pid,category,ref)
        else:
            objects.setdefault(key,(*meta,category,ref))

    db.execute("BEGIN")
    try:
        for row in db.execute("""SELECT f.*,s.pool FROM files f JOIN shares s ON f.sid=s.id"""):
            include(row["pool"],row,"回收站" if row["deleted"] else "文件",row["id"])
        for row in db.execute("""SELECT v.*,s.pool FROM versions v JOIN files f ON v.fid=f.id
                                JOIN shares s ON f.sid=s.id"""):
            include(row["pool"],row,"历史",row["id"])
        for row in db.execute("SELECT id,blob,size,sha FROM photos"):
            include(1,row,"图库",None)
        for row in db.execute("""SELECT p.id,p.manifest,s.pool FROM points p JOIN shares s ON p.sid=s.id
                                WHERE p.kind='snapshot'"""):
            try:
                for item in json.loads(row["manifest"]):
                    include(row["pool"],item,"快照",row["id"])
            except (ValueError,TypeError,KeyError):
                issue("清单损坏",row["pool"],"快照",row["id"])
    finally:
        db.rollback()
    checked = verified = 0
    folders = {}
    for n,((pid,blob),(length,sha,category,ref)) in enumerate(objects.items(),1):
        try:
            if pid not in folders:
                folders[pid]=storage.objects(root,storage.pool(db,pid))
            if not re.fullmatch("[0-9a-f]{40}",blob or ""):
                issue("无效标识",pid,category,ref)
            else:
                path=folders[pid]/blob
                if path.is_symlink() or not path.is_file():
                    issue("缺失或链接",pid,category,ref)
                elif path.stat().st_size != length:
                    issue("长度异常",pid,category,ref)
                else:
                    with path.open("rb") as stream:
                        actual=hashlib.file_digest(stream,"sha256").hexdigest()
                    checked += length
                    if actual != sha:
                        issue("摘要不符",pid,category,ref)
                    else:
                        verified += 1
        except ServiceUnavailable:
            issue("存储池离线",pid,category,ref)
        except OSError:
            issue("读取失败",pid,category,ref)
        progress(n,len(objects))
    estimates = []
    for pid, in db.execute("SELECT id FROM pools"):
        count = amount = 0
        try:
            folder = storage.objects(root,storage.pool(db,pid))
            for entry in folder.iterdir():
                if (re.fullmatch("[0-9a-f]{40}",entry.name) and (pid,entry.name) not in objects
                        and not entry.is_symlink() and entry.is_file()):
                    amount += entry.stat().st_size
                    count += 1
            estimates.append(dict(pool=pid,count=count,bytes=amount))
        except (OSError,ServiceUnavailable):
            estimates.append(dict(pool=pid,count=None,bytes=None))
    return dict(unreferenced=estimates,ts=int(time.time()),objects=len(objects),verified=verified,bytes=checked,
                references=dict(counts),errors=dict(errors),issues=sum(errors.values()),examples=sample)


def scrub(root,db,job,stack,progress):
    report=inspect_store(root,db,progress)
    db.execute("INSERT INTO inspections(ts,report) VALUES(?,?)",
               (report["ts"],json.dumps(report,ensure_ascii=False)))
    db.execute("DELETE FROM inspections WHERE id NOT IN (SELECT id FROM inspections ORDER BY id DESC LIMIT 10)")
    return f"已验证 {report['verified']} / {report['objects']} 个对象，发现 {report['issues']} 项异常"


def overview(db,pools):
    conf=settings(db)
    checks=[dict(id=r["id"],**json.loads(r["report"])) for r in
            db.execute("SELECT * FROM inspections ORDER BY id DESC LIMIT 10")]
    ack=dict(db.execute("SELECT code,ts FROM acknowledged"))
    alarms=[]
    def add(code,level,title,action):
        alarms.append(dict(code=code,level=level,title=title,action=action,ack=ack.get(code)))
    if checks and checks[0]["issues"]:
        add("scan-"+str(checks[0]["id"]),"严重",f"巡检发现 {checks[0]['issues']} 项异常","核对受影响对象和备份，避免继续写入")
    for p in pools:
        key=str(p["id"])
        if not p["online"]:
            add("offline-"+key,"严重",p["name"]+" 离线","检查模拟盘接入状态")
        elif p.get("degraded"):
            add("degraded-"+key,"警告",p["name"]+" 镜像降级","检查模拟盘成员")
        if p["online"] and ((p["quota"] and p["used"]*100>=conf["threshold"]*p["quota"])
                or (p["total"] and p["free"]*100<=(100-conf["threshold"])*p["total"])):
            add("space-"+key,"警告",p["name"]+" 容量或配额预警","检查历史版本及回收站占用")
    if storage.demo() and conf["ups"] < 100:
        low=conf["ups"]<=20
        add("ups-low" if low else "ups","严重" if low else "警告",
            f"模拟 UPS 剩余 {conf['ups']}%","建议停止写入并检查备份，不会操作主机电源" if low else "模拟市电中断")
    for k,enabled in conf["services"].items():
        if not enabled:
            add("service-"+k,"提示",SERVICES[k]+" 已暂停","按需恢复，普通共享仍可使用")
    for r in db.execute("SELECT id FROM jobs WHERE status='failed' ORDER BY id DESC LIMIT 3"):
        add("job-"+str(r[0]),"警告",f"任务 #{r[0]} 失败","请到任务中心查看原因")
    return dict(**conf,alerts=alarms,checks=checks)


def install(app,root,admin,audit):
    def status():
        return overview(g.db,storage.report(root,g.db))

    @app.post("/api/ops/config")
    def ops_config():
        admin()
        key=request.form["key"]
        value=request.form.get("value",type=int)
        if key in SERVICES:
            if value not in (0,1):
                abort(400)
            title=SERVICES[key]+(" 恢复" if value else " 暂停")
        elif key=="threshold" and value in (70,80,85,90,95):
            title=f"容量预警阈值 {value}%"
        elif key=="ups" and storage.demo() and value in (100,60,15):
            title=f"模拟 UPS {value}%"
        else:
            abort(400)
        g.db.execute("INSERT OR REPLACE INTO options VALUES(?,?)",(key,value))
        codes={a["code"] for a in status()["alerts"]}
        for row in g.db.execute("SELECT code FROM acknowledged").fetchall():
            if row[0] not in codes:
                g.db.execute("DELETE FROM acknowledged WHERE code=?",(row[0],))
        return audit("运维设置",title)

    @app.post("/api/ops/ack")
    def ops_ack():
        admin()
        active={x["code"] for x in status()["alerts"]}
        code=request.form["code"]
        if code!="all" and code not in active:
            abort(409,"告警状态已变化")
        g.db.executemany("INSERT OR REPLACE INTO acknowledged VALUES(?,?)",
                         [(k,int(time.time())) for k in active if code in ("all",k)])
        return audit("确认告警",code)

    @app.get("/api/ops/diagnostics")
    def diagnostics():
        admin()
        pools=storage.report(root,g.db)
        info=overview(g.db,pools)
        report=dict(version="1.0.1",time=int(time.time()),demo=storage.demo(),
                    services=info["services"],threshold=info["threshold"],
                    alerts=[{k:item[k] for k in ("code","level","ack")} for item in info["alerts"]],
                    pools=[{k:p.get(k) for k in ("id","online","degraded","used","quota","total","free")} for p in pools],
                    checks=[{k:v for k,v in check.items() if k!="examples"} for check in info["checks"]],
                    tasks=dict(g.db.execute("SELECT status,count(*) FROM jobs GROUP BY status")))
        audit("导出诊断","脱敏摘要")
        return send_file(io.BytesIO(json.dumps(report,indent=2,ensure_ascii=False).encode()),
                         mimetype="application/json",as_attachment=True,download_name="yucun-health.json")

    @app.get("/api/ops/routes")
    def routes():
        admin()
        return jsonify(routes=sorted([method,rule.rule] for rule in app.url_map.iter_rules()
                       for method in rule.methods & {"GET","POST"} if rule.rule.startswith("/api/")))

    @app.get("/api/openapi.json")
    def api_map():
        admin()
        paths = {}
        for rule in app.url_map.iter_rules():
            if not rule.rule.startswith("/api/"):
                continue
            path = re.sub(r"<(?:\w+:)?(\w+)>",r"{\1}",rule.rule)
            for method in rule.methods & {"GET","POST"}:
                parameters = [dict(name=k, **{"in":"path"},required=True,
                              schema=dict(type="integer" if f"<int:{k}>" in rule.rule else "string"))
                              for k in sorted(rule.arguments)]
                if method=="POST":
                    parameters.append(dict(name="X-NAS",**{"in":"header"},required=True,
                                           schema=dict(type="string",enum=["1"])))
                paths.setdefault(path,{})[method.lower()]=dict(tags=[path.split("/")[2]],
                    summary=rule.endpoint, parameters=parameters,
                    responses={"default":{"description":"请参阅控制台和接口实现"}})
        return jsonify(openapi="3.0.3",info=dict(title="屿存 NAS 接口索引",version="1.0.1"),paths=paths)


if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser(description="只读核验已有屿存数据副本，不扫描主机磁盘")
    parser.add_argument("directory",type=Path)
    root=parser.parse_args().directory.resolve()
    with closing(sqlite3.connect((root/"nas.db").as_uri()+"?mode=ro",uri=True)) as db:
        db.row_factory=sqlite3.Row
        result=inspect_store(root,db)
        result["database_ok"]=db.execute("PRAGMA integrity_check").fetchone()[0]=="ok"
        from src import protection
        import zipfile
        result["archives"]=0
        result["invalid_archives"]=0
        for archive,manifest in db.execute("SELECT archive,manifest FROM points WHERE kind='backup'"):
            result["archives"]+=1
            try:
                with zipfile.ZipFile(protection.archive_path(root,archive)) as bundle:
                    protection.verify(bundle,lambda *_:None,json.loads(manifest))
            except Exception:
                result["invalid_archives"]+=1
        print(json.dumps(result,ensure_ascii=False,indent=2))
        raise SystemExit(int(bool(result["issues"] or result["invalid_archives"] or not result["database_ok"])))

