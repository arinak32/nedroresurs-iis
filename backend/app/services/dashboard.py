"""Показатели для панели «Обзор»: рейсы за день, крупный заказ, площадки, продажи, добыча, техника,
а также список событий, требующих внимания (ожидание выгрузки, ремонт, сроки договоров, лицензий и оплат)."""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import Date, case, cast, func, select
from sqlalchemy.orm import Session

from ..config import settings
from ..models import (Client, ClientAddress, Contract, DeliveryMethod, DocKind, Document, Forecast, ForecastValue,
                      License, MaintenanceRecord, MovementKind, Order, OrderStatus, PlanStatus, Product,
                      ProductionRecord, RoutePlan, StockMovement, StorageSite, Trip, TripStatus, Vehicle, VehicleKind,
                      VehicleStatus)
from . import contracts, fleet, settings_store, stock

MONTHS = ["Янв", "Фев", "Мар", "Апр", "Май", "Июн", "Июл", "Авг", "Сен", "Окт", "Ноя", "Дек"]
ACTIVE = (OrderStatus.awaiting_payment, OrderStatus.planning, OrderStatus.in_delivery)
KIND_RU = {VehicleKind.dump_truck: "Самосвалы", VehicleKind.excavator: "Экскаваторы", VehicleKind.loader: "Погрузчики"}


def _f(x) -> float:
    return float(x or 0)


def today_plan(db: Session, day: date) -> RoutePlan | None:
    return db.scalar(select(RoutePlan).where(RoutePlan.plan_date == day).order_by(RoutePlan.id.desc()))


def shipped_on(db: Session, day: date) -> float:
    """Отгружено за день, м³: доставленные рейсы и самовывоз (движения «отгрузка»)."""
    v = db.scalar(select(func.coalesce(func.sum(-StockMovement.volume_m3), 0)).where(
        StockMovement.kind == MovementKind.shipment, cast(StockMovement.created_at, Date) == day))
    return _f(v)


def today_summary(db: Session, day: date) -> dict:
    """Сводка дня: рейсы по статусам, процент выполнения, пробег, среднее время рейса."""
    plan = today_plan(db, day)
    trips = list(db.scalars(select(Trip).where(Trip.plan_id == plan.id, Trip.status != TripStatus.cancelled))) if plan else []
    now = datetime.now(timezone.utc)
    done = [t for t in trips if t.status == TripStatus.delivered]
    durations = [(t.delivered_at - t.loaded_at).total_seconds() / 60 for t in done if t.loaded_at and t.delivered_at]
    return {
        "plan_status": plan.status.value if plan else None,
        "trips_total": len(trips),
        "planned": sum(t.status == TripStatus.planned for t in trips),
        "en_route": sum(t.status == TripStatus.en_route for t in trips),
        "delivered": len(done),
        "waiting": sum(bool(t.waiting_until and t.waiting_until > now and t.status == TripStatus.en_route) for t in trips),
        "done_pct": round(len(done) / len(trips) * 100) if trips else 0,
        "km": round(sum(_f(t.distance_km) for t in done)),
        "avg_trip_min": round(sum(durations) / len(durations)) if durations else None,
        "shipped_m3": shipped_on(db, day),
    }


def order_shipped(db: Session, order: Order) -> float:
    by_trips = db.scalar(select(func.coalesce(func.sum(Trip.actual_m3), 0)).where(
        Trip.order_id == order.id, Trip.status == TripStatus.delivered))
    if order.method == DeliveryMethod.pickup:
        by_trips = db.scalar(select(func.coalesce(func.sum(-StockMovement.volume_m3), 0)).where(
            StockMovement.order_id == order.id, StockMovement.kind == MovementKind.shipment))
    return _f(by_trips)


