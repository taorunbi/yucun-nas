"""Backup and selective restore workflow on loopback."""
from threading import Thread
import os
import sys
import tempfile
from unittest.mock import patch

from waitress import create_server

from app import create_app
from src.protection import worker
from tests.test_app import post


def check(page,url,app):
    errors=[]
    page.set_default_timeout(8500)
    page.on("pageerror",lambda e:errors.append(str(e)))
    page.on("request",lambda r:errors.append(r.url) if not r.url.startswith(url+"/") else None)
    page.goto(url)
    page.locator("[name=name]").fill("demo")
    page.locator("[name=password]").fill("sample-password")
    page.locator(".primary").click()
    page.locator(".summary").wait_for()
    client=app.test_client()
    post(client,"login",name="demo",password="sample-password")
    post(client,"library/samples")
    def nav(name):
        page.locator(f'nav [data-action="{name}"]').click()

    def act(name):
        page.locator(f'[data-action="rc-{name}"]').first.click()

    dialog=page.locator("dialog")
    submit=dialog.locator(".primary")
    nav("protect")
    act("backup:2")
    submit.click()
    page.get_by_text("已保存 4 个文件").wait_for()
    nav("protect")
    act("lock:1")
    dialog.locator("[name=note]").fill("发布基线")
    submit.click()
    page.get_by_text("已锁定",exact=True).wait_for()
    act("drill:1")
    submit.click()
    page.get_by_text("份临时副本回读通过",exact=False).wait_for()
    post(client,"files/1/trash")
    nav("protect")
    act("compare:1")
    dialog.get_by_text("仅此处",exact=True).wait_for()
    dialog.locator("#rcDiff").check()
    dialog.locator("#rcAll").click()
    assert dialog.locator("[name=items]:checked").count()==1
    dialog.locator("#rcDiff").uncheck()
    dialog.locator("[name=items]").nth(1).check()
    dialog.locator("[name=name]").fill("演练回读")
    if "--preview" in sys.argv:
        page.locator("#toast").wait_for(state="hidden")
        page.mouse.move(1,1)
        page.screenshot(path="docs/screenshots/recovery-preview.png")
    page.set_viewport_size({"width":390,"height":844})
    assert dialog.evaluate("d=>d.scrollWidth<=d.clientWidth")
    submit.click()
    page.get_by_text("已恢复 2 个文件到 演练回读").wait_for()
    nav("protect")
    page.get_by_text("演练回读",exact=True).first.wait_for()
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
    assert not errors,errors
    print("Recovery browser check passed")


if __name__=="__main__":
    from playwright.sync_api import sync_playwright
    with patch.dict(os.environ,NAS_PROFILE="demo"),tempfile.TemporaryDirectory() as tmp,sync_playwright() as p:
        app=create_app(tmp)
        server=create_server(app,host="127.0.0.1",port=0)
        Thread(target=server.run,daemon=True).start()
        try:
            browser=p.chromium.launch(channel="msedge")
            try:
                with worker(tmp):
                    check(browser.new_page(viewport={"width":1360,"height":900}),
                          "http://127.0.0.1:"+str(server.effective_port),app)
            finally:
                browser.close()
        finally:
            server.close()
