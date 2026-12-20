"""Synthetic documents and test accounts only."""
import io
import os
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import tempfile
import threading
import unittest
from unittest.mock import patch
import zipfile

from src import assistant
from app import create_app
from src.backup import snapshot
from tests.test_app import post


def docx(xml):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", xml)
        archive.writestr("word/comments.xml", "comment-not-visible")
    return data.getvalue()


class AssistantTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, NAS_PROFILE="demo", NAS_VOLUMES="invalid")
        env.start()
        self.addCleanup(env.stop)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "demo"
        self.app = create_app(self.root)
        self.app.testing = True
        self.admin = self.app.test_client()
        self.guest = self.app.test_client()
        self.password = "example-only-123"
        self.ok("setup", name="demo", password=self.password)
        self.ok("users", name="reader", password=self.password, role="guest")

    def ok(self, path, **data):
        r = post(self.admin, path, **data)
        self.assertEqual(r.status_code, 200, r.json)
        return r.json

    def login(self):
        self.assertEqual(post(self.guest, "login", name="reader", password=self.password).status_code, 200)

    def grant(self):
        self.ok("access", uid=2, sid=1, mode="read")
        self.login()

    def state(self, client=None):
        return (client or self.admin).get("/api/state?assistant=1").json

    def upload(self, title, content, sid=1):
        if isinstance(content, str):
            content = content.encode()
        self.ok("upload", sid=sid, file=(io.BytesIO(content), title))
        return next(f for f in self.state()["files"] if f["name"] == title and f["sid"] == sid)

    def search(self, q, client=None, mode="ask", **filters):
        return post(client or self.admin, "assistant/search", q=q, token="c"*32, mode=mode, **filters)

    def test_sample_citations_and_limits(self):
        self.ok("assistant/samples")
        self.assertEqual(post(self.admin, "assistant/samples").status_code, 409)
        self.assertEqual(len(self.state()["files"]), 6)
        self.login()
        self.assertEqual(post(self.guest, "assistant/samples").status_code, 403)
        self.assertFalse(self.search("集合时间", self.guest).json["items"])
        items = self.search("集合时间是什么时候？").json["items"]
        self.assertEqual(len(items), 2)
        for item in items:
            hit = item["hits"][0]
            self.assertEqual(hit["line"], 2)
            self.assertIn("07:30", hit["text"])
            doc = self.ok("assistant/preview", id=item["id"], sha=item["sha"])
            self.assertEqual(doc["lines"][1], hit["text"])
        self.assertIn("1680", self.search("活动预算合计多少元", kind="sheet").json["items"][0]["hits"][0]["text"])
        self.assertFalse(self.search("火星公转周期").json["items"])
        self.assertFalse(self.search("物资清单").json["items"])
        self.assertEqual(len(self.search("物资清单", mode="find", days=7).json["items"]), 2)
        with patch("src.assistant.MAX_FILES", 2):
            self.assertTrue(self.search("物资清单", mode="find").json["limited"])
        with patch("src.assistant.MAX_BYTES", 20):
            self.assertEqual(self.search("集合时间").json["stats"]["over"], 6)

    def test_permissions_for_every_route(self):
        self.grant()
        self.ok("shares", name="不公开")
        private = self.upload("受限.md", "隔离词", 2)
        public = self.upload("公开.md", "公用词")
        self.assertNotIn("受限", self.search("受限", self.guest, "find").get_data(as_text=True))
        self.assertFalse(self.search("隔离词", self.guest, sid=2).json["items"])
        self.assertEqual(self.search("公用词", self.guest).json["stats"]["documents"], 1)
        self.assertEqual(self.search("受限", self.guest, "find").json["total"], 0)
        actions = [
            ("preview", dict(id=private["id"], sha=private["sha"])),
            ("star", dict(id=private["id"], value=1)),
            ("compare", dict(left=public["id"], left_sha=public["sha"], right=private["id"], right_sha=private["sha"])),
            ("report", dict(q="x", ref=f"{private['id']}:{private['sha']}:1:0")),
        ]
        for action, args in actions:
            r = post(self.guest, "assistant/"+action, **args)
            self.assertEqual(r.status_code, 404)

    def test_facts_map_back_to_literal_citations(self):
        self.ok("assistant/samples")
        for query, target in [("集合时间是什么时候", "07:30"), ("活动预算合计多少元", "1680 元"),
                              ("有几副望远镜", "6 副")]:
            data = self.search(query).json
            self.assertIn(target, [h["value"] for h in data["highlights"]])
            for hit in data["highlights"]:
                text = data["items"][hit["file"]]["hits"][hit["hit"]]["text"]
                self.assertIn(hit["value"], text)
        self.assertFalse(self.search("活动预算", mode="find").json["highlights"])

    def test_space_analysis_is_scoped_read_only(self):
        self.grant()
        self.upload("原件.txt", b"same")
        self.upload("不同文件.txt", b"other")
        self.ok("shares", name="受限")
        self.upload("私有副本.md", b"same", sid=2)
        self.upload("大文件.zip", b"large sample", sid=2)
        with patch("src.assistant.read_lines", side_effect=AssertionError):
            result = self.ok("assistant/space")
            self.assertEqual(result["repeated"], 4)
            self.assertEqual(result["duplicates"][0]["count"], 2)
            self.assertEqual(result["largest"][0]["name"], "大文件.zip")
            self.assertEqual(result["categories"], [["文档", 13], ["压缩包", 12]])
            self.assertEqual(self.ok("assistant/space", sid=1)["total"], 9)
            view = post(self.guest, "assistant/space").json
            self.assertEqual(view["total"], 9)
            self.assertEqual(view["group_count"], 0)
            self.assertNotIn("私有副本", str(view))
            self.assertEqual(post(self.guest, "assistant/space", sid=2).json["count"], 0)
        self.assertEqual(len(self.state()["files"]), 4)
        self.ok("files/1/trash")
        self.assertEqual(self.ok("assistant/space")["group_count"], 0)

    def test_revocation_move_trash_and_restore(self):
        self.grant()
        f = self.upload("计划.txt", "日落")
        args = dict(id=f["id"], sha=f["sha"])
        post(self.guest, "assistant/star", id=f["id"], value="1")
        self.assertEqual(self.search("日落", self.guest, stars=1).json["total"], 1)
        self.ok("files/1/trash")
        self.assertEqual(self.state(self.guest)["assistant"]["stars"], [])
        self.assertEqual(post(self.guest, "assistant/preview", **args).status_code, 404)
        self.ok("files/1/restore")
        self.assertEqual(self.state(self.guest)["assistant"]["stars"], [1])
        self.ok("shares", name="资料")
        self.ok("files/1/move", sid=2)
        self.assertEqual(post(self.guest, "assistant/preview", **args).status_code, 404)
        self.ok("files/1/move", sid=1)
        self.ok("access", uid=2, sid=1, mode="none")
        self.assertEqual(self.search("日落", self.guest).status_code, 401)
        self.login()
        self.assertEqual(self.state(self.guest)["assistant"]["stars"], [])
        self.assertEqual(post(self.guest, "assistant/report", q="日落", ref=f"1:{f['sha']}:1:0").status_code, 404)

    def test_permission_change_during_search(self):
        self.grant()
        self.upload("资料.txt", "行程")
        original = assistant.read_lines

        def revoke(*args):
            lines = original(*args)
            with ThreadPoolExecutor(max_workers=1) as executor:
                executor.submit(self.ok, "access", uid=2, sid=1, mode="none").result()
            return lines

        with patch.object(assistant, "read_lines", side_effect=revoke):
            r = self.search("行程", self.guest, remember=1)
        self.assertEqual(r.status_code, 401)
        self.login()
        self.assertFalse(self.state(self.guest)["assistant"]["history"])

    def test_star_and_history_privacy_and_backup(self):
        self.grant()
        self.upload("共享.txt", "文字")
        post(self.guest, "assistant/star", id=1, value="1")
        self.assertEqual(self.state()["assistant"]["stars"], [])
        for i in range(15):
            self.search("个人记录"+str(i), self.guest, remember="1")
        self.search("个人记录13", self.guest, remember="1")
        self.search("别保存", self.guest)
        data = self.state(self.guest)["assistant"]
        self.assertEqual(len(data["history"]), 12)
        self.assertEqual(data["history"][0]["query"], "个人记录13")
        self.assertNotIn("个人记录", str(self.state()))
        self.ok("assistant/history")
        self.assertEqual(len(self.state(self.guest)["assistant"]["history"]), 12)
        self.assertEqual(len(post(self.guest, "assistant/history", id=data["history"][0]["id"]).json["history"]), 11)
        dest = self.root.parent / "copy"
        snapshot(self.root, dest)
        copy = create_app(dest).test_client()
        post(copy, "login", name="reader", password=self.password)
        self.assertFalse(self.state(copy)["assistant"]["history"])
        self.assertEqual(self.state(copy)["assistant"]["stars"], [1])
        self.assertEqual(post(self.guest, "assistant/history").json["history"], [])

    def test_docx_paragraph_and_untrusted_input(self):
        xml = '<w:document xmlns:w="urn:word"><w:p><w:t>日程</w:t></w:p><w:p><w:t>观测</w:t><w:t>计划</w:t></w:p></w:document>'
        self.upload("报告.DOCX", docx(xml))
        self.upload("坏文档.docx", b"fake")
        self.upload("禁止.docx", docx('<!DOCTYPE p [<!ENTITY t "bad">]><p><t>&t;</t></p>'))
        self.upload("超大.docx", docx("<t>" + "x"*1100000 + "</t>"))
        found = self.search("观测计划", kind="docx").json
        self.assertEqual(found["items"][0]["hits"][0]["line"], 2)
        self.assertEqual(found["stats"]["invalid"], 3)
        self.assertFalse(self.search("comment").json["items"])
        self.assertEqual(len(self.search("docx", mode="find").json["items"]), 4)

    def test_encoding_long_lines_and_name_only(self):
        self.upload("旧文本.TXT", ("起始\n"*61 + "文"*300 + "风速记录").encode("gb18030"))
        self.upload("风速记录.pdf", "隐藏内容")
        self.upload("风速记录.tsv", b"invalid\0")
        self.upload("风速记录.md", b"x"*(assistant.MAX_FILE+1))
        data = self.search("风速记录").json
        self.assertEqual(data["stats"]["names"], 3)
        item = data["items"][0]
        hit = item["hits"][0]
        self.assertEqual(hit["line"], 62)
        self.assertTrue(hit["text"].startswith("…"))
        self.assertIn("风速记录", hit["text"])
        preview = self.ok("assistant/preview", id=1, sha=item["sha"], line=62)
        self.assertEqual(preview["start"], 60)
        self.assertEqual(self.search("风速记录", mode="find").json["total"], 4)
        self.assertEqual(self.search("风速记录", mode="find", kind="other").json["total"], 1)
        self.assertFalse(self.search("隐藏内容").json["items"])

    def test_compare_and_report_verify_current_version(self):
        a = self.upload("初版.md", "标题\n原始内容\n未选择")
        b = self.upload("修订.txt", "标题\n<script>run()</script>\n未选择\n附录")
        result = self.ok("assistant/compare", left=1, right=2, left_sha=a["sha"], right_sha=b["sha"])
        self.assertEqual(len(result["changes"]), 2)
        self.assertEqual(result["changes"][0]["before"], [2, "原始内容"])
        ref = f"2:{b['sha']}:2:0"
        report = self.ok("assistant/report", q="内容", ref=ref)["markdown"]
        self.assertIn("    <script>", report)
        self.assertNotIn("未选择", report)
        self.assertIn("第 2 行", report)
        self.assertEqual(post(self.admin, "assistant/preview", id=2, sha=a["sha"]).status_code, 409)
        self.assertEqual(post(self.admin, "assistant/report", q="x", ref=ref+"123456789").status_code, 400)
        self.ok("files/2/trash")
        self.assertEqual(post(self.admin, "assistant/report", q="x", ref=ref).status_code, 404)

    def test_object_integrity_and_offline_pool(self):
        self.ok("pools", volume="simulation", name="样例", quota=1, disk=["SIM-A"])
        self.ok("shares", name="离线测试", pool=2)
        f = self.upload("位置.txt", "集合地点", 2)
        self.ok("simulation/SIM-A", online=0)
        self.assertEqual(self.search("集合地点").json["stats"]["offline"], 1)
        self.assertEqual(self.search("位置", mode="find").json["total"], 0)
        self.assertEqual(post(self.admin, "assistant/preview", id=1, sha=f["sha"]).status_code, 503)
        self.ok("simulation/SIM-A", online=1)
        self.assertEqual(self.search("集合地点").json["total"], 1)
        next(self.root.glob("pools/*/objects/*")).write_bytes(b"changed")
        self.assertEqual(self.search("集合地点").json["stats"]["invalid"], 1)

    def test_cancel_and_rate_limit(self):
        self.grant()
        self.upload("临时.txt", "记录")
        started, finish = threading.Event(), threading.Event()
        responses = []

        def pause(*args):
            started.set()
            finish.wait(5)
            return ["记录"]

        second = self.app.test_client()
        post(second, "login", name="demo", password=self.password)
        with patch.object(assistant, "read_lines", side_effect=pause):
            thread = threading.Thread(target=lambda: responses.append(self.search("记录", remember=1)))
            thread.start()
            try:
                self.assertTrue(started.wait(3))
                self.assertEqual(self.search("记录", second).status_code, 429)
                self.assertFalse(post(self.guest, "assistant/cancel", token="c"*32).json["cancelled"])
                self.assertFalse(post(second, "assistant/cancel", token="b"*32).json["cancelled"])
                self.assertTrue(post(second, "assistant/cancel", token="c"*32).json["cancelled"])
            finally:
                finish.set()
                thread.join(6)
        self.assertEqual(responses[0].status_code, 409)
        self.assertFalse(self.state()["assistant"]["history"])
        self.assertEqual(self.search("记录").status_code, 200)

    def test_invalid_queries_and_timeout(self):
        for q in ("", "   ", "？？", "a"*121, "aa\nbb"):
            self.assertEqual(self.search(q).status_code, 400)
        self.assertEqual(self.search("测试", sid="-1").status_code, 400)
        self.assertEqual(self.search("测试", days=8).status_code, 400)
        self.assertEqual(self.search("测试", kind="unknown").status_code, 400)
        with patch.object(assistant, "SECONDS", -1):
            self.assertEqual(self.search("测试", remember="1").status_code, 408)
        self.assertFalse(self.state()["assistant"]["history"])


if __name__ == "__main__":
    unittest.main()