def big_order(db: Session) -> dict | None:
    """Самый крупный заказ в работе — по сумме."""
    o = db.scalar(select(Order).where(Order.status.in_(ACTIVE)).order_by(Order.amount.desc(), Order.id))
    if o is None:
        return None
    client = db.get(Client, o.client_id)
    addr = db.get(ClientAddress, o.address_id) if o.address_id else None
    contract = db.get(Contract, o.contract_id) if o.contract_id else None
    paid = db.scalar(select(func.coalesce(func.sum(Document.paid_amount), 0)).where(
        Document.order_id == o.id, Document.kind != DocKind.waybill))
    trips_left = db.scalar(select(func.count()).where(Trip.order_id == o.id, Trip.status.in_((TripStatus.planned, TripStatus.en_route))))
    shipped = order_shipped(db, o)
    return {
        "id": o.id, "number": o.number, "client_name": client.name, "product_name": db.get(Product, o.product_id).name,
        "volume_m3": _f(o.volume_m3), "shipped_m3": shipped, "shipped_pct": round(shipped / _f(o.volume_m3) * 100) if o.volume_m3 else 0,
        "contract_number": contract.number if contract else None, "contract_volume": _f(contract.volume_m3) if contract else None,
        "procurement_no": o.procurement_no or (contract.procurement_no if contract else None),
        "address": addr.address if addr else None, "distance_km": _f(o.distance_km) if o.distance_km else None,
        "desired_date": o.desired_date, "status": o.status.value, "trips_left": trips_left,
        "amount": _f(o.amount), "paid_pct": round(_f(paid) / _f(o.amount) * 100) if o.amount else 0,
    }


def sites(db: Session, day: date) -> dict:
    out = []
    for s in db.scalars(select(StorageSite).order_by(StorageSite.id)):
        v = stock.site_volume(db, s.id)
        out.append({"name": s.name, "product_name": db.get(Product, s.product_id).name, "volume_m3": _f(v),
                    "capacity_m3": _f(s.capacity_m3), "fill_pct": round(_f(v) / _f(s.capacity_m3) * 100)})
    produced = db.scalar(select(func.coalesce(func.sum(ProductionRecord.volume_m3), 0)).where(ProductionRecord.shift_date == day))
    return {"sites": out, "produced_today": _f(produced)}


