"""Планирование рейсов на день (раздел 2.6.3, формулы 1.5 и 2.4).

Рейс — самосвал загружается на карьере, везёт до 30 м³ одному клиенту и возвращается на карьер.
Задача дня: распределить рейсы между самосвалами на линии так, чтобы
  1) в первую очередь вывезти заказы с наступившим и просроченным сроком,
  2) вывезти как можно больше песка за смену (смена — 12 ч на самосвал),
  3) при прочих равных — меньше пробег и равномерная загрузка водителей.
Это задача маршрутизации с ограничением времени и необязательными посещениями
(часть рейсов может не поместиться — за каждый пропущенный рейс назначается штраф);
она решается библиотекой OR-Tools: первое решение — «самая дешёвая дуга», затем
управляемый локальный поиск (Guided Local Search) в пределах заданного времени.

Для сравнения считается базовый вариант, близкий к работе диспетчера вручную:
рейсы берутся по очереди (срок → номер заказа) и отдаются самосвалу с наименьшей загрузкой.
Оба варианта используют одни и те же расстояния и нормы времени, поэтому их разница — эффект алгоритма.
"""
import math
import time
from dataclasses import dataclass, field
from datetime import date

from .distance import provider

PENALTY_PER_MIN = 100        # штраф за пропуск рейса — за минуту его длительности
OVERDUE_FACTOR = 1.0         # каждый день просрочки увеличивает штраф ещё на 100 %
OVERDUE_CAP = 10
SPAN_COEF = 5                # стоимость минуты самой длинной смены — выравнивает загрузку водителей


@dataclass
class Job:
    """Один рейс до 30 м³ по заказу."""
    key: int
    order_id: int
    product_id: int
    m3: float
    km_one_way: float
    quarry_id: int | None
    minutes: int
    overdue_days: int = 0
    meta: dict = field(default_factory=dict)

    @property
    def km(self) -> float:
        return round(2 * self.km_one_way, 1)

    @property
    def weight(self) -> int:
        return int(PENALTY_PER_MIN * (1 + OVERDUE_FACTOR * min(self.overdue_days, OVERDUE_CAP)))


@dataclass
class Result:
    algorithm: str
    routes: dict[int, list[Job]]          # самосвал → рейсы по порядку
    dropped: list[Job]
    solve_ms: int = 0

    def summary(self, trucks: int, shift_min: float, fuel_l100: float, fuel_price: float) -> dict:
        jobs = [j for r in self.routes.values() for j in r]
        shifts = [sum(j.minutes for j in r) for r in self.routes.values() if r]
        km = round(sum(j.km for j in jobs), 1)
        minutes = sum(j.minutes for j in jobs)
        fuel = km * fuel_l100 / 100
        return dict(algorithm=self.algorithm, trips=len(jobs), m3=round(sum(j.m3 for j in jobs), 1), km=km,
                    hours=round(minutes / 60, 1), utilization=round(100 * minutes / (trucks * shift_min), 1) if trucks else 0,
                    fuel_l=round(fuel), fuel_rub=round(fuel * fuel_price), dropped=len(self.dropped),
                    dropped_m3=round(sum(j.m3 for j in self.dropped), 1),
                    overdue_left=sum(1 for j in self.dropped if j.overdue_days > 0), solve_ms=self.solve_ms,
                    max_hours=round(max(shifts) / 60, 1) if shifts else 0, min_hours=round(min(shifts) / 60, 1) if shifts else 0)


def trip_minutes(km_one_way: float, params: dict) -> int:
    return int(math.ceil(2 * km_one_way / params["speed_kmh"] * 60 + params["load_min"] + params["unload_min"]))


