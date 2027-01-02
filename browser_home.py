"""H03/H07 on an isolated local DEMO with synthetic signals."""
from contextlib import contextmanager
from pathlib import Path
import json
import shutil
import socket
import subprocess
import tempfile

from playwright.sync_api import expect, sync_playwright

BASE = Path(__file__).resolve().parent


def make(root, *args):
    subprocess.run(["make", "-s", *args], cwd=root, check=True, timeout=20)


@contextmanager
def service(root):
    make(root, "demo")
    try:
        yield
    finally:
        make(root, "stop-demo")


@contextmanager
def local_browser(root):
    for path in ("module.json", "run.py", "engine.py", "retention.py", "outbox.py", "domain.py", "Makefile"):
        shutil.copyfile(BASE / path, root / path)
    shutil.copytree(BASE / "web", root / "web")
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    meta = json.loads((root / "module.json").read_text())
    meta["port"] = port
    (root / "module.json").write_text(json.dumps(meta))
    url = f"http://127.0.0.1:{port}/"
    errors = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=shutil.which("chromium"), headless=True)
        page = browser.new_page(viewport={"width": 1180, "height": 900})
        page.set_default_timeout(5000)
        page.on("pageerror", lambda error: errors.append(str(error)))

        def restrict(route):
            if route.request.url.startswith(url):
                return route.continue_()
            errors.append("external request")
            route.abort()

        page.route("**/*", restrict)
        def click(label):
            page.get_by_role("button", name=label, exact=True).click()
            expect(page.locator("#waiting")).to_be_hidden()
            expect(page.locator("#warning")).to_be_hidden()

        yield url, page, click
        assert not errors, errors
        print("Chromium", browser.version)
        browser.close()


def exercise(root, screenshot=None):
    with local_browser(root) as (url, page, click):
        heading = page.locator("#heading")
        facts = page.locator("#facts")
        close = page.locator('[data-action="close"]')
        with service(root):
            page.goto(url)
            click("Проверить доставку")
            click("Движение через 45 с")
            click("Повторить сигнал")
            expect(heading).to_have_text("P2 · Открыт")
            expect(facts).to_contain_text("45 с за пределами окна 30 с")
            click("До напоминания P2")
            click("Показать события")
            expect(facts).to_contain_text("02.01 00:14:50")
            page.once("dialog", lambda dialog: dialog.accept())
            click("Начать заново")
            page.locator("#ai").select_option("offline")
            expect(page.locator("#status")).to_contain_text("недоступен")
            click("Протечка воды")
            expect(heading).to_have_text("P1 · Открыт")
            click("Увидел")
            expect(heading).to_have_text("P1 · Принят в работу")
            expect(page.locator("#summary")).to_contain_text("Причина открыта")
            expect(close).to_have_count(0)
            if screenshot:
                page.locator("#work").screenshot(path=screenshot)
        with service(root):
            page.set_viewport_size({"width": 360, "height": 780})
            page.goto(url)
            expect(heading).to_have_text("P1 · Принят в работу")
            expect(close).to_have_count(0)
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            click("Имитировать сухой датчик")
            expect(heading).to_have_text("P1 · Условие исчезло")
            expect(close).to_have_count(0)
            click("Получить проверку владельца")
            click("Подтвердить устранение")
            expect(heading).to_have_text("P1 · Закрыт")
            click("Журнал")
            expect(page.locator("#events")).to_contain_text("движение отдельно")
            expect(page.locator("#events")).to_contain_text("Принят в работу · датчик активен")
    print("H03 H07 PASS 1180 / 360")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        exercise(Path(tmp))