def month_start(d: date, shift: int = 0) -> date:
    m = d.year * 12 + d.month - 1 + shift
    return date(m // 12, m % 12 + 1, 1)


def sales(db: Session, day: date, months: int = 12) -> list[dict]:
    """Отгрузки по месяцам, м³ — последние 12 месяцев, включая текущий."""
    start = month_start(day, -(months - 1))
    m = func.date_trunc("month", StockMovement.created_at)
    rows = dict(db.execute(select(cast(m, Date), func.sum(-StockMovement.volume_m3)).where(
        StockMovement.kind == MovementKind.shipment, StockMovement.created_at >= start).group_by(m)).all())
    out = []
    for i in range(months):
        ms = month_start(start, i)
        out.append({"month": ms, "label": MONTHS[ms.month - 1], "volume_m3": _f(rows.get(ms)),
                    "partial": ms == month_start(day)})   # текущий месяц ещё не закончился
    return out


def forecast(db: Session, day: date) -> dict | None:
    """Утверждённый прогноз на следующий месяц — сумма по видам песка (последний утверждённый по каждому)."""
    latest = []
    for pid in db.scalars(select(Product.id)):
        fc = db.scalar(select(Forecast).where(Forecast.product_id == pid, Forecast.approved_by.is_not(None))
                       .order_by(Forecast.id.desc()))
        if fc:
            latest.append(fc)
    if not latest:
        return None
    nxt = month_start(day, 1)
    by_month: dict[date, list[float]] = {}
    for fc in latest:
        for v in fc.values:
            if v.month >= month_start(day):
                acc = by_month.setdefault(v.month, [0.0, 0.0])
                acc[0] += _f(v.value_m3)
                acc[1] += _f(v.plan_m3 if v.plan_m3 is not None else v.value_m3)
    if nxt not in by_month:
        return None
    models = sorted({fc.model_name for fc in latest})
    from .forecast import MODEL_RU
    mape = sum(_f(fc.mape) for fc in latest) / len(latest)
    return {"month": nxt, "plan_m3": round(by_month[nxt][1]), "value_m3": round(by_month[nxt][0]),
            "model": " / ".join(MODEL_RU.get(m, m) for m in models), "mape": round(mape, 1),
            "values": [{"month": m, "label": MONTHS[m.month - 1], "value_m3": round(v[0])} for m, v in sorted(by_month.items())]}


def orders_month(db: Session, day: date) -> dict:
    """Заказы текущего месяца по группам статусов."""
    group = case((Order.status.in_((OrderStatus.shipped, OrderStatus.done)), "done"),
                 (Order.status.in_(ACTIVE), "in_work"), (Order.status == OrderStatus.new, "new"), else_="cancelled")
    rows = dict(db.execute(select(group, func.count()).where(Order.created_at >= month_start(day)).group_by(group)).all())
    total = sum(rows.values())
    return {"total": total, "groups": [{"key": k, "count": rows.get(k, 0), "pct": round(rows.get(k, 0) / total * 100) if total else 0}
                                       for k in ("done", "in_work", "new", "cancelled")]}


def production_week(db: Session, day: date) -> dict:
    """Добыча за последние 7 дней и изменение к предыдущей неделе."""
    start = day - timedelta(days=6)
    rows = dict(db.execute(select(ProductionRecord.shift_date, func.sum(ProductionRecord.volume_m3))
                           .where(ProductionRecord.shift_date.between(start, day)).group_by(ProductionRecord.shift_date)).all())
    prev = _f(db.scalar(select(func.coalesce(func.sum(ProductionRecord.volume_m3), 0))
                        .where(ProductionRecord.shift_date.between(start - timedelta(days=7), start - timedelta(days=1)))))
    days = [{"date": start + timedelta(days=i), "volume_m3": _f(rows.get(start + timedelta(days=i)))} for i in range(7)]
    total = sum(d["volume_m3"] for d in days)
    return {"days": days, "total": total, "change_pct": round((total - prev) / prev * 100) if prev else None}


def fleet_summary(db: Session) -> dict:
    vs = list(db.scalars(select(Vehicle).order_by(Vehicle.id)))
    kinds = []
    for k, label in KIND_RU.items():
        g = [v for v in vs if v.kind == k]
        if g:
            kinds.append({"kind": k.value, "label": label, "total": len(g), "working": sum(v.status == VehicleStatus.on_line for v in g)})
    off = []
    for v in vs:
        if v.status != VehicleStatus.on_line:
            rec = fleet.open_record(db, v)
            off.append({"id": v.id, "name": v.name, "status": v.status.value, "until": rec.planned_end if rec else None})
    return {"kinds": kinds, "off": off}


def hhmm(dt: datetime) -> str:
    return dt.astimezone(ZoneInfo(settings.timezone)).strftime("%H:%M")


def attention(db: Session, day: date) -> list[dict]:
    """События, требующие реакции: err — срочно, warn — скоро."""
    items: list[dict] = []

    def add(level: str, title: str, text: str, link: str):
        items.append({"level": level, "title": title, "text": text, "link": link})

    now = datetime.now(timezone.utc)
    plan = today_plan(db, day)
    if plan:
        active = Trip.status.in_((TripStatus.planned, TripStatus.en_route))
        waiting = (select(Trip, Client).join(Order, Order.id == Trip.order_id)
                   .join(Client, Client.id == Order.client_id)
                   .where(Trip.plan_id == plan.id, Trip.status == TripStatus.en_route,
                          Trip.waiting_until > now))
        for t, c in db.execute(waiting):
            reason = f" — {t.wait_reason}" if t.wait_reason else ""
            add("warn", "Ожидание выгрузки",
                f"Рейс №{t.seq}, {c.name}: до {hhmm(t.waiting_until)}{reason}", "/trips")
        heavy = (select(Trip, ClientAddress).join(Order, Order.id == Trip.order_id)
                 .join(ClientAddress, ClientAddress.id == Order.address_id)
                 .where(Trip.plan_id == plan.id, active, ClientAddress.heavy_restricted))
        for t, a in db.execute(heavy):
            add("warn", "Ограничение массы",
                f"Рейс №{t.seq} на {a.address}: нужен объезд", "/trips")
        blocked = fleet.blocked_trips(db, plan)
        if blocked:
            add("err", "Рейсы на машине в ремонте",
                f"Перенесите рейсы: {len(blocked)}", "/trips")
    for v in db.scalars(select(Vehicle).order_by(Vehicle.id)):
        unit = "км" if v.kind == VehicleKind.dump_truck else "моточасов"
        left = fleet.service_left(v)
        if v.status != VehicleStatus.on_line:
            rec = fleet.open_record(db, v)
            until = f" до {rec.planned_end:%d.%m}" if rec and rec.planned_end else ""
            title = "Ремонт" if v.status == VehicleStatus.repair else "ТО"
            add("warn", title, f"{v.name}{until}", "/fleet")
        elif left < 0:
            add("err", "ТО просрочено", f"{v.name}: на {-left} {unit}", "/fleet")
        elif left < v.service_interval * fleet.SOON_SHARE:
            add("warn", "Скоро ТО", f"{v.name}: через {left} {unit}", "/fleet")
    open_contracts = (select(Contract, Client).join(Client, Client.id == Contract.client_id)
                      .where(Contract.date_to >= day))
    for c, cl in db.execute(open_contracts):
        shipped = contracts.shipped_m3(db, c.id)
        if contracts.status(c, shipped, day) == "expiring":
            who, rest = f"№ {c.number}, {cl.name}", int(c.volume_m3 - shipped)
            add("warn", "Договор истекает",
                f"{who}: до {c.date_to:%d.%m}, осталось {rest} м³", "/contracts")
    for lic in db.scalars(select(License)):
        for ob in lic.obligations:
            ost, odays = contracts.obligation_status(ob, day)
            if ost == "overdue":
                add("err", "Обязательство по лицензии", f"{lic.number}: {ob.title.lower()}", "/contracts")
            elif ost == "soon":
                add("warn", "Срок по лицензии", f"{lic.number}: через {odays} дн. — {ob.title.lower()}", "/contracts")
        st, days = contracts.license_status(lic, day)
        if st == "expired":
            add("err", "Лицензия на недра", f"{lic.number}: срок истёк", "/contracts")
        elif st == "warn":
            add("warn", "Лицензия на недра", f"{lic.number}: осталось {days} дн.", "/contracts")
    due = int(settings_store.get_company(db)["invoice_due_days"] or 3)
    overdue = db.execute(select(func.count(), func.sum(Document.amount - Document.paid_amount)).where(
        Document.kind == DocKind.invoice, Document.paid_amount < Document.amount,
        Document.doc_date < day - timedelta(days=due))).one()
    if overdue[0]:
        debt = f"{int(overdue[1]):,}".replace(",", " ")
        add("err", "Просроченные счета", f"Не оплачено в срок: {overdue[0]} на {debt} ₽", "/documents")
    items.sort(key=lambda x: x["level"] != "err")
    return items


def next_day(db: Session, day: date) -> dict:
    """Подсказка «спланировать рейсы на завтра»."""
    tomorrow = day + timedelta(days=1)
    orders = db.scalar(select(func.count()).where(Order.status.in_((OrderStatus.planning, OrderStatus.in_delivery)),
                                                   Order.method == DeliveryMethod.delivery))
    trucks = db.scalar(select(func.count()).where(Vehicle.kind == VehicleKind.dump_truck, Vehicle.status == VehicleStatus.on_line))
    plan = today_plan(db, tomorrow)
    return {"date": tomorrow, "orders": orders, "trucks": trucks, "plan_status": plan.status.value if plan else None}


def badges(db: Session) -> dict:
    """Числа на пунктах меню: новые заказы, техника, требующая внимания."""
    new_orders = db.scalar(select(func.count()).where(Order.status == OrderStatus.new))
    vs = list(db.scalars(select(Vehicle)))
    fleet_n = sum(v.status != VehicleStatus.on_line or fleet.service_left(v) < 0 for v in vs)
    return {"orders": new_orders, "fleet": fleet_n}


def build(db: Session, day: date | None = None) -> dict:
    day = day or date.today()
    return {"date": day, "today": today_summary(db, day), "attention": attention(db, day), "big_order": big_order(db),
            "stock": sites(db, day), "sales": sales(db, day), "forecast": forecast(db, day),
            "orders_month": orders_month(db, day), "production_week": production_week(db, day),
            "fleet": fleet_summary(db), "next_day": next_day(db, day)}
