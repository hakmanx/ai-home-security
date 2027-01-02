"""H04. Optional local Chromium check with a disposable service and no external pages."""
import tempfile
from pathlib import Path

from playwright.sync_api import expect
from browser_home import local_browser, service


def exercise(root, screenshot=None):
    with local_browser(root) as (url, page, click):
        heading = page.locator("#heading")
        raster = page.locator(".raster")
        with service(root):
            page.goto(url)
            click("Проверить маску кадра")
            expect(heading).to_have_text("Исключённая зона скрыта")
            expect(raster.locator("span")).to_have_count(32)
            expect(raster.locator(".masked")).to_have_count(8)
            expect(page.locator("#facts")).to_contain_text("Выключена по умолчанию")
            if screenshot:
                page.locator("#work").screenshot(path=screenshot)
            click("Отключить маску и проверить")
            expect(heading).to_have_text("Отправка кадра запрещена")
            expect(raster).to_have_count(0)
        with service(root):
            page.set_viewport_size({"width": 360, "height": 780})
            page.goto(url)
            expect(heading).to_have_text("Отправка кадра запрещена")
            expect(raster).to_have_count(0)
            click("Вернуть маску и проверить")
            expect(raster.locator(".masked")).to_have_count(8)
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            click("Журнал")
            expect(page.locator("#events")).to_contain_text("маска v1 · Отправка кадра запрещена")
    print("H04 PASS 1180 / 360")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        exercise(Path(tmp))
