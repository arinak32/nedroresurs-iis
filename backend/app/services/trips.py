"""Рейсы: план на дату, ручная правка, утверждение и отметки водителя (глава 2, рисунки 2.2 и 2.4).

План рассчитывается оптимизацией OR-Tools (services/routing.py). Одновременно считается базовый вариант —
заказы по очереди, рейс самосвалу с наименьшей загрузкой, как распределяет диспетчер вручную, —
и показатели обоих вариантов сохраняются в плане, чтобы эффект оптимизации был виден на каждом дне.
"""
import json
import math
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal

from fastapi import HTTPException
from sqlalchemy import Integer, cast, func, select
from sqlalchemy.orm import Session

from ..models import (DeliveryMethod, DocKind, Document, MovementKind, Order, OrderStatus, PlanStatus, Quarry,
                      RoutePlan, Trip, TripStatus, User, Vehicle, VehicleKind, VehicleStatus)
from . import documents, pricing, routing, settings_store, stock

SPEED_KMH = 45        # средняя скорость самосвала (по умолчанию; меняется в параметрах рейсов)
LOAD_UNLOAD_H = 0.5   # погрузка и выгрузка за рейс
SHIFT_H = 12          # продолжительность смены
WAIT_STEPS = (15, 30, 45, 60)   # варианты доп. времени на выгрузку, мин
WAIT_MAX = 180                  # не больше 3 часов ожидания на рейс
ACTIVE = (TripStatus.planned, TripStatus.en_route, TripStatus.delivered)


def trip_hours(distance_one_way_km: float) -> float:
    return 2 * distance_one_way_km / SPEED_KMH + LOAD_UNLOAD_H


def remaining_m3(db: Session, order: Order, exclude_plan_id: int | None = None) -> Decimal:
    """Объём заказа, ещё не распределённый по рейсам (доставленные считаются по факту)."""
    q = select(func.coalesce(func.sum(func.coalesce(Trip.actual_m3, Trip.planned_m3)), 0)).where(
        Trip.order_id == order.id, Trip.status.in_(ACTIVE))
    if exclude_plan_id is not None:
        q = q.where((Trip.plan_id != exclude_plan_id) | (Trip.plan_id.is_(None)))
    return Decimal(order.volume_m3) - Decimal(db.scalar(q))


def collect_jobs(db: Session, plan_date: date, params: dict) -> list[routing.Job]:
    """Рейсы, которые нужно выполнить: подтверждённые заказы с доставкой, срок которых наступил."""
    truck_cap = float(settings_store.get_all(db)["truck_capacity_m3"])
    orders = db.scalars(select(Order).where(Order.method == DeliveryMethod.delivery,
                                            Order.status.in_([OrderStatus.planning, OrderStatus.in_delivery]),
                                            (Order.desired_date.is_(None)) | (Order.desired_date <= plan_date))
                        .order_by(Order.desired_date.asc().nullslast(), Order.id)).all()
    quarries: dict[int, list[Quarry]] = {}
    used: dict[int, int] = {}
    jobs: list[routing.Job] = []
    for order in orders:
        rest = float(remaining_m3(db, order))
        if rest <= 0:
            continue
        site_id = stock.site_for_product(db, order.product_id).id
        if site_id not in quarries:
            quarries[site_id] = list(db.scalars(select(Quarry).where(Quarry.site_id == site_id, Quarry.is_active)
                                                .order_by(Quarry.id)))
        addr = order.address
        point = (addr.lat, addr.lon) if addr and addr.lat is not None else None
        overdue = (plan_date - order.desired_date).days if order.desired_date else 0
        for _ in range(math.ceil(rest / truck_cap - 1e-9)):
            vol = min(truck_cap, rest)
            qid, d = routing.choose_quarry(point, quarries[site_id], used)
            km = d if d is not None else float(order.distance_km or 0)
            jobs.append(routing.Job(key=len(jobs), order_id=order.id, product_id=order.product_id, m3=vol,
                                    km_one_way=km, quarry_id=qid, minutes=routing.trip_minutes(km, params),
                                    overdue_days=max(overdue, 0),
                                    meta=dict(desired=order.desired_date, number=order.number, client=order.client.name)))
            rest -= vol
    return jobs


