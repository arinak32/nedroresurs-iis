from datetime import date, timedelta

import pandas as pd

from app.generate_history import generate
from app.models import Quarry
from app.services import forecast as svc
from tests.conftest import login


def test_plan_lp_covers_demand_and_respects_limits():
    qs = [Quarry(id=1, name="К1", site_id=1), Quarry(id=2, name="К2", site_id=1)]
    params = {"safety_days": 7, "holding": 3, "cap": {1: 750, 2: 750}, "cost": {1: 100, 2: 150}}
    months = [date(2027, m, 1) for m in (5, 6, 7)]
    demand = [20000, 30000, 25000]
    plan = svc.production_plan(demand, months, 5000, 30000, qs, params)
    for r, d in zip(plan, demand):
        assert r["stock_start"] + r["production"] - d >= -10           # спрос покрыт
        assert r["quarries"][1] <= 750 * svc.WORK_SHIFTS[r["month"].month - 1] + 10   # не выше мощности карьера
        assert 0 <= r["stock_end"] <= 30000                             # не выше вместимости площадки
    # дешёвый карьер загружается первым
    assert plan[0]["quarries"][1] >= plan[0]["quarries"][2]
    # нехватка мощности видна в примечаниях, а не ломает расчёт
    big = svc.production_plan([90000], [date(2027, 7, 1)], 0, 30000, qs, params)
    assert big[0]["shortage"] > 0 and any("не хватает" in n for n in big[0]["notes"])


def test_models_on_seasonal_series():
    idx = pd.date_range("2024-01-01", periods=36, freq="MS")
    season = [0.4, 0.4, 0.7, 0.8, 1.1, 1.3, 1.4, 1.4, 1.2, 1.0, 0.7, 0.4]
    y = pd.Series([20000 * season[d.month - 1] * (1.05 ** (i / 12)) for i, d in enumerate(idx)], index=idx)
    naive = svc.f_naive(y, 6)
    assert list(naive) == list(y.values[24:30])
    sar = svc.f_sarima(y, 6)
    assert all(abs(a - b) / b < 0.15 for a, b in zip(sar, y.values[24:30] * 1.05))


def test_forecast_api_flow(client, manager, db):
    generate(db, years=2, seed=11, end=date.today() - timedelta(days=1))
    db.commit()
    r = client.post("/api/forecast/run", headers=manager, json={"product_id": 1, "horizon": 6})
    assert r.status_code == 200, r.text
    f = r.json()[0]
    assert {m["key"] for m in f["models"]} == {"naive", "sarima", "catboost", "ensemble"}
    best = min(f["models"], key=lambda m: m["mape"])
    assert f["chosen"] == best["key"] and f["auto"]
    assert len(f["forecast"]) == 6 and all(x["lower"] <= x["value"] <= x["upper"] for x in f["forecast"])
    assert len(f["plan"]) == 5 and all(p["stock_end"] <= f["capacity"] for p in f["plan"])
    assert not f["approved"]
    # прогноз на «Обзоре» появляется только после утверждения директором
    assert client.get("/api/dashboard", headers=manager).json()["forecast"] is None
    assert client.post(f"/api/forecast/{f['id']}/approve", headers=manager).status_code == 403
    d = login(client, "director")
    assert client.post(f"/api/forecast/{f['id']}/approve", headers=d).json()["approved"]
    card = client.get("/api/dashboard", headers=manager).json()["forecast"]
    assert card and card["value_m3"] > 0 and card["plan_m3"] >= 0
    # выбранная вручную модель
    r = client.post("/api/forecast/run", headers=manager, json={"product_id": 1, "horizon": 3, "model": "sarima"})
    assert r.json()[0]["chosen"] == "sarima" and len(r.json()[0]["forecast"]) == 3
    assert client.post("/api/forecast/run", headers=manager, json={"horizon": 5}).status_code == 422


def test_plan_params(client, manager):
    d = login(client, "director")
    p = client.get("/api/forecast/params", headers=manager).json()
    assert p["safety_days"] == 7 and len(p["quarries"]) == 4
    p["quarries"][0]["cost_m3"] = 95
    assert client.put("/api/forecast/params", headers=manager, json=p).status_code == 403
    assert client.put("/api/forecast/params", headers=d, json=p).json()["quarries"][0]["cost_m3"] == 95


def test_forecast_needs_history(client, manager):
    r = client.post("/api/forecast/run", headers=manager, json={"product_id": 1})
    assert r.status_code == 422 and "13 месяцев" in r.json()["detail"]
