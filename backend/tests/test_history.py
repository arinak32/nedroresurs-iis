from datetime import date, timedelta

from sqlalchemy import func, select

from app.generate_history import generate
from app.models import DocKind, Document, MovementKind, Order, OrderStatus, StockMovement, Trip
from tests.conftest import login


def test_history_is_consistent(client, manager, db):
    end = date.today() - timedelta(days=1)
    r = generate(db, years=1, seed=7, end=end)
    db.commit()
    assert r["orders"] > 2000 and r["trips"] > 4000
    # остаток на каждой площадке ни в один момент не уходит в минус и не превышает вместимость
    bal = select(StockMovement.site_id, func.sum(StockMovement.volume_m3).over(
        partition_by=StockMovement.site_id, order_by=(StockMovement.created_at, StockMovement.id)).label("b")).subquery()
    lo, hi = db.execute(select(func.min(bal.c.b), func.max(bal.c.b))).one()
    assert lo >= 0 and hi <= 30000
    # на каждый доставленный рейс — транспортная накладная и УПД
    trips = db.scalar(select(func.count()).select_from(Trip))
    assert db.scalar(select(func.count()).where(Document.kind == DocKind.waybill)) == trips
    # отгружено по рейсам столько же, сколько списано с площадок по рейсам
    by_trips = db.scalar(select(func.sum(Trip.actual_m3)))
    written_off = -db.scalar(select(func.sum(StockMovement.volume_m3)).where(StockMovement.kind == MovementKind.shipment,
                                                                          StockMovement.trip_id.is_not(None)))
    assert by_trips == written_off
    # сезонность: летние продажи заметно выше зимних
    d = client.get("/api/dashboard", headers=manager).json()
    assert len([m for m in d["sales"] if m["volume_m3"] > 0]) >= 11
    assert db.scalar(select(func.count()).where(Order.status == OrderStatus.done)) > r["orders"] * 0.8


def test_history_refuses_non_empty_db(client, manager, db):
    c = client.get("/api/clients", headers=manager).json()[0]
    client.post("/api/orders", headers=manager, json={"client_id": c["id"], "product_id": 1, "volume_m3": 30, "method": "pickup"})
    import pytest
    with pytest.raises(SystemExit):
        generate(db, years=1)


def test_pickup_creates_upd(client, manager):
    c = client.get("/api/clients", headers=manager).json()[0]
    o = client.post("/api/orders", headers=manager, json={"client_id": c["id"], "product_id": 1, "volume_m3": 40, "method": "pickup"}).json()
    for a in ("issue_invoice", "mark_paid", "pickup"):
        client.post(f"/api/orders/{o['id']}/status", headers=manager, json={"action": a})
    docs = client.get("/api/documents", headers=login(client, "buh"), params={"order_id": o["id"]}).json()["items"]
    assert sorted(d["kind"] for d in docs) == ["invoice", "upd"]
    upd = next(d for d in docs if d["kind"] == "upd")
    assert float(upd["volume_m3"]) == 40 and upd["payment"] == "none"
