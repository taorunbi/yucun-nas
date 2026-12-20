"""Operations dashboard, personal sessions and handoff workflow on loopback."""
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
    def toggle(name):
        field=page.locator(f'input[name="{name}"]')
        eye=page.locator(f'button[aria-controls="pw-{name}"]')
        original=field.input_value()
        slash=eye.locator("svg .eyeSlash")
        assert field.get_attribute("type")=="password"
        assert slash.is_visible()
        eye.click()
        assert field.get_attribute("type")=="text" and field.input_value()==original
        assert eye.locator("svg").is_visible() and slash.count()==0
        assert eye.get_attribute("aria-label").startswith("隐藏")
        eye.press("Space")
        assert field.get_attribute("type")=="password" and field.input_value()==original
        assert slash.is_visible() and eye.get_attribute("aria-label").startswith("显示")

    page.goto(url)
    page.locator("[name=name]").fill("demo")
    page.locator("[name=password]").fill("sample-password")
    toggle("password")
    page.locator(".primary").click()
    page.locator(".summary").wait_for()
    client=app.test_client()
    post(client,"login",name="demo",password="sample-password")
    post(client,"library/samples")
    post(client,"users",role="guest",name="reader",password="sample-password")
    post(client,"access",uid=2,sid=2,mode="read")
    dialog=page.locator("dialog")

    def act(name):
        page.locator(f'[data-action="op-{name}"]').click()

    def nav(name):
        page.locator(f'nav [data-action="{name}"]').click()
        page.locator(f'nav .active[data-action="{name}"]').wait_for()

    def preview(name):
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        if "--preview" in sys.argv:
            page.locator("#toast").wait_for(state="hidden")
            page.mouse.move(1,1)
            page.screenshot(path=name,full_page=True)

    nav("ops")
    act("scan")
    dialog.locator(".primary").click()
    page.get_by_text("已验证 8 / 8",exact=False).wait_for()
    nav("ops")
    act("ups:15")
    page.get_by_text("模拟 UPS 剩余 15%").wait_for()
    preview("docs/screenshots/ops-preview.png")
    act("check:1")
    dialog.get_by_text("未发现异常。").wait_for()
    dialog.locator("[data-action=close]").click()
    act("ack:all")
    page.get_by_text("已确认",exact=True).wait_for()
    act("ups:100")
    page.get_by_text("市电正常",exact=False).wait_for()
    act("service:assistant")
    dialog.locator(".primary").click()
    page.get_by_text("文件助手 已暂停",exact=True).wait_for()
    nav("assistant")
    page.get_by_text("文件助手服务已暂停").wait_for()
    nav("ops")
    act("service:assistant")
    dialog.locator(".primary").click()
    page.get_by_text("文件助手 已暂停",exact=True).wait_for(state="hidden")
    act("routes")
    dialog.locator("#opRoute").fill("login")
    assert dialog.locator(".opsRoutes p:visible").count()==1
    dialog.locator("[data-action=close]").click()
    with page.expect_download() as d:
        page.get_by_text("诊断报告",exact=True).click()
    assert "private.txt" not in d.value.path().read_text(encoding="utf8")
    nav("users")
    page.locator('[data-action=add]').click()
    toggle("password")
    dialog.locator("[data-action=close]").click()
    act("team")
    dialog.locator("[name=name]").fill("观察员")
    dialog.locator("[name=member]").check()
    dialog.locator("[name=share_2]").select_option("read")
    dialog.locator(".primary").click()
    page.get_by_text("观察员",exact=True).wait_for()
    act("trace:2")
    dialog.locator("summary").last.click()
    dialog.get_by_text("✓ 查看文件",exact=True).wait_for()
    dialog.locator("[data-action=close]").click()
    nav("drive")
    act("array")
    dialog.locator("#opSlots input").nth(0).check()
    dialog.locator("#opSlots input").nth(2).check()
    dialog.get_by_text("模拟降级",exact=True).wait_for()
    dialog.locator("#opSlots input").nth(1).check()
    dialog.get_by_text("模拟不可用",exact=True).wait_for()
    dialog.locator("[data-action=close]").click()
    nav("account")
    act("password")
    for name in ("old","new","confirm"):
        toggle(name)
    dialog.locator("[data-action=close]").click()
    act("deliver")
    dialog.locator("[name=recipient]").fill("reader")
    dialog.locator(".primary").click()
    page.get_by_text("已发出",exact=True).wait_for()
    page.set_viewport_size({"width":390,"height":844})
    preview("docs/screenshots/account-mobile.png")
    act("withdraw:1")
    dialog.locator(".primary").click()
    page.get_by_text("暂无有效交付。").wait_for()
    act("revoke:others")
    dialog.locator(".primary").click()
    page.get_by_text("结束其他会话",exact=True).wait_for(state="hidden")
    assert not client.get("/api/state").json.get("user")
    page.goto(url+"/mobile")
    page.locator("nav [data-action=photos].active").wait_for()
    page.locator('[data-action=logout]').click()
    page.locator('[name=password]').fill("sample-password")
    toggle("password")
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
    assert not errors,errors
    print("Operations, account and mobile checks passed")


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
