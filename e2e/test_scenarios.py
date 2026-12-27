"""Сценарии пользователей из главы 2 (рисунки 2.1–2.4), выполняемые в браузере."""
import re
from datetime import date

from playwright.sync_api import expect

from conftest import BASE, api_token, open_as


def field(page, label):
    return page.locator(".field", has=page.locator("label", has_text=re.compile(f"^{label}$"))).locator("select, input").first


def test_wrong_password_and_role_menu(browser):
    ctx = browser.new_context()
    page = ctx.new_page()
    page.goto(BASE + "/login")
    page.locator("input:not([type=password])").fill("manager")
    page.locator("input[type=password]").fill("неверный-пароль")
    page.keyboard.press("Enter")
    expect(page.get_by_text(re.compile("Неверный логин или пароль", re.I))).to_be_visible()
    ctx.close()

    driver = open_as(browser, "driver1", mobile=True)
    expect(driver.get_by_role("button", name="Выйти")).to_be_visible()
    expect(driver.get_by_role("link", name=re.compile("Заказы"))).to_have_count(0)   # водителю меню офиса недоступно
    driver.context.close()

    buh = open_as(browser, "buh")
    expect(buh.get_by_role("link", name=re.compile("Документы"))).to_be_visible()
    expect(buh.get_by_role("link", name=re.compile("Рейсы"))).to_have_count(0)      # бухгалтеру рейсы не показываются
    expect(buh.get_by_role("link", name=re.compile("Настройки"))).to_have_count(0)  # настройки — только администратору
    buh.context.close()


def test_order_to_delivery_documents(browser):
    """Заказ с доставкой → счёт → оплата → план рейсов → водитель доставляет → ТН и УПД у бухгалтера."""
    m = open_as(browser, "manager")
    m.goto(BASE + "/orders")
    m.get_by_role("button", name="Новый заказ +").click()
    client = field(m, "Клиент")
    client.select_option(index=1)
    field(m, "Объём, м³").fill("30")
    m.get_by_role("button", name="Доставка").click()
    expect(m.get_by_role("button", name="Сохранить заказ")).to_be_enabled()
    m.get_by_role("button", name="Сохранить заказ").click()
    m.get_by_role("button", name="Выставить счёт").click()
    m.get_by_role("button", name="Оплата получена").click()
    expect(m.get_by_text("Планирование").first).to_be_visible()

    today = date.today().isoformat()
    m.goto(BASE + "/trips")
    m.locator("input[type=date]").fill(today)
    m.get_by_role("button", name=re.compile("Рассчитать план")).click()
    expect(m.get_by_text("Черновик плана")).to_be_visible()
    expect(m.get_by_text("Оптимизация плана")).to_be_visible()
    m.get_by_role("button", name="Утвердить план").click()
    expect(m.get_by_text("План утверждён")).to_be_visible()

    token = api_token(m, "manager")
    plan = m.request.get(f"{BASE}/api/route-plans?plan_date={today}", headers={"Authorization": f"Bearer {token}"}).json()
    vehicle = plan["trips"][0]["vehicle_id"]          # в демо-данных водитель N закреплён за самосвалом N

    d = open_as(browser, f"driver{vehicle}", mobile=True)
    d.get_by_role("button", name="Погружен, выезжаю").click()
    d.get_by_role("button", name="Выгрузил у клиента").click()
    d.get_by_role("button", name="Да, полностью").click()
    d.get_by_role("button", name="Подтвердить доставку").click()
    expect(d.get_by_text("Все рейсы выполнены ✓")).to_be_visible()        # единственный рейс водителя закрыт

    m.reload()
    m.locator("input[type=date]").fill(today)
    expect(m.get_by_text("Доставлен").first).to_be_visible()          # отметка водителя видна менеджеру
    expect(m.get_by_text("1 / 1")).to_be_visible()

    b = open_as(browser, "buh")
    b.goto(BASE + "/documents")
    expect(b.get_by_text(re.compile("ТН|Транспортная накладная")).first).to_be_visible()
    expect(b.get_by_text(re.compile("УПД")).first).to_be_visible()
    for p in (m, d, b):
        p.context.close()


def test_forecast_requires_history(browser):
    """На чистой базе без истории продаж прогноз не строится, система объясняет почему."""
    p = open_as(browser, "director")
    p.goto(BASE + "/forecast")
    p.get_by_role("button", name=re.compile("Построить прогноз")).first.click()
    expect(p.get_by_text(re.compile("минимум за 13 месяцев"))).to_be_visible()
    p.context.close()