def build_plan(db: Session, plan_date: date, algorithm: str = "optimal") -> tuple[RoutePlan, list[dict]]:
    """Рассчитать черновик плана на дату. Возвращает план и список рейсов, которые не поместились в смену."""
    if db.scalar(select(RoutePlan.id).where(RoutePlan.plan_date == plan_date, RoutePlan.status == PlanStatus.approved)):
        raise HTTPException(409, "План на эту дату уже утверждён")
    # старый черновик на ту же дату заменяется
    for old in db.scalars(select(RoutePlan).where(RoutePlan.plan_date == plan_date, RoutePlan.status == PlanStatus.draft)):
        for t in db.scalars(select(Trip).where(Trip.plan_id == old.id)):
            db.delete(t)
        db.flush()
        db.delete(old)
    db.flush()

    trucks = db.scalars(select(Vehicle).where(Vehicle.kind == VehicleKind.dump_truck, Vehicle.status == VehicleStatus.on_line,
                                              Vehicle.driver_id.is_not(None)).order_by(Vehicle.id)).all()
    if not trucks:
        raise HTTPException(409, "Нет самосвалов на линии с закреплённым водителем")
    params = settings_store.get_route_params(db)
    shift_min = params["shift_h"] * 60
    jobs = collect_jobs(db, plan_date, params)
    ids = [t.id for t in trucks]
    base = routing.baseline(jobs, ids, shift_min)
    # если базовый вариант вывозит всё, поиск нужен только для выравнивания смен — хватит секунды
    limit = params["time_limit_s"] if base.dropped else min(params["time_limit_s"], 1)
    best = routing.optimize(jobs, ids, shift_min, limit) if algorithm == "optimal" else base
    args = (len(ids), shift_min, params["fuel_l100"], params["fuel_price"])
    stats = dict(optimal=best.summary(*args) if algorithm == "optimal" else None, baseline=base.summary(*args),
                 params=params, distance=routing.provider.name, jobs=len(jobs), jobs_m3=round(sum(j.m3 for j in jobs), 1))

    plan = RoutePlan(plan_date=plan_date, status=PlanStatus.draft, algorithm=algorithm,
                     stats_json=json.dumps(stats, ensure_ascii=False, default=str))
    db.add(plan)
    db.flush()
    driver = {t.id: t.driver_id for t in trucks}
    total_km = Decimal(0)
    for truck_id, route in best.routes.items():
        for seq, j in enumerate(route, start=1):
            km = Decimal(str(j.km))
            db.add(Trip(plan_id=plan.id, order_id=j.order_id, vehicle_id=truck_id, driver_id=driver[truck_id],
                        quarry_id=j.quarry_id, seq=seq, planned_m3=Decimal(str(j.m3)), distance_km=km))
            total_km += km
    plan.total_km = total_km
    plan.baseline_km = Decimal(str(stats["baseline"]["km"]))
    db.flush()
    # не поместившееся в смену — по заказам, а не по рейсам
    unplanned: dict[int, dict] = {}
    for j in best.dropped:
        u = unplanned.setdefault(j.order_id, {"order_id": j.order_id, "order_number": j.meta["number"],
                                              "client_name": j.meta["client"], "volume_m3": 0.0, "trips": 0})
        u["volume_m3"] += j.m3
        u["trips"] += 1
    return plan, list(unplanned.values())


def move_trip(db: Session, plan: RoutePlan, trip: Trip, vehicle_id: int) -> Trip:
    # в утверждённом плане можно перенести только рейс, который ещё не начат (например, самосвал ушёл в ремонт)
    if plan.status != PlanStatus.draft and trip.status != TripStatus.planned:
        raise HTTPException(409, "Рейс уже начат — перенести его нельзя")
    truck = db.get(Vehicle, vehicle_id)
    if truck is None or truck.kind != VehicleKind.dump_truck or truck.status != VehicleStatus.on_line:
        raise HTTPException(422, "Самосвал недоступен для рейсов")
    last = db.scalar(select(func.coalesce(func.max(Trip.seq), 0)).where(Trip.plan_id == plan.id, Trip.vehicle_id == truck.id))
    trip.vehicle_id, trip.driver_id, trip.seq = truck.id, truck.driver_id, last + 1
    return trip


def approve(db: Session, plan: RoutePlan, user: User) -> RoutePlan:
    if plan.status != PlanStatus.draft:
        raise HTTPException(409, "План уже утверждён")
    plan.status, plan.approved_by = PlanStatus.approved, user.id
    return plan


# ── отметки водителя ──────────────────────────────────────────────

def _lock_own_trip(db: Session, trip_id: int, driver: User) -> Trip:
    trip = db.scalar(select(Trip).where(Trip.id == trip_id).with_for_update())
    if trip is None or trip.driver_id != driver.id:
        raise HTTPException(404, "Рейс не найден")
    plan = db.get(RoutePlan, trip.plan_id) if trip.plan_id else None
    if plan is None or plan.status != PlanStatus.approved:
        raise HTTPException(409, "План рейсов ещё не утверждён")
    return trip


