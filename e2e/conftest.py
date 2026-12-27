"""Сквозные тесты интерфейса: браузер Chromium через Playwright, система — как у пользователя (Docker).

Запуск на отдельном чистом стеке, который не трогает рабочую базу: ./e2e/run.sh
Вручную против уже запущенной системы: E2E_URL=http://localhost:8180 E2E_PASSWORD=… pytest e2e
"""
import os

import pytest
from playwright.sync_api import Browser, Page, sync_playwright

BASE = os.environ.get("E2E_URL", "http://localhost:8180").rstrip("/")
PASSWORD = os.environ.get("E2E_PASSWORD", "e2e-pass-123")
CHROME = os.environ.get("E2E_CHROME")      # путь к Chrome, если не установлен браузер Playwright


@pytest.fixture(scope="session")
def browser():
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=CHROME) if CHROME else p.chromium.launch()
        yield b
        b.close()


def open_as(browser: Browser, login: str, mobile: bool = False) -> Page:
    ctx = browser.new_context(viewport={"width": 390, "height": 844} if mobile else {"width": 1440, "height": 900},
                              is_mobile=mobile, has_touch=mobile, locale="ru-RU", timezone_id="Europe/Moscow")
    page = ctx.new_page()
    page.set_default_timeout(15000)
    page.goto(BASE + "/login")
    page.locator("input:not([type=password])").fill(login)
    page.locator("input[type=password]").fill(PASSWORD)
    page.keyboard.press("Enter")
    page.wait_for_url(lambda url: "/login" not in url)
    return page


def api_token(page: Page, login: str) -> str:
    r = page.request.post(BASE + "/api/auth/login", form={"username": login, "password": PASSWORD})
    assert r.ok, r.text()
    return r.json()["access_token"]
