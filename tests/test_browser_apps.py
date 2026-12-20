"""Application center walkthrough with a local, disposable test server."""
import json
import os
import sys
import tempfile
from threading import Thread
from unittest.mock import patch

from waitress import create_server

from app import create_app


def check(page, url):
    errors = []
    page.set_default_timeout(5000)
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("request", lambda r: errors.append(r.url) if not r.url.startswith(url + "/") else None)
    page.goto(url)
    page.locator('[name=name]').fill("admin")
    page.locator('[name=password]').fill("test-password")
    page.locator(".primary").click()
    page.locator("nav [data-action=apps]").click()
    dialog = page.locator("dialog")

    def click(action):
        page.locator(f'[data-action="app-{action}"]').click()

    def submit():
        dialog.locator("button.primary").click()
        dialog.wait_for(state="hidden")

    def install(slug, permission):
        click("install:" + slug)
        dialog.locator('[name=grant_1]').select_option(permission)
        submit()
        page.locator(f'[data-slug="{slug}"] .chip.done').wait_for()

    def preview(filename):
        if "--preview" in sys.argv:
            page.locator("#toast").wait_for(state="hidden", timeout=6000)
            page.screenshot(path=filename, full_page=True)

    install("notes", "write")
    click("open:notes")
    page.locator("#noteName").fill("答辩记录")
    page.locator("#noteText").fill("第一个演示文件")
    page.locator("#saveNote").click()
    dialog.get_by_text("答辩记录.txt").click()
    dialog.locator("pre", has_text="第一个演示文件").wait_for()
    page.locator("#noteName").fill("另一份记录")
    page.locator("#noteText").fill("第一个演示文件")
    page.locator("#saveNote").click()
    dialog.get_by_text("另一份记录.txt").wait_for()
    dialog.get_by_text("关闭").click()
    install("finder", "read")
    install("twins", "read")
    click("open:twins")
    dialog.get_by_text("重复组", exact=False).wait_for()
    dialog.get_by_text("关闭").click()
    click("open:finder")
    page.locator("#findFiles").fill("答辩")
    assert dialog.locator("tbody tr").count() == 1
    dialog.get_by_text("关闭").click()
    click("manage:notes")
    click("upgrade:notes")
    dialog.locator("[name=fail]").check()
    submit()
    page.locator("#toast", has_text="已自动回滚").wait_for()
    click("manage:notes")
    click("upgrade:notes")
    submit()
    page.locator('[data-slug=notes]').get_by_text("v1.1.0").wait_for()
    click("open:notes")
    with page.expect_download() as file:
        dialog.get_by_text("导出清单").click()
    assert len(json.loads(file.value.path().read_text(encoding="utf-8"))) == 2
    dialog.get_by_text("关闭").click()
    click("manage:finder")
    click("stop:finder")
    submit()
    page.get_by_text("已停止", exact=True).wait_for()
    preview("docs/screenshots/apps-preview.png")
    page.set_viewport_size({"width": 390, "height": 844})
    click("open:notes")
    dialog.locator(".notePreview").first.wait_for()
    assert dialog.evaluate("e => e.scrollWidth <= e.clientWidth")
    dialog.get_by_text("关闭").click()
    page.set_viewport_size({"width": 1360, "height": 860})
    click("containers")
    page.locator(".containerName").first.wait_for()
    preview("docs/screenshots/containers-preview.png")
    click("start:finder")
    submit()
    page.get_by_text("3 个容器运行中").wait_for()
    click("restart:notes")
    submit()
    page.locator("tr", has_text="轻便签").get_by_text("已启动 2 次").wait_for()
    click("manage:notes")
    click("rollback:notes")
    submit()
    page.locator("tr", has_text="轻便签").get_by_text("v1.0.0", exact=False).wait_for()
    # Grant a guest read access and confirm that no write or admin controls are visible.
    page.locator("nav [data-action=users]").click()
    page.locator("[data-action=add]").click()
    dialog.locator("[name=name]").fill("guest")
    dialog.locator("[name=password]").fill("guest-password")
    dialog.locator("[name=role]").select_option("guest")
    submit()
    page.locator('[data-action="grant:2"]').click()
    dialog.locator("[name=mode]").select_option("read")
    submit()
    guest = page.context.browser.new_page()
    guest.set_default_timeout(5000)
    guest.goto(url)
    guest.locator("[name=name]").fill("guest")
    guest.locator("[name=password]").fill("guest-password")
    guest.locator(".primary").click()
    guest.locator("nav [data-action=apps]").click()
    guest.locator('[data-action="app-open:notes"]').click()
    guest.get_by_text("答辩记录.txt").click()
    guest.locator("pre", has_text="第一个演示文件").wait_for()
    assert not guest.locator("#saveNote,[data-action^='app-manage']").count()
    page.locator("nav [data-action=apps]").click()
    click("manage:notes")
    click("configure:notes")
    dialog.locator("[name=grant_1]").select_option("none")
    submit()
    page.locator("tr", has_text="轻便签").get_by_text("0 个目录").wait_for()
    guest.get_by_text("另一份记录.txt").click()
    guest.get_by_text("没有操作权限").wait_for()
    guest.close()
    click("manage:notes")
    click("uninstall:notes")
    submit()
    page.locator("tr", has_text="轻便签").wait_for(state="hidden")
    click("catalog")
    page.get_by_text("配置已保留").wait_for()
    click("install:notes")
    assert dialog.locator("[name=grant_1]").input_value() == "none"
    dialog.get_by_text("关闭").click()
    page.set_viewport_size({"width": 390, "height": 844})
    for tab in ["catalog", "containers"]:
        click(tab)
        page.locator(f'[data-action="app-{tab}"].selected').wait_for()
        assert page.evaluate("document.body.scrollWidth<=innerWidth"), tab
    click("manage:finder")
    click("configure:finder")
    assert dialog.evaluate("e => e.scrollWidth <= e.clientWidth")
    dialog.get_by_text("关闭").click()
    assert not errors, errors
    print("Applications browser check passed")


if __name__ == "__main__":
    from playwright.sync_api import sync_playwright

    with patch.dict(os.environ, NAS_PROFILE="demo"), tempfile.TemporaryDirectory() as tmp, sync_playwright() as p:
        server = create_server(create_app(tmp), host="127.0.0.1", port=0)
        Thread(target=server.run, daemon=True).start()
        try:
            browser = p.chromium.launch(channel="msedge")
            check(browser.new_page(viewport={"width": 1360, "height": 860}),
                  "http://127.0.0.1:" + str(server.effective_port))
            browser.close()
        finally:
            server.close()