def mark_loaded(db: Session, trip_id: int, driver: User, event_id: str | None) -> Trip:
    trip = _lock_own_trip(db, trip_id, driver)
    if trip.status == TripStatus.en_route and event_id and trip.client_event_id == event_id:
        return trip  # повтор той же отметки (плохая связь) — ничего не меняем
    if trip.status != TripStatus.planned:
        raise HTTPException(409, "Рейс уже отмечен")
    trip.status, trip.loaded_at, trip.client_event_id = TripStatus.en_route, datetime.now(timezone.utc), event_id
    order = db.scalar(select(Order).where(Order.id == trip.order_id).with_for_update())
    if order.status == OrderStatus.planning:
        order.status = OrderStatus.in_delivery
    return trip


def request_wait(db: Session, trip_id: int, driver: User, minutes: int, reason: str | None, event_id: str | None) -> Trip:
    """Водитель просит доп. время на выгрузку: клиент освобождает место, рейс не закрывается и не урезается."""
    trip = _lock_own_trip(db, trip_id, driver)
    if event_id and trip.wait_event_id == event_id:
        return trip  # повтор той же просьбы при плохой связи
    if trip.status != TripStatus.en_route:
        raise HTTPException(409, "Доп. время можно запросить только по рейсу в пути")
    if minutes not in WAIT_STEPS:
        raise HTTPException(422, "Доп. время: 15, 30, 45 или 60 минут")
    if trip.wait_minutes + minutes > WAIT_MAX:
        raise HTTPException(409, f"Ожидание по рейсу не может превышать {WAIT_MAX // 60} часа — сообщите менеджеру")
    now = datetime.now(timezone.utc)
    start = trip.waiting_until if trip.waiting_until and trip.waiting_until > now else now
    trip.waiting_until = start + timedelta(minutes=minutes)
    trip.wait_minutes += minutes
    trip.wait_reason = reason
    trip.wait_event_id = event_id
    return trip


def mark_delivered(db: Session, trip_id: int, driver: User, actual_m3: Decimal, event_id: str | None) -> tuple[Trip, list[Document]]:
    """Подтверждение доставки — одна транзакция: рейс, остаток, ТН и УПД, статус заказа (рисунок 2.4)."""
    trip = _lock_own_trip(db, trip_id, driver)
    if trip.status == TripStatus.delivered and event_id and trip.client_event_id == event_id:
        return trip, list(db.scalars(select(Document).where(Document.trip_id == trip.id)))
    if trip.status != TripStatus.en_route:
        raise HTTPException(409, "Рейс не в статусе «в пути»: сначала отметьте погрузку" if trip.status == TripStatus.planned
                            else "Рейс уже закрыт")
    if actual_m3 <= 0 or actual_m3 > trip.planned_m3:
        raise HTTPException(422, f"Фактический объём должен быть от 0 до {trip.planned_m3:.0f} м³")
    order = db.scalar(select(Order).where(Order.id == trip.order_id).with_for_update())
    quarry = db.get(Quarry, trip.quarry_id)
    site_id = quarry.site_id if quarry else stock.site_for_product(db, order.product_id).id

    trip.status, trip.actual_m3, trip.delivered_at, trip.client_event_id = (
        TripStatus.delivered, actual_m3, datetime.now(timezone.utc), event_id)
    stock.add_movement(db, site_id, MovementKind.shipment, -actual_m3, trip_id=trip.id, order_id=order.id,
                       comment=f"Рейс по заказу {order.number}")
    if trip.vehicle_id and trip.distance_km:   # пробег самосвала ведётся автоматически
        truck = db.get(Vehicle, trip.vehicle_id)
        truck.odometer_km += int(round(float(trip.distance_km)))
    unit = Decimal(order.price_m3) + Decimal(order.delivery_m3)
    amount = (unit * actual_m3).quantize(Decimal("0.01"), ROUND_HALF_UP)
    vat = pricing.vat_included(amount, Decimal(order.vat_rate))
    docs = []
    for kind in (DocKind.waybill, DocKind.upd):
        doc = Document(kind=kind, number=documents.next_number(db, kind), doc_date=date.today(), order_id=order.id, trip_id=trip.id,
                       volume_m3=actual_m3, amount=amount, vat=vat, paid_amount=Decimal(0))
        db.add(doc)
        db.flush()
        docs.append(doc)
    delivered = Decimal(db.scalar(select(func.coalesce(func.sum(Trip.actual_m3), 0)).where(
        Trip.order_id == order.id, Trip.status == TripStatus.delivered)))
    open_trips = db.scalar(select(func.count()).where(Trip.order_id == order.id,
                                                      Trip.status.in_([TripStatus.planned, TripStatus.en_route])))
    if delivered >= order.volume_m3 or (open_trips == 0 and remaining_m3(db, order) <= 0):
        order.status = OrderStatus.shipped
    return trip, docs