def choose_quarry(point: tuple[float, float] | None, quarries: list, used: dict[int, int]) -> tuple[int | None, float | None]:
    """Карьер погрузки (формула 2.4): ближайший к клиенту среди карьеров с нужным видом песка;
    при равном расстоянии — карьер, где сегодня меньше погрузок (меньше очередь к экскаватору)."""
    best = None
    for q in quarries:
        if point is None or q.lat is None:
            d = None
        else:
            d = provider.distance_km((q.lat, q.lon), point)
        key = (round(d) if d is not None else 0, used.get(q.id, 0), q.id)
        if best is None or key < best[0]:
            best = (key, q.id, d)
    if best is None:
        return None, None
    used[best[1]] = used.get(best[1], 0) + 1
    return best[1], best[2]


def order_jobs(jobs: list[Job]) -> list[Job]:
    """Очередь диспетчера: сначала просроченные и с ранним сроком, затем по номеру заказа."""
    return sorted(jobs, key=lambda j: (-j.overdue_days, j.meta.get("desired") or date.min, j.order_id, j.key))


def baseline(jobs: list[Job], trucks: list[int], shift_min: float) -> Result:
    load = {t: 0 for t in trucks}
    routes: dict[int, list[Job]] = {t: [] for t in trucks}
    dropped = []
    for j in order_jobs(jobs):
        t = min(trucks, key=lambda x: (load[x], x))
        if load[t] + j.minutes > shift_min:
            dropped.append(j)
            continue
        load[t] += j.minutes
        routes[t].append(j)
    return Result("baseline", routes, dropped)


def optimize(jobs: list[Job], trucks: list[int], shift_min: float, time_limit_s: float = 5) -> Result:
    from ortools.constraint_solver import pywrapcp, routing_enums_pb2
    started = time.perf_counter()
    if not jobs:
        return Result("optimal", {t: [] for t in trucks}, [], 0)
    n = len(jobs)
    manager = pywrapcp.RoutingIndexManager(n + 1, len(trucks), 0)   # узел 0 — карьеры (начало и конец смены)
    model = pywrapcp.RoutingModel(manager)
    dur = [0] + [j.minutes for j in jobs]
    km = [0] + [int(round(j.km)) for j in jobs]

    def time_cb(i, k):          # время дуги = длительность рейса, в который въезжаем
        return dur[manager.IndexToNode(k)]

    def cost_cb(i, k):          # стоимость дуги = пробег рейса
        return km[manager.IndexToNode(k)]

    t_idx = model.RegisterTransitCallback(time_cb)
    c_idx = model.RegisterTransitCallback(cost_cb)
    model.SetArcCostEvaluatorOfAllVehicles(c_idx)
    model.AddDimension(t_idx, 0, int(shift_min), True, "time")
    model.GetDimensionOrDie("time").SetGlobalSpanCostCoefficient(SPAN_COEF)
    for node, j in enumerate(jobs, start=1):
        model.AddDisjunction([manager.NodeToIndex(node)], j.minutes * j.weight)

    params = pywrapcp.DefaultRoutingSearchParameters()
    params.first_solution_strategy = routing_enums_pb2.FirstSolutionStrategy.PATH_CHEAPEST_ARC
    params.local_search_metaheuristic = routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
    params.time_limit.FromMilliseconds(int(time_limit_s * 1000))
    sol = model.SolveWithParameters(params)
    if sol is None:
        return baseline(jobs, trucks, shift_min)
    routes: dict[int, list[Job]] = {}
    served = set()
    for v, truck in enumerate(trucks):
        idx, route = model.Start(v), []
        while not model.IsEnd(idx):
            node = manager.IndexToNode(idx)
            if node:
                route.append(jobs[node - 1])
                served.add(node - 1)
            idx = sol.Value(model.NextVar(idx))
        # просроченные — в начале смены, дальние — раньше ближних: водитель успевает вернуться засветло
        routes[truck] = sorted(route, key=lambda j: (-min(j.overdue_days, 1), -j.km))
    dropped = [j for i, j in enumerate(jobs) if i not in served]
    return Result("optimal", routes, dropped, int((time.perf_counter() - started) * 1000))
