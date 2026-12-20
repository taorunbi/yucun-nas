"""Desktop/mobile gallery test. Use only generated images and loopback requests."""
import io
import os
import sys
import tempfile
from threading import Thread
from unittest.mock import patch

from PIL import Image
from waitress import create_server
from app import create_app


def check(page, url):
    errors = []
    page.set_default_timeout(6500)
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("request", lambda r: errors.append(r.url) if not r.url.startswith(url + "/") else None)
    page.goto(url)
    page.locator("[name=name]").fill("demo")
    page.locator("[name=password]").fill("test-password")
    page.locator(".primary").click()
    dialog = page.locator("dialog")
    close = dialog.locator("[data-action=close]")

    def act(key):
        page.locator(f'[data-action="ph-{key}"]').first.click()

    def ready():
        page.wait_for_function("Array.from(document.querySelectorAll('.tile img')).every(im=>im.complete && im.naturalWidth)")

    def preview(file):
        if "--preview" in sys.argv:
            page.locator("#toast").wait_for(state="hidden")
            page.mouse.move(1, 1)
            page.screenshot(path=file, full_page=True)

    page.locator("nav [data-action=photos]").click()
    act("samples")
    page.locator("#photoProgress", has_text="完成 10 / 10").wait_for(timeout=18000)
    close.click()
    page.locator(".tile").nth(9).wait_for()
    ready()
    page.locator(".heart").first.click()
    page.locator(".liked").first.wait_for()
    preview("docs/screenshots/gallery-preview.png")
    page.locator(".tileOpen").first.click()
    photo = dialog.locator(".frame img")
    photo.wait_for()
    start = photo.get_attribute("src")
    page.keyboard.press("ArrowRight")
    assert photo.get_attribute("src") != start
    close.click()
    act("new")
    dialog.locator("[name=name]").fill("山海之旅")
    dialog.locator(".primary").click()
    page.locator(".galleryTitle h3", has_text="山海之旅").wait_for()
    act("tab:timeline")
    act("choose")
    page.locator(".tileOpen").nth(0).click()
    page.locator(".tileOpen").nth(1).click()
    act("add")
    dialog.locator(".primary").click()
    page.locator(".galleryTitle h3", has_text="山海之旅").wait_for()
    assert page.locator(".tile").count() == 2
    page.locator('nav [data-action=users]').click()
    page.locator('[data-action=add]').click()
    dialog.locator('[name=name]').fill("reader")
    dialog.locator('[name=password]').fill("test-reader")
    dialog.locator('[name=role]').select_option("guest")
    dialog.locator(".primary").click()
    page.get_by_text("reader", exact=True).wait_for()
    page.locator('nav [data-action=photos]').click()
    act("manage:1")
    dialog.locator('[name=username]').fill("reader")
    dialog.locator(".primary").click()
    page.get_by_text("已分享给 1 人", exact=True).wait_for()
    guest = page.context.browser.new_page()
    guest.set_default_timeout(5500)
    guest.goto(url)
    guest.locator("[name=name]").fill("reader")
    guest.locator("[name=password]").fill("test-reader")
    guest.locator(".primary").click()
    guest.locator("nav [data-action=photos]").click()
    guest.locator(".albumCard").first.click()
    guest.locator(".tileOpen").first.click()
    guest.wait_for_function("document.querySelector('.frame img')?.naturalWidth > 0")
    assert not guest.locator("dialog a,[data-action='ph-upload']").count()
    preview_url = guest.locator(".frame img").get_attribute("src")
    act("manage:1")
    act("revoke:2")
    dialog.locator(".primary").click()
    page.get_by_text("仅自己可见", exact=True).wait_for()
    assert guest.request.get(url + preview_url).status == 404
    guest.close()
    page.set_viewport_size({"width": 390, "height": 844})
    act("tab:timeline")
    page.locator(".tile").nth(9).wait_for()
    ready()
    assert page.evaluate("document.body.scrollWidth<=innerWidth")
    preview("docs/screenshots/gallery-mobile.png")
    with page.expect_download() as archive:
        page.get_by_text("导出图库", exact=True).click()
    act("import")
    dialog.locator("input[type=file]").set_input_files(archive.value.path())
    dialog.locator(".primary").click()
    page.locator("#toast", has_text="跳过 10 张").wait_for()
    act("tab:favs")
    page.locator(".galleryTitle h3", has_text="收藏").wait_for()
    assert page.locator(".tileOpen").count() == 1
    page.locator(".tileOpen").click()
    assert dialog.evaluate("e=>e.scrollWidth<=e.clientWidth")
    close.click()
    act("tab:timeline")
    page.locator(".tile").nth(9).wait_for()

    # A large, incompressible PNG forces multiple requests. Interrupt the second one.
    buf = io.BytesIO()
    Image.new("RGB", (720, 640), "coral").save(buf, "PNG", compress_level=0)
    photo_input = dict(name="分块测试.png", mimeType="image/png", buffer=buf.getvalue())
    positions = []

    def interrupt(route):
        positions.append(route.request.url)
        if len(positions) == 2:
            route.abort()
        else:
            route.continue_()

    page.route("**/api/gallery/uploads/*/chunk", interrupt)
    act("upload")
    page.locator("#photoFiles").set_input_files(photo_input)
    page.locator("#sendPhotos").click()
    page.locator("#sendPhotos", has_text="继续备份").wait_for()
    assert len(positions) == 2
    page.unroute("**/api/gallery/uploads/*/chunk", interrupt)
    close.click()
    page.reload()
    page.locator("nav [data-action=photos]").click()
    act("upload")
    resumed = []
    page.on("response", lambda r: resumed.append(r.json()) if r.url.endswith("/gallery/uploads") else None)
    page.locator("#photoFiles").set_input_files(photo_input)
    page.locator("#sendPhotos").click()
    page.locator("#photoProgress", has_text="完成 1 / 1").wait_for()
    assert resumed[0]["offset"] == 524288, resumed
    page.locator("#photoFiles").set_input_files(photo_input)
    page.locator("#sendPhotos").click()
    page.locator("#photoProgress", has_text="已去重 1 张").wait_for()
    close.click()
    page.locator(".tile").nth(10).wait_for()
    page.get_by_role("button", name="分块测试.png").click()
    with page.expect_download() as file:
        dialog.get_by_text("原图", exact=True).click()
    assert file.value.path().read_bytes() == buf.getvalue()
    dialog.get_by_text("移入回收站").click()
    dialog.locator(".primary").click()
    dialog.wait_for(state="hidden")
    act("tab:trash")
    page.get_by_role("button", name="分块测试.png").click()
    dialog.get_by_text("恢复到图库").click()
    dialog.locator(".primary").click()
    page.get_by_text("照片回收站为空").wait_for()
    assert not errors, errors
    print("Gallery browser check passed")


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

