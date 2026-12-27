"""Сравнение алгоритмов планирования рейсов на истории предприятия (раздел 3.12 главы 3).

День за днём воспроизводится поток заказов с доставкой: заказ попадает в очередь, когда наступил
желаемый срок и он оплачен (по договору — сразу). Каждый день доступные самосвалы (кроме стоящих
на ТО и в ремонте) в те же рабочие дни, что и в истории, получают план,
рассчитанный базовым способом или оптимизацией. Остальные условия одинаковые, поэтому разница
показателей — эффект алгоритма.

    python -m app.routing_eval --start 2026-06-01 --end 2026-08-31
"""
import argparse
import math
from collections import defaultdict
from datetime import date, timedelta

from sqlalchemy import Date, cast, func, select

from .db import SessionLocal
from .models import DeliveryMethod, DocKind, Document, MaintenanceRecord, Order, OrderStatus, Vehicle, VehicleKind
from .services import routing, settings_store

WARMUP_DAYS = 30
REFUSE_BACKLOG = 120       # при такой очереди генератор истории отказывал новым клиентам в доставке


def load(db, start: date, end: date, extra: float = 0.0):
    first = start - timedelta(days=WARMUP_DAYS)
    paid = dict(db.execute(select(Document.order_id, func.min(Document.paid_at)).where(
        Document.kind == DocKind.invoice, Document.paid_at.is_not(None)).group_by(Document.order_id)).all())
    orders = db.scalars(select(Order).where(Order.method == DeliveryMethod.delivery, Order.status != OrderStatus.cancelled,
                                            Order.desired_date.between(first, end))).all()
    arrivals = defaultdict(list)
    for o in orders:
        ready = o.desired_date if o.contract_id else (max(o.desired_date, paid[o.id]) if o.id in paid else None)
        if ready is None or ready > end:
            continue
        arrivals[ready].append(o)
    if extra:   # дополнительный спрос: повтор случайной доли заказов (оценка запаса провозной способности)
        import random
        rnd = random.Random(7)
        for d in list(arrivals):
            arrivals[d] += [o for o in arrivals[d] if rnd.random() < extra]
    trucks = [v.id for v in db.scalars(select(Vehicle).where(Vehicle.kind == VehicleKind.dump_truck).order_by(Vehicle.id))]
    down = defaultdict(set)
    for m in db.scalars(select(MaintenanceRecord)):
        d0 = m.started_at.date()
        d1 = m.finished_at.date() if m.finished_at else (m.planned_end or d0)
        while d0 <= d1:
            down[d0].add(m.vehicle_id)
            d0 += timedelta(days=1)
    from .models import RoutePlan
    workdays = set(db.scalars(select(RoutePlan.plan_date).where(RoutePlan.plan_date.between(first, end))))
    return first, arrivals, trucks, down, workdays


def simulate(algorithm: str, start: date, end: date, data, params: dict, time_limit: float):
    first, arrivals, trucks, down, workdays = data
    shift = params["shift_h"] * 60
    queue: list[routing.Job] = []
    key = 0
    st = defaultdict(float)
    delays, backlog = [], []
    day = first
    while day <= end:
        for o in arrivals.get(day, []):
            rest = float(o.volume_m3)
            km = float(o.distance_km or 0)
            while rest > 0:
                m3 = min(30.0, rest)
                queue.append(routing.Job(key=key, order_id=o.id, product_id=o.product_id, m3=m3, km_one_way=km, quarry_id=None,
                                         minutes=routing.trip_minutes(km, params), meta=dict(desired=o.desired_date, ready=day)))
                key += 1
                rest -= m3
        free = [t for t in trucks if t not in down[day]]
        if day.month == 4 and 10 <= day.day <= 16:      # половодье — как в истории
            free = free[:2]
        if day not in workdays:     # рабочие дни — те же, что в истории, для обоих алгоритмов
            free = []
        if free and queue:
            for j in queue:
                j.overdue_days = max((day - j.meta["desired"]).days, 0)
            base = routing.baseline(queue, free, shift)
            res = base if algorithm == "baseline" or not base.dropped else routing.optimize(queue, free, shift, time_limit)
            done = [j for r in res.routes.values() for j in r]
            if day >= start:
                st["trips"] += len(done)
                st["m3"] += sum(j.m3 for j in done)
                st["km"] += sum(j.km for j in done)
                st["truck_days"] += len(free)
                st["minutes"] += sum(j.minutes for j in done)
                delays += [(day - j.meta["ready"]).days for j in done]
            ids = {j.key for j in done}
            queue = [j for j in queue if j.key not in ids]
        if day >= start:
            backlog.append(len(queue))
        day += timedelta(days=1)
    fuel = st["km"] * params["fuel_l100"] / 100
    return dict(algorithm=algorithm, trips=int(st["trips"]), m3=round(st["m3"]), km=round(st["km"]),
                km_per_m3=round(st["km"] / st["m3"], 2) if st["m3"] else 0,
                utilization=round(100 * st["minutes"] / (st["truck_days"] * shift), 1) if st["truck_days"] else 0,
                fuel_l=round(fuel), fuel_rub=round(fuel * params["fuel_price"]),
                avg_delay=round(sum(delays) / len(delays), 2) if delays else 0,
                on_time=round(100 * sum(1 for d in delays if d == 0) / len(delays), 1) if delays else 0,
                late_2plus=round(100 * sum(1 for d in delays if d >= 2) / len(delays), 1) if delays else 0,
                backlog_avg=round(sum(backlog) / len(backlog), 1), backlog_max=max(backlog),
                backlog_end=backlog[-1], refuse_days=sum(1 for b in backlog if b > REFUSE_BACKLOG))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", type=date.fromisoformat, default=date(2026, 6, 1))
    ap.add_argument("--end", type=date.fromisoformat, default=date(2026, 8, 31))
    ap.add_argument("--time-limit", type=float, default=2.0)
    ap.add_argument("--extra-demand", type=float, default=0.0, help="доля дополнительного спроса, например 0.05")
    a = ap.parse_args()
    with SessionLocal() as db:
        params = settings_store.get_route_params(db)
        data = load(db, a.start, a.end, a.extra_demand)
    rows = [simulate(alg, a.start, a.end, data, params, a.time_limit) for alg in ("baseline", "optimal")]
    for k in rows[0]:
        print(f"{k:12} {rows[0][k]!s:>12} {rows[1][k]!s:>12}")


if __name__ == "__main__":
    main()
