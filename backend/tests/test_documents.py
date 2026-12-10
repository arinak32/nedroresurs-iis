from datetime import date, timedelta

from tests.conftest import login
from tests.test_trips import TODAY, make_delivery_order, plan_and_approve

COMPANY = {"name": "ООО «Тест»", "short_name": "ООО «Тест»", "inn": "3200000000", "kpp": "320001001", "ogrn": "1000000000000",
           "address": "г. Брянск", "phone": "", "email": "", "bank": "Тестовый банк", "bik": "045402601",
           "corr_account": "30101810300000000601", "account": "40702810100000000001", "director": "Иванов И. И.",
           "director_gen": "", "accountant": "Петрова П. П.", "loading_address": "пос. Свень", "invoice_due_days": "3"}


def test_company_only_admin(client, manager):
    assert client.put("/api/settings/company", headers=manager, json=COMPANY).status_code == 403
    adm = login(client, "admin")
    r = client.put("/api/settings/company", headers=adm, json=COMPANY)
    assert r.status_code == 200 and r.json()["inn"] == "3200000000"
    bad = dict(COMPANY, inn="12")
    assert client.put("/api/settings/company", headers=adm, json=bad).status_code == 422


def test_invoice_payment_moves_order_to_planning(client, manager):
    c = client.get("/api/clients", headers=manager).json()[0]
    o = client.post("/api/orders", headers=manager, json={"client_id": c["id"], "product_id": 1, "volume_m3": 60,
                    "method": "delivery", "address_id": c["addresses"][0]["id"]}).json()
    client.post(f"/api/orders/{o['id']}/status", headers=manager, json={"action": "issue_invoice"})
    buh = login(client, "buh")
    docs = client.get("/api/documents", headers=buh, params={"kind": "invoice"}).json()
    inv = docs["items"][0]
    assert float(inv["amount"]) == float(o["amount"]) and inv["payment"] == "unpaid" and docs["unpaid_count"] == 1
    half = round(float(inv["amount"]) / 2, 2)
    r = client.post(f"/api/documents/{inv['id']}/payment", headers=buh, json={"amount": half})
    assert r.json()["payment"] == "partial"
    assert client.get(f"/api/orders/{o['id']}", headers=manager).json()["status"] == "awaiting_payment"
    assert client.post(f"/api/documents/{inv['id']}/payment", headers=buh, json={"amount": 10**9}).status_code == 422
    rest = round(float(inv["amount"]) - half, 2)
    assert client.post(f"/api/documents/{inv['id']}/payment", headers=buh, json={"amount": rest}).json()["payment"] == "paid"
    assert client.get(f"/api/orders/{o['id']}", headers=manager).json()["status"] == "planning"
    assert client.post(f"/api/documents/{inv['id']}/payment", headers=manager, json={"amount": 1}).status_code == 403


def test_pdfs_and_registry(client, manager):
    client.put("/api/settings/company", headers=login(client, "admin"), json=COMPANY)
    make_delivery_order(client, manager, volume=30)
    trip = plan_and_approve(client, manager)["trips"][0]
    d = login(client, f"driver{trip['vehicle_id']}")
    client.post(f"/api/trips/{trip['id']}/load", headers=d, json={})
    client.post(f"/api/trips/{trip['id']}/deliver", headers=d, json={"actual_m3": 30})
    buh = login(client, "buh")
    items = client.get("/api/documents", headers=buh).json()["items"]
    kinds = {x["kind"] for x in items}
    assert next(x for x in items if x["kind"] == "upd")["payment"] == "none"  # оплачено по счёту
    assert kinds == {"invoice", "waybill", "upd"}
    for x in items:
        r = client.get(f"/api/documents/{x['id']}/pdf", headers=buh)
        assert r.status_code == 200 and r.content[:4] == b"%PDF" and len(r.content) > 5000
    r = client.get("/api/documents/registry", headers=buh, params={"date_from": TODAY, "date_to": TODAY})
    assert r.status_code == 200 and r.content[:2] == b"PK"


