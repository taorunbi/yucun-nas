"""End-to-end file assistant with generated examples, one local server and a temporary profile."""
import io
import os
import sys
import tempfile
from threading import Thread
from unittest.mock import patch

from waitress import create_server

from app import create_app
from tests.test_app import post


def check(page, url, app):
    errors = []
    page.set_default_timeout(7000)
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("request", lambda r: errors.append(r.url) if not r.url.startswith(url + "/") else None)
    page.goto(url)
    page.locator("[name=name]").fill("demo")
    page.locator("[name=password]").fill("example-admin")
    page.locator(".primary").click()

    def act(key):
        page.locator(f'[data-action="ai-{key}"]').first.click()

    def preview(name):
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        if "--preview" in sys.argv:
            page.mouse.move(1, 1)
            page.screenshot(path=name, full_page=True)

    nav = page.locator("nav [data-action=assistant]")
    dialog = page.locator("dialog")
    close = dialog.locator("[data-action=close]")
    nav.click()
    act("samples")
    page.locator(".aiRecent .aiDoc").nth(5).wait_for()
    page.locator("#aiForm [name=remember]").check()
    act("example:1")
    page.locator(".aiQuote", has_text="1680").wait_for()
    page.locator("#aiOutput .aiStar").first.click()
    page.locator("#aiPersonal .saved").wait_for()
    act("example:0")
    page.locator(".aiQuote", has_text="07:30").nth(1).wait_for()
    page.locator(".aiFacts b", has_text="07:30").wait_for()
    page.locator("#aiAll").check()
    assert page.locator("article").count() == 2
    page.locator("#toast").wait_for(state="hidden")
    preview("docs/screenshots/assistant-preview.png")
    act("review")
    dialog.locator(".opReview",has_text="07:30").wait_for()
    close.click()
    with page.expect_download() as event:
        act("export")
    text = event.value.path().read_text(encoding="utf-8")
    assert "07:30" in text and text.count("SHA-256") == 2 and "1680" not in text
    act("cite:0-0")
    dialog.locator(".aiFocus", has_text="07:30").wait_for()
    dialog.locator("#aiLine").fill("3")
    act("jump")
    dialog.locator(".aiFocus", has_text="望远镜").wait_for()
    close.click()
    act("compare")
    act("diff")
    dialog.locator(".aiPatch", has_text="电池").wait_for()
    assert "6 副" in dialog.locator(".aiPatch").inner_text()
    preview("docs/screenshots/assistant-compare.png")
    close.click()
    page.set_viewport_size({"width": 390, "height": 844})
    page.evaluate("window.scrollTo(0,0)")
    preview("docs/screenshots/assistant-mobile.png")
    act("cite:1-0")
    dialog.locator(".aiFocus", has_text="07:30").wait_for()
    assert dialog.evaluate("(el)=>el.scrollWidth<=el.clientWidth")
    close.click()
    act("mode:find")
    field = page.locator("#aiForm [name=q]")
    field.fill("清单")
    field.press("Enter")
    page.locator("article", has_text="v2").wait_for()
    assert page.locator("article").count() == 2
    page.locator("#aiForm [name=kind]").select_option("sheet")
    field.press("Enter")
    page.get_by_text("没有匹配的文件", exact=True).wait_for()
    act("reset")
    page.locator("#aiForm [name=stars]").check()
    act("example:1")
    page.locator(".aiQuote", has_text="1680").wait_for()
    assert page.locator("article").count() == 1
    act("clear")
    page.locator("#aiPersonal [data-action=ai-clear]").wait_for(state="detached")
    page.set_viewport_size({"width": 1360, "height": 880})
    admin = app.test_client()
    post(admin, "login", name="demo", password="example-admin")
    content = b"<img src=invalid onerror=alert(1)> local-only\n" + b"safe\n"*62
    post(admin, "upload", sid=1, file=(io.BytesIO(content), "note.txt"))
    post(admin, "upload", sid=2, file=(io.BytesIO(content), "副本.md"))
    act("space")
    dialog.locator(".aiGroup", has_text="副本.md").wait_for()
    dialog.locator("#aiScope").select_option("1")
    dialog.get_by_text("当前范围内没有发现相同内容。").wait_for()
    close.click()
    page.locator("nav [data-action=folder]").click()
    page.locator("#share").select_option("1")
    page.locator("#list").get_by_text("预览", exact=True).first.click()
    dialog.get_by_text("<img src=invalid", exact=False).wait_for()
    assert dialog.locator("img").count() == 0
    act("turn:61")
    dialog.locator(".aiFocus span", has_text="61").wait_for()
    close.click()
    nav.click()
    field.fill("local-only")
    field.press("Enter")
    page.locator(".aiQuote", has_text="local-only").nth(1).wait_for()
    assert page.locator(".aiQuote", has_text="local-only").count() == 2
    assert not page.locator("article img").count()
    page.locator("[data-action=logout]").click()
    page.get_by_text("欢迎回来").wait_for()
    assert "local-only" not in page.locator("body").text_content()
    assert not errors, errors
    print("Assistant browser check passed")


if __name__ == "__main__":
    from playwright.sync_api import sync_playwright
    with patch.dict(os.environ, NAS_PROFILE="demo"), tempfile.TemporaryDirectory() as tmp, sync_playwright() as p:
        app = create_app(tmp)
        server = create_server(app, host="127.0.0.1", port=0)
        Thread(target=server.run, daemon=True).start()
        try:
            browser = p.chromium.launch(channel="msedge")
            try:
                check(browser.new_page(viewport={"width": 1360, "height": 880}),
                      "http://127.0.0.1:" + str(server.effective_port), app)
            finally:
                browser.close()
        finally:
            server.close()
