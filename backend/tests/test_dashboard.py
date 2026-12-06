from datetime import date, timedelta

from tests.conftest import login
from tests.test_trips import make_delivery_order, plan_and_approve


def test_dashboard_empty_day(client, manager):
    d = client.get("/api/dashboard", headers=manager).json()
    assert d["today"]["trips_total"] == 0 and d["today"]["done_pct"] == 0
    assert len(d["sales"]) == 12 and d["sales"][-1]["month"] == date.today().replace(day=1).isoformat()
    assert len(d["production_week"]["days"]) == 7
    assert {k["kind"] for k in d["fleet"]["kinds"]} == {"dump_truck", "excavator", "loader"}
    assert d["forecast"] is None and d["big_order"] is None
    assert [s["fill_pct"] for s in d["stock"]["sites"]] == [61, 43]  # 18 400 и 12 900 из 30 000


def test_dashboard_after_delivery(client, manager):
    make_delivery_order(client, manager, volume=60)
    plan = plan_and_approve(client, manager)
    t = plan["trips"][0]
    drv = login(client, f"driver{t['vehicle_id']}")
    client.post(f"/api/trips/{t['id']}/load", headers=drv, json={})
    client.post(f"/api/trips/{t['id']}/wait", headers=drv, json={"minutes": 30, "reason": "Клиент освобождает площадку", "event_id": "w1"})
    d = client.get("/api/dashboard", headers=manager).json()
    assert any(a["title"] == "Ожидание выгрузки" for a in d["attention"])
    client.post(f"/api/trips/{t['id']}/deliver", headers=drv, json={"actual_m3": 30})
    d = client.get("/api/dashboard", headers=manager).json()
    assert d["today"]["delivered"] == 1 and d["today"]["trips_total"] == 2 and d["today"]["done_pct"] == 50
    assert d["today"]["shipped_m3"] == 30 and d["sales"][-1]["volume_m3"] == 30
    bo = d["big_order"]
    assert bo["shipped_m3"] == 30 and bo["shipped_pct"] == 50 and bo["trips_left"] == 1 and bo["status"] == "in_delivery"
    assert d["orders_month"]["total"] == 1 and d["orders_month"]["groups"][1]["count"] == 1
    side = client.get("/api/dashboard/sidebar", headers=login(client, "mechanic")).json()
    assert side["today"]["delivered"] == 1


def test_dashboard_attention_and_access(client, manager):
    mech = login(client, "mechanic")
    v = client.get("/api/vehicles", headers=mech).json()[0]
    client.post(f"/api/vehicles/{v['id']}/maintenance", headers=mech,
                json={"kind": "ремонт", "description": "Замена сцепления", "planned_end": (date.today() + timedelta(days=2)).isoformat()})
    d = client.get("/api/dashboard", headers=manager).json()
    titles = [a["title"] for a in d["attention"]]
    assert "Ремонт" in titles and "Договор истекает" in titles  # демо-договор ДП-2026/009 заканчивается через 9 дней
    assert d["fleet"]["off"][0]["name"] == v["name"]
    assert client.get("/api/dashboard/sidebar", headers=manager).json()["badges"]["fleet"] >= 1
    assert client.get("/api/dashboard", headers=mech).status_code == 403