def test_amount_in_words():
    from decimal import Decimal
    from app.services.documents import amount_in_words
    assert amount_in_words(Decimal("1035000")) == "Один миллион тридцать пять тысяч рублей 00 копеек"
    assert amount_in_words(Decimal("21001.31")) == "Двадцать одна тысяча один рубль 31 копейка"
    assert amount_in_words(Decimal("2.04")) == "Два рубля 04 копейки"


def contract_payload(client, h, **kw):
    c = client.get("/api/clients", headers=h).json()[0]
    p = {"client_id": c["id"], "product_id": 1, "number": "Д-2026/041", "volume_m3": 60, "price_m3": 1100,
         "date_from": (date.today() - timedelta(days=30)).isoformat(), "date_to": (date.today() + timedelta(days=60)).isoformat(),
         "signed_date": (date.today() - timedelta(days=31)).isoformat(), "procurement_no": "0127300001126000412",
         "method": "delivery", "address_id": c["addresses"][0]["id"]}
    p.update(kw)
    return p


def test_contract_flow(client, manager):
    law = login(client, "lawyer")
    assert client.post("/api/contracts", headers=manager, json=contract_payload(client, law)).status_code == 403
    r = client.post("/api/contracts", headers=law, json=contract_payload(client, law))
    assert r.status_code == 201, r.text
    ct = r.json()
    assert ct["status"] == "active" and float(ct["amount"]) == 66000
    assert client.post("/api/contracts", headers=law, json=contract_payload(client, law)).status_code == 409
    # заказ по договору: цена из договора, подтверждение без счёта
    o = client.post("/api/orders", headers=manager, json={"client_id": ct["client_id"], "product_id": 1, "volume_m3": 30,
                    "method": "delivery", "address_id": ct["address_id"], "contract_id": ct["id"]}).json()
    assert float(o["price_m3"]) == 1100 and float(o["amount"]) == 33000
    client.post(f"/api/orders/{o['id']}/status", headers=manager, json={"action": "confirm"})
    trip = plan_and_approve(client, manager)["trips"][0]
    d = login(client, f"driver{trip['vehicle_id']}")
    client.post(f"/api/trips/{trip['id']}/load", headers=d, json={})
    client.post(f"/api/trips/{trip['id']}/deliver", headers=d, json={"actual_m3": 30})
    ct = next(x for x in client.get("/api/contracts", headers=law).json() if x["id"] == ct["id"])
    # по договору счёта нет: к оплате — УПД
    buh = login(client, "buh")
    upd = client.get("/api/documents", headers=buh, params={"kind": "upd"}).json()["items"][0]
    assert upd["payment"] == "unpaid"
    assert client.post(f"/api/documents/{upd['id']}/payment", headers=buh, json={"amount": 33000}).json()["payment"] == "paid"
    assert float(ct["shipped_m3"]) == 30
    pdf = client.get(f"/api/contracts/{ct['id']}/pdf", headers=law)
    assert pdf.content[:4] == b"%PDF"


def test_contract_expiring_status(client):
    law = login(client, "lawyer")
    p = contract_payload(client, law, number="Д-1", date_to=(date.today() + timedelta(days=10)).isoformat())
    assert client.post("/api/contracts", headers=law, json=p).json()["status"] == "expiring"
    p = contract_payload(client, law, number="Д-2", method="delivery", address_id=None)
    assert client.post("/api/contracts", headers=law, json=p).status_code == 422


def test_licenses(client):
    law = login(client, "lawyer")
    lic = client.get("/api/licenses", headers=law).json()
    # два участка недр, на каждом по два карьера — все четыре карьера под лицензией
    assert len(lic) == 2 and all(x["status"] == "ok" for x in lic)
    assert sorted(sum((x["quarry_ids"] for x in lic), [])) == [1, 2, 3, 4]
    r = client.put(f"/api/licenses/{lic[0]['id']}", headers=law,
                   json={"quarry_ids": lic[0]["quarry_ids"], "number": "БРН 9999 ТЭ", "valid_to": (date.today() + timedelta(days=30)).isoformat()})
    assert r.json()["status"] == "warn" and r.json()["days_left"] == 30


