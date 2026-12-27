"""Экран «Клиенты»: показатели по клиенту, карточка, изменение реквизитов."""
from tests.conftest import login
from tests.test_trips import make_delivery_order


def test_summary_card_and_debt(client, manager):
    o = client.post("/api/orders", headers=manager, json={"client_id": 1, "product_id": 1, "volume_m3": 60, "method": "pickup"}).json()
    assert client.post(f"/api/orders/{o['id']}/status", headers=manager, json={"action": "issue_invoice"}).status_code == 200
    row = next(r for r in client.get("/api/clients/summary", headers=manager).json() if r["id"] == 1)
    assert row["orders_count"] == 1 and float(row["volume_year_m3"]) == 60
    assert float(row["debt"]) == float(o["amount"])                    # счёт выставлен, но не оплачен
    card = client.get("/api/clients/1", headers=manager).json()
    assert card["orders"][0]["id"] == o["id"] and card["addresses"]
    assert client.post(f"/api/orders/{o['id']}/status", headers=manager, json={"action": "mark_paid"}).status_code == 200
    row = next(r for r in client.get("/api/clients/summary", headers=manager).json() if r["id"] == 1)
    assert float(row["debt"]) == 0


def test_delivered_order_without_contract_is_not_double_debt(client, manager):
    make_delivery_order(client, manager, volume=30)          # счёт оплачен; УПД после доставки не считается долгом
    row = next(r for r in client.get("/api/clients/summary", headers=manager).json() if r["id"] == 1)
    assert float(row["debt"]) == 0


def test_update_client_rights_and_validation(client, manager):
    body = {"name": "ООО «Новое имя»", "inn": "3250000000", "kpp": "325001001", "client_type": "road",
            "phone": "+7 900 000-00-00", "email": None, "legal_address": "г. Брянск, ул. Примерная, 1"}
    assert client.put("/api/clients/1", headers=manager, json=body).json()["name"] == "ООО «Новое имя»"
    assert client.put("/api/clients/1", headers=manager, json={**body, "inn": "123"}).status_code == 422
    assert client.put("/api/clients/1", headers=login(client, "buh"), json=body).status_code == 403
    assert client.get("/api/clients/1", headers=login(client, "lawyer")).status_code == 200
