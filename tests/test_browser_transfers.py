"""Exercise upload recovery and bulk downloads on loopback with synthetic data."""
import io
import os
import sys
import tempfile
import zipfile
from threading import Thread
from unittest.mock import patch

from waitress import create_server

from app import create_app


def check(page, url):
    errors = []
    page.set_default_timeout(10000)
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.on("request", lambda req: errors.append(req.url) if not req.url.startswith(url+"/") else None)
    page.goto(url)
    page.locator("[name=name]").fill("demo")
    page.locator("[name=password]").fill("test-transfer")
    page.locator(".primary").click()

    def act(key):
        page.locator(f'[data-action="tx-{key}"]').click()

    def preview(name):
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        if "--preview" in sys.argv:
            page.mouse.move(1, 1)
            page.screenshot(path=name, full_page=True)

    def synthetic(name, data):
        return dict(name=name, mimeType="application/octet-stream", buffer=data)

    count = 0

    def lose_ack(route):
        nonlocal count
        count += 1
        if count == 2:
            response = route.fetch()
            assert response.json()["offset"] == 524288
            route.abort()
        elif 3 <= count <= 4:
            route.abort()
        else:
            route.continue_()

    chunks = "**/api/transfers/*/chunk"
    page.route(chunks, lose_ack)
    nav = page.locator("nav [data-action=transfers]")
    nav.click()
    act("sample")
    assert page.locator(".txRow.ready").count() == 5
    act("start")
    page.locator(".txRow.failed", has_text="样例数据包").wait_for()
    page.locator(".txRow.done").nth(3).wait_for()
    assert count == 10, count
    page.unroute(chunks)
    page.reload()
    nav.click()
    missing = page.locator(".txRow.missing")
    missing.get_by_text("512 KiB / 4 MiB", exact=True).wait_for()
    preview("docs/screenshots/transfers-preview.png")
    page.set_viewport_size({"width": 390, "height": 844})
    preview("docs/screenshots/transfers-mobile.png")
    expected = b"A"*(4*1024*1024)

    def replace(data):
        with page.expect_file_chooser() as event:
            page.get_by_text("重选原件", exact=True).click()
        event.value.set_files(synthetic("样例数据包.bin", data))

    replace(b"B"*len(expected))
    page.get_by_text("内容不符，请重选原文件", exact=True).wait_for()
    resumed = []

    def pause_chunk(route):
        reply = route.fetch()
        resumed.append(reply.json()["offset"])
        if len(resumed) == 1:
            page.locator('[data-action=tx-stop]').click()
        route.fulfill(response=reply)

    page.route(chunks, pause_chunk)
    replace(expected)
    page.locator(".txRow.paused", has_text="1 MiB / 4 MiB").wait_for()
    act("start")
    page.locator(".txRow.done").nth(4).wait_for()
    assert resumed == [n*524288 for n in range(2, 9)], resumed
    page.unroute(chunks)
    with page.expect_download() as event:
        page.locator(".txRow.done", has_text="样例数据包").get_by_text("下载").click()
    assert event.value.path().read_bytes() == expected
    page.locator("#txRate").select_option("1")
    page.locator("#txPicker").set_input_files(synthetic("设备采样.bin", b"A"*2097152))
    act("start")
    page.locator(".txRow.sending", has_text="512 KiB / 2 MiB").wait_for()
    act("stop")
    page.locator(".txRow.paused").wait_for()
    page.reload()
    nav.click()
    page.get_by_text("重建样例", exact=True).click()
    page.locator(".txRow.done", has_text="设备采样 (2).bin").wait_for()
    page.locator("#txPolicy").select_option("skip")
    page.locator("#txPicker").set_input_files(synthetic("潮汐记录.csv", b"do not replace"))
    act("start")
    page.locator(".txRow.skipped").wait_for()
    act("filter:done")
    assert page.locator(".txRow").count() == 7
    act("clear")
    page.get_by_text("该分类下没有任务", exact=True).wait_for()
    page.locator("nav [data-action=folder]").click()
    page.locator("tbody tr").nth(4).wait_for()
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
    act("archive")
    page.locator("#txAll").check()
    page.get_by_text("已选 6 份", exact=False).wait_for()
    with page.expect_download() as event:
        act("zip")
    with zipfile.ZipFile(io.BytesIO(event.value.path().read_bytes())) as archive:
        assert len(archive.namelist()) == 6
        assert archive.read("样例数据包.bin") == expected
        assert b"do not replace" != archive.read("潮汐记录.csv")
    page.set_viewport_size({"width": 1360, "height": 890})
    page.locator('[data-action=upload]').click()
    page.locator("dialog [name=file]").set_input_files([synthetic("A.txt", b"first"), synthetic("B.txt", b"second")])
    page.locator("dialog .primary").click()
    page.locator(".txRow.done").nth(1).wait_for()
    assert page.locator(".txRow.done").count() == 2
    page.locator("[data-action=logout]").click()
    page.get_by_text("欢迎回来").wait_for()
    assert "样例数据包" not in page.locator("body").text_content()
    assert not errors, errors
    print("Transfers browser check passed, verified offsets and ZIP bytes")


if __name__ == "__main__":
    from playwright.sync_api import sync_playwright
    with patch.dict(os.environ, NAS_PROFILE="demo"), tempfile.TemporaryDirectory() as tmp, sync_playwright() as p:
        server = create_server(create_app(tmp), host="127.0.0.1", port=0)
        Thread(target=server.run, daemon=True).start()
        try:
            browser = p.chromium.launch(channel="msedge")
            try:
                check(browser.new_page(viewport={"width": 1360, "height": 890}),
                      "http://127.0.0.1:" + str(server.effective_port))
            finally:
                browser.close()
        finally:
            server.close()