def test_root_redirects_to_frontend(client):
    r = client.get("/", follow_redirects=False)
    assert r.status_code == 307 and r.headers["location"].startswith("http://localhost:8080")


def test_new_address_for_existing_client(client, manager):
    c = client.get("/api/clients", headers=manager).json()[0]
    law = login(client, "lawyer")
    r = client.post(f"/api/clients/{c['id']}/addresses", headers=law, json={"address": "г. Брянск, ул. Новая, 1", "distance_km": 25})
    assert r.status_code == 201 and float(r.json()["distance_km"]) == 25
    assert client.post(f"/api/clients/{c['id']}/addresses", headers=login(client, "buh"), json={"address": "x y z", "distance_km": 1}).status_code == 403
    q = client.get("/api/orders/quote", headers=law, params={"product_id": 1, "volume_m3": 30, "method": "delivery", "address_id": r.json()["id"]}).json()
    assert float(q["delivery_m3"]) == 600  # 50 км туда и обратно → 3 шага по 200 ₽


def test_document_time_is_moscow():
    from datetime import datetime, timezone
    from app.services.documents import local_time
    # сервер в контейнере работает в UTC, а в накладной время должно быть московским
    assert local_time(datetime(2026, 12, 6, 4, 47, tzinfo=timezone.utc)) == "06.12.2026 07:47"


def test_license_obligations():
    from app.models import License
    from app.services.contracts import default_obligations, obligation_status
    lic = License(number="БРН 034753 ТП", kind="geology", registered_on=date(2025, 7, 4), valid_to=date(2027, 7, 4))
    obs = {o.title.split()[0]: o.due_date for o in default_obligations(lic)}
    # сроки из условий пользования недрами: проект — 6 мес., экспертиза — 22 мес., рекультивация — за 12 мес. до конца
    assert obs["Утвердить"] == date(2026, 1, 4)
    assert obs["Представить"] == date(2027, 5, 4)
    assert obs["Подготовить"] == date(2026, 7, 4)
    reports = [o.due_date for o in default_obligations(lic) if o.title.startswith("Годовой")]
    assert reports == [date(2026, 2, 15), date(2027, 2, 15)]
    ob = default_obligations(lic)[0]
    assert obligation_status(ob, date(2026, 1, 10))[0] == "overdue"
    assert obligation_status(ob, date(2025, 12, 1))[0] == "soon"


def test_license_api_and_attention(client, manager):
    law = login(client, "lawyer")
    lics = client.get("/api/licenses", headers=law).json()
    real = next(x for x in lics if x["number"] == "БРН 034753 ТП")
    assert real["kind_ru"] == "геологическое изучение" and real["area_name"] == "Лесозавод-3" and float(real["resources_m3"]) == 280349
    assert len(real["obligations"]) >= 4
    r = client.post(f"/api/licenses/{real['id']}/obligations", headers=law,
                    json={"title": "Согласовать план горных работ", "due_date": (date.today() + timedelta(days=10)).isoformat()})
    ob = next(o for o in r.json()["obligations"] if o["title"] == "Согласовать план горных работ")
    assert ob["status"] == "soon"
    att = client.get("/api/dashboard", headers=manager).json()["attention"]
    assert any(a["title"] == "Срок по лицензии" for a in att)
    assert client.post(f"/api/obligations/{ob['id']}/done", headers=law).json()["status"] == "done"
    assert client.post(f"/api/obligations/{ob['id']}/done", headers=manager).status_code == 403
    att = client.get("/api/dashboard", headers=manager).json()["attention"]
    assert not any("горных работ" in a["text"] for a in att)
