"""Optional end-to-end check with Playwright and Microsoft Edge."""
import tempfile
import sys
from threading import Thread

from waitress import create_server

from app import create_app
from src.protection import worker


def check(page, url):
    page.set_default_timeout(4000)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto(url)
    page.locator('[name=name]').fill("admin")
    page.locator('[name=password]').fill("test-password")
    page.locator(".primary").click()
    page.get_by_text("系统概览", exact=True).last.wait_for()
    page.locator('[data-action=upload]').click()
    page.locator('[type=file]').set_input_files(
        {"name": "测试.txt", "mimeType": "text/plain", "buffer": b"hello"})
    page.locator("dialog .primary").click()
    page.get_by_text("测试.txt", exact=True).first.wait_for()
    with page.expect_download() as dl:
        page.get_by_role("link", name="下载", exact=True).click()
    assert dl.value.path().read_bytes() == b"hello"
    page.get_by_text("更多").click()
    page.get_by_text("移至回收站", exact=True).click()
    page.get_by_text("确认", exact=True).click()
    page.get_by_text("暂无文件").wait_for()
    page.locator("nav [data-action=bin]").click()
    page.get_by_text("恢复", exact=True).click()
    page.get_by_text("确认", exact=True).click()
    page.get_by_text("回收站为空").wait_for()
    page.locator('nav [data-action=drive]').click()
    page.locator('[data-action=pool]').click()
    page.locator("dialog [name=name]").fill("实习池")
    for disk in ["SIM-A", "SIM-B"]:
        page.locator(f'dialog [value="{disk}"]').check()
    page.locator("dialog .primary").click()
    page.get_by_text("RAID 1 模拟", exact=False).wait_for()
    page.locator('[data-action="simulate:SIM-A"]').click()
    page.locator("dialog .primary").click()
    page.get_by_text("降级", exact=True).wait_for()
    if "--preview" in sys.argv:
        page.wait_for_selector("#toast", state="hidden", timeout=6000)
        page.screenshot(path="docs/screenshots/preview.png", full_page=True)
    page.locator('[data-action="simulate:SIM-A"]').click()
    page.locator("dialog .primary").click()
    page.get_by_text("降级", exact=True).wait_for(state="hidden")
    page.locator('nav [data-action=network]').click()
    page.locator('[data-action="smb:1"]').click()
    page.locator("dialog .primary").click()
    page.get_by_text("是", exact=True).wait_for()
    page.locator('[data-action="preview:1"]').click()
    page.locator("dialog").get_by_text("读写", exact=True).wait_for()
    page.locator('[data-action=close]').click()
    page.locator("nav [data-action=protect]").click()
    page.locator('[data-action=plan]').click()
    page.locator('select[name=period]').select_option("10")
    page.locator("dialog .primary").click()
    page.get_by_role("cell", name="每 10 秒（演示）").wait_for()
    page.locator('[data-action=capture]').click()
    page.locator('#kind').select_option('backup')
    page.locator('dialog .primary').click()
    page.locator("td .chip.done").first.wait_for(timeout=8000)
    page.locator("nav [data-action=protect]").click()
    with page.expect_download() as archive:
        page.get_by_text('下载', exact=True).click()
    assert archive.value.path().read_bytes().startswith(b'PK')
    page.locator("td .chip", has_text="定时快照").first.wait_for(timeout=15000)
    if "--preview" in sys.argv:
        page.screenshot(path="docs/screenshots/protection-preview.png", full_page=True)
    page.locator('tr:has(a[href*="/points/"])').first.get_by_text("恢复", exact=True).click()
    page.locator('dialog input[name=name]').fill('浏览器恢复')
    page.locator('dialog .primary').click()
    page.get_by_text('已恢复 1 个文件到 浏览器恢复').wait_for(timeout=8000)
    page.locator('nav [data-action=monitor]').click()
    page.locator('.activity').wait_for()
    if "--preview" in sys.argv:
        page.wait_for_selector("#toast", state="hidden", timeout=6000)
        page.screenshot(path="docs/screenshots/monitor-preview.png", full_page=True)
    page.set_viewport_size({"width": 390, "height": 844})
    for tab in ("monitor", "tasks", "protect"):
        page.locator(f"nav [data-action={tab}]").click()
        page.locator(f"nav [data-action={tab}].active").wait_for()
        assert page.evaluate("document.body.scrollWidth<=innerWidth"), tab
    page.locator("nav [data-action=drive]").click()
    page.get_by_text("模拟磁盘", exact=True).wait_for()
    assert page.evaluate("document.body.scrollWidth<=innerWidth")
    assert not errors, errors
    page.locator("nav [data-action=home]").click()
    page.get_by_text("最近更新").wait_for()
    assert page.evaluate("document.body.scrollWidth<=innerWidth")
    print("Browser check passed")


if __name__ == "__main__":
    from playwright.sync_api import sync_playwright

    with tempfile.TemporaryDirectory() as temp, sync_playwright() as p:
        server = create_server(create_app(temp), host="127.0.0.1", port=0)
        Thread(target=server.run, daemon=True).start()
        try:
            browser = p.chromium.launch(channel="msedge")
            with worker(temp):
                check(browser.new_page(), "http://127.0.0.1:" + str(server.effective_port))
            browser.close()
        finally:
            server.close()

