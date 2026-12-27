"""Оптимизация плана рейсов: сравнение с базовым распределением, приоритет просроченных, параметры, источник расстояний."""
from datetime import date

from app.services import routing
from app.services.distance import HaversineProvider, OsrmProvider
from tests.conftest import login
from tests.test_trips import TODAY, make_delivery_order


def job(key, minutes, overdue=0):
    return routing.Job(key=key, order_id=key, product_id=1, m3=30, km_one_way=minutes / 3, quarry_id=1,
                       minutes=minutes, overdue_days=overdue, meta={"desired": date(2026, 7, 1)})


def test_optimizer_packs_shift_better_than_queue():
    # очередь диспетчера: 300 и 250 мин расходятся по двум самосвалам, дальше рейсы «не влезают»;
    # оптимизация укладывает 200+200+200 и 300+250 — на 150 минут работы больше
    jobs = [job(i, m) for i, m in enumerate([300, 250, 250, 200, 200, 200])]
    base = routing.baseline(jobs, [1, 2], 600)
    best = routing.optimize(jobs, [1, 2], 600, time_limit_s=1)
    served = lambda r: sum(j.minutes for route in r.routes.values() for j in route)
    assert served(base) == 1000
    assert served(best) == 1150
    assert all(sum(j.minutes for j in route) <= 600 for route in best.routes.values())


def test_overdue_trip_goes_first():
    jobs = [job(0, 500, overdue=2), job(1, 300), job(2, 300)]
    best = routing.optimize(jobs, [1], 600, time_limit_s=1)
    assert [j.key for j in best.routes[1]] == [0]          # просроченный рейс важнее двух обычных


def test_quarry_choice_balances_equal_distances():
    class Q:
        def __init__(self, i): self.id, self.lat, self.lon = i, 53.1, 34.3
    used = {}
    picks = [routing.choose_quarry((53.2, 34.4), [Q(1), Q(2)], used)[0] for _ in range(4)]
    assert picks == [1, 2, 1, 2]


def test_osrm_unavailable_falls_back_to_haversine():
    p = OsrmProvider("http://127.0.0.1:9", HaversineProvider())
    a, b = (53.105, 34.303), (53.258, 34.371)
    assert p.distance_km(a, b) == HaversineProvider().distance_km(a, b) > 0


def test_plan_stats_and_params(client, manager):
    for _ in range(3):
        make_delivery_order(client, manager, volume=90)
    p = client.post("/api/route-plans", headers=manager, json={"plan_date": TODAY}).json()
    st = p["stats"]
    assert p["algorithm"] == "optimal" and st["jobs"] == 9
    assert st["optimal"]["m3"] >= st["baseline"]["m3"] and st["optimal"]["trips"] == len(p["trips"])
    assert st["optimal"]["fuel_rub"] > 0 and any(x["kind"] == "quarry" for x in p["points"])
    assert all(t["lat"] is not None for t in p["trips"])
    b = client.post("/api/route-plans", headers=manager, json={"plan_date": TODAY, "algorithm": "baseline"}).json()
    assert b["algorithm"] == "baseline" and b["stats"]["optimal"] is None

    params = client.get("/api/route-params", headers=manager).json()
    assert params["shift_h"] == 12
    assert client.put("/api/route-params", headers=manager, json=params).status_code == 403
    director = login(client, "director")
    params["fuel_price"] = 80
    assert client.put("/api/route-params", headers=director, json=params).json()["fuel_price"] == 80
