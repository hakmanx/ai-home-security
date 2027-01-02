"""H08. Restart the disposable DEMO between the live and retained fixtures."""
import tempfile
from pathlib import Path

from playwright.sync_api import expect
from browser_home import local_browser, service


def exercise(root, screenshot=None):
    with local_browser(root) as (url, page, click):
        facts = page.locator("#facts")
        heading = page.locator("#heading")
        counts = "Уникальных сообщений — 1 · попыток доставки — 1"
        with service(root):
            page.goto(url)
            click("Сигнал двери MQTT")
            expect(heading).to_have_text("P2 · Открыт")
            expect(facts).to_contain_text(counts)
            click("Увидел")
            click("Контакт закрыт")
            click("Получить проверку владельца")
            click("Подтвердить устранение")
        with service(root):
            page.goto(url)
            expect(heading).to_have_text("P2 · Закрыт")
            expect(facts).to_contain_text(counts)
            click("Повторить старое MQTT-сообщение")
            expect(facts).to_contain_text("Повтор пропущен")
            expect(facts).to_contain_text("3600 с")
            expect(facts).to_contain_text(counts)
            expect(heading).to_have_text("P2 · Закрыт")
            if screenshot:
                page.locator("#work").screenshot(path=screenshot)
            page.set_viewport_size({"width": 360, "height": 780})
            click("Повторить старое MQTT-сообщение")
            expect(facts).to_contain_text(counts)
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            click("Журнал")
            expect(page.locator("#events")).to_contain_text("H08 · Повтор пропущен")
    print("H08 PASS 1180 / 360")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        exercise(Path(tmp))
