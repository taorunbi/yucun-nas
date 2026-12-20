"""Exercise the version manager using temporary sample data."""
import os
import sys
import tempfile
from threading import Thread
from unittest.mock import patch

from waitress import create_server
from app import create_app


def check(page,url):
    errors=[]
    page.set_default_timeout(7000)
    page.on("pageerror",lambda error: errors.append(str(error)))
    page.on("request",lambda r: errors.append(r.url) if not r.url.startswith(url+"/") else None)
    page.goto(url)
    page.locator("[name=name]").fill("demo")
    page.locator("[name=password]").fill("test-library")
    page.locator(".primary").click()
    page.locator("nav [data-action=organize]").click()
    dialog=page.locator("dialog")
    close=dialog.locator("[data-action=close]")

    def act(key):
        page.locator(f'[data-action="lib-{key}"]').click()

    def preview(name):
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        if "--preview" in sys.argv:
            page.locator("#toast").wait_for(state="hidden")
            page.mouse.move(1,1)
            page.screenshot(path=name,full_page=True)

    act("demo")
    page.locator(".libRow").nth(3).wait_for()
    page.locator("[name=libPick]").first.check()
    preview("docs/screenshots/organize-preview.png")
    act("open:1")
    dialog.get_by_text("历史版本 · 2",exact=True).wait_for()
    preview("docs/screenshots/versions-preview.png")
    act("diff:1")
    dialog.locator(".del",has_text="08:00").wait_for()
    act("back")
    act("pin:1")
    dialog.get_by_text("解除保护",exact=True).wait_for()
    act("edit")
    dialog.locator("textarea").fill("新版 <img src=bad> 文本")
    dialog.locator("[name=note]").fill("初次确认")
    act("save:edit-0")
    dialog.get_by_text("历史版本 · 3").wait_for()
    act("diff:4")
    dialog.locator(".add",has_text="新版").wait_for()
    assert dialog.locator("img").count()==0
    act("back")
    act("recover:1")
    act("save:recover-1")
    dialog.get_by_text("历史版本 · 4").wait_for()
    act("edit")
    assert "08:00" in dialog.locator("textarea").input_value()
    close.click()
    act("tab:history")
    page.locator("#libAll").check()
    act("plan:prune")
    dialog.locator("select").select_option("0")
    act("preview:prune")
    dialog.locator("#libAck").fill("确认清理")
    act("commit")
    dialog.wait_for(state="hidden")
    page.locator(".libCount",has_text="已保护 1").wait_for()
    act("tab:live")
    page.set_viewport_size({"width":390,"height":844})
    preview("docs/screenshots/organize-mobile.png")
    page.locator("#libQ").fill("检查")
    page.locator("#libAll").check()
    act("plan:rename")
    dialog.locator("[name=prefix]").fill("已核对-")
    act("preview:rename")
    act("commit")
    page.locator(".libMain",has_text="已核对-").wait_for()
    act("tab:bin")
    page.locator("#libAll").check()
    act("plan:restore")
    act("preview:restore")
    act("commit")
    page.get_by_text("没有符合条件的文件").wait_for()
    assert not errors,errors
    print("Version and batch browser check passed")


if __name__=="__main__":
    from playwright.sync_api import sync_playwright
    with patch.dict(os.environ,NAS_PROFILE="demo"), tempfile.TemporaryDirectory() as tmp, sync_playwright() as p:
        server=create_server(create_app(tmp),host="127.0.0.1",port=0)
        Thread(target=server.run,daemon=True).start()
        try:
            browser=p.chromium.launch(channel="msedge")
            try:
                check(browser.new_page(viewport={"width":1360,"height":890}),
                      "http://127.0.0.1:"+str(server.effective_port))
            finally:
                browser.close()
        finally:
            server.close()
