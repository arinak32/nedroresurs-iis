"""Генерация истории работы предприятия для демонстрации и обучения моделей прогноза.

Учётные таблицы предприятия утеряны, поэтому история продаж моделируется по сведениям, полученным
от предприятия (глава 1): в среднем около 45 000 м³ песка в месяц, пик летом, остановка добычи
в сильные морозы, 7–10 дней бездорожья в половодье, дорожные организации получают песок по договорам
с доставкой, заводы ЖБИ вывозят его своим транспортом, частным клиентам песок привозят по счёту.

Генератор создаёт связанные записи так же, как их создаёт работающая система: клиентов и договоры,
заказы, счета и их оплату, планы и рейсы самосвалов, транспортные накладные и УПД, сменную добычу
по карьерам, движения остатков по площадкам и записи о ТО и ремонтах.

Запуск (только на пустой демонстрационной базе):
    python -m app.generate_history [--years 3] [--seed 2026]
"""
import argparse
import math
import random
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import delete, func, insert, select, text

from .config import settings
from .db import SessionLocal
from .models import (Client, ClientAddress, ClientType, Contract, DeliveryMethod, DocKind, Document,
                     MaintenanceRecord, MovementKind, Order, OrderSource, OrderStatus, PlanStatus, Product,
                     ProductionRecord, Quarry, Role, RoutePlan, StockMovement, StorageSite, Trip, TripStatus, User,
                     Vehicle, VehicleKind)
from .services import pricing
from .services.distance import provider
from .services.trips import LOAD_UNLOAD_H, SHIFT_H, SPEED_KMH

TZ = ZoneInfo(settings.timezone)
CENT = Decimal("0.01")

# ── параметры модели спроса (по сведениям предприятия)
MONTHLY_M3 = 51000                      # средний спрос в месяц, м³ (продажи ≈ 45 000 с учётом отказов)
SEASON = [0.38, 0.42, 0.72, 0.80, 1.12, 1.32, 1.42, 1.42, 1.25, 1.05, 0.70, 0.40]  # янв … дек
SEASON = [s * 12 / sum(SEASON) for s in SEASON]
GROWTH = 0.06                           # рост продаж за год
WEEKDAY = [1.08, 1.08, 1.08, 1.08, 1.04, 0.55, 0.09]
NOISE = 0.30                            # дневной разброс (логнормальный)
SAND_PRICE = {2023: 260, 2024: 260, 2025: 280, 2026: 300}  # руб./м³ с НДС
STEP_KM, STEP_PRICE = Decimal(20), Decimal(200)
TRUCK_M3 = Decimal(30)
BACKLOG_SUNDAY = 60       # при очереди больше 60 рейсов самосвалы работают и в воскресенье
BACKLOG_REFUSE = 120      # при очереди больше ~3 дней работы новые заказы с доставкой не принимаются
MAX_SITE_PER_DAY = 1500                 # добыча площадки (двух карьеров) за смену, м³
STOCK_TARGET = [9000, 6000, 9000, 14000, 20000, 24000, 25000, 24000, 22000, 19000, 15000, 12000]

# сегменты клиентов: доля объёма, способ получения, размеры заказов, доля песка «Мелкий»
SEGMENTS = {
    "road": dict(share=0.27, method=DeliveryMethod.delivery, sizes=list(range(150, 931, 30)), fine=0.75),
    "construction": dict(share=0.08, method=DeliveryMethod.delivery, sizes=list(range(60, 241, 30)), fine=0.5),
    "private": dict(share=0.04, method=DeliveryMethod.delivery, sizes=[30, 30, 30, 60, 60, 90], fine=0.6),
    "concrete": dict(share=0.48, method=DeliveryMethod.pickup, sizes=list(range(40, 301, 10)), fine=0.3),
    "construction_pickup": dict(share=0.13, method=DeliveryMethod.pickup, sizes=list(range(20, 121, 10)), fine=0.5),
}
SEGMENT_CLIENTS = {"construction_pickup": "construction"}

# населённые пункты в радиусе доставки (координаты приблизительные), True — дорога с ограничением массы
PLACES = {
    "Брянск": (53.243, 34.364, False), "Сельцо": (53.374, 34.102, False), "Дятьково": (53.596, 34.339, True),
    "Выгоничи": (53.090, 34.070, True), "Карачев": (53.123, 34.973, False), "Жуковка": (53.534, 33.733, False),
    "Почеп": (52.929, 33.454, False), "Трубчевск": (52.580, 33.765, False), "Комаричи": (52.418, 34.787, False),
    "Навля": (52.828, 34.506, False), "Фокино": (53.457, 34.418, False), "Белые Берега": (53.222, 34.687, False),
    "Глинищево": (53.322, 34.177, False), "Локоть": (52.565, 34.566, False), "Стяжное": (53.110, 34.420, False),
}
STREETS = ["ул. Промышленная", "ул. Строителей", "ул. Заводская", "ул. Дорожная", "ул. Полевая", "ул. Луговая",
           "ул. Лесная", "ул. Садовая", "ул. Новая", "ул. Объездная", "ул. Механизаторов", "ул. Школьная"]

# вымышленные клиенты: название, вид, сегмент, населённые пункты объектов
CLIENTS = [
    ("ООО «Магистраль-Дорстрой»", ClientType.road, "road", ["Брянск", "Почеп"]),
    ("АО «Дорожное управление №3»", ClientType.road, "road", ["Карачев", "Навля"]),
    ("ООО «ТрассаСервис»", ClientType.road, "road", ["Жуковка", "Дятьково"]),
    ("ООО «Мостострой-Регион»", ClientType.road, "road", ["Комаричи", "Локоть"]),
    ("ООО «Дорремстрой-Запад»", ClientType.road, "road", ["Трубчевск"]),
    ("ООО «Бетонный узел Северный»", ClientType.concrete, "concrete", ["Брянск"]),
    ("ООО «Завод ЖБК Прогресс»", ClientType.concrete, "concrete", ["Сельцо"]),
    ("ООО «Стройбетон-Фокино»", ClientType.concrete, "concrete", ["Фокино"]),
    ("АО «Комбинат стройдеталей»", ClientType.concrete, "concrete", ["Брянск"]),
    ("ООО «БетонМикс»", ClientType.concrete, "concrete", ["Белые Берега"]),
    ("ООО «Новострой»", ClientType.construction, "construction", ["Брянск", "Глинищево"]),
    ("ООО «СК Горизонт»", ClientType.construction, "construction", ["Брянск"]),
    ("ООО «Монолит-Строй»", ClientType.construction, "construction", ["Сельцо", "Брянск"]),
    ("ООО «ДомСтрой Плюс»", ClientType.construction, "construction", ["Карачев"]),
    ("ООО «РемСтройГрупп»", ClientType.construction, "construction", ["Брянск"]),
    ("ООО «Фундамент-Сервис»", ClientType.construction, "construction", ["Навля"]),
    ("ООО «Ландшафт-Проект»", ClientType.construction, "construction", ["Стяжное"]),
    ("ИП Белоусов Д. А.", ClientType.private, "private", ["Глинищево"]),
    ("ИП Ермакова Т. В.", ClientType.private, "private", ["Брянск"]),
    ("Кузнецов П. И.", ClientType.private, "private", ["Белые Берега"]),
    ("Орлова Н. С.", ClientType.private, "private", ["Стяжное"]),
    ("Тихонов В. В.", ClientType.private, "private", ["Сельцо"]),
    ("Фомин А. Г.", ClientType.private, "private", ["Выгоничи"]),
    ("ИП Лазарев К. О.", ClientType.private, "private", ["Карачев"]),
]
DEMO_SEGMENT = {ClientType.road: "road", ClientType.concrete: "concrete", ClientType.construction: "construction",
                ClientType.private: "private"}
WAIT_REASONS = ["Клиент освобождает место", "Очередь на разгрузку", "Нет ответственного на объекте"]


def money(x) -> Decimal:
    return Decimal(x).quantize(CENT, ROUND_HALF_UP)


def at(day: date, hours: float) -> datetime:
    """Момент времени в часовом поясе предприятия: день + часы от полуночи."""
    return datetime.combine(day, time(0), TZ) + timedelta(hours=hours)


class Ids:
    """Явная выдача идентификаторов: записи вставляются пакетами, ссылки между ними известны заранее."""

    def __init__(self, db, models):
        self.next = {m: (db.scalar(select(func.max(m.id))) or 0) + 1 for m in models}

    def __call__(self, model) -> int:
        i = self.next[model]
        self.next[model] = i + 1
        return i


class Weather:
    """Морозы (добыча стоит, продажи падают) и половодье (бездорожье 7–10 дней)."""

    def __init__(self, rnd: random.Random, start: date, end: date):
        self.frost, self.flood = set(), set()
        d = start
        while d <= end:
            if d.month in (12, 1, 2) and rnd.random() < 0.05:
                for k in range(rnd.randint(2, 6)):
                    self.frost.add(d + timedelta(days=k))
                d += timedelta(days=7)
            d += timedelta(days=1)
        for y in range(start.year, end.year + 1):
            first = date(y, 3, 25) + timedelta(days=rnd.randint(0, 20))
            for k in range(rnd.randint(7, 10)):
                self.flood.add(first + timedelta(days=k))


def generate(db, years: int = 3, seed: int = 2026, end: date | None = None) -> dict:
    rnd = random.Random(seed)
    end = end or date.today() - timedelta(days=1)
    # история начинается с первого числа месяца, следующего за «годы назад»: целые месяцы для прогноза
    start = date(end.year - years + (end.month == 12), end.month % 12 + 1, 1)
    if db.scalar(select(func.count()).select_from(Order)):
        raise SystemExit("В базе уже есть заказы — генератор запускается только на пустой демонстрационной базе.")

    ids = Ids(db, [Client, ClientAddress, Contract, Order, RoutePlan, ProductionRecord, Trip, Document,
                   StockMovement, MaintenanceRecord])
    rows = defaultdict(list)
    manager = db.scalar(select(User.id).where(User.role == Role.manager).order_by(User.id))
    mechanic = db.scalar(select(User.id).where(User.role == Role.mechanic).order_by(User.id))
    products = {p.name: p for p in db.scalars(select(Product))}
    fine, very = products["Мелкий"], products["Очень мелкий"]
    sites = {s.product_id: s for s in db.scalars(select(StorageSite))}
    quarries = defaultdict(list)
    for q in db.scalars(select(Quarry).order_by(Quarry.id)):
        quarries[q.site_id].append(q)
    trucks = list(db.scalars(select(Vehicle).where(Vehicle.kind == VehicleKind.dump_truck).order_by(Vehicle.id)))
    base = (settings.base_lat, settings.base_lon)

    # ── клиенты: демонстрационные из начальных данных + вымышленные
    clients = []  # dict(id, name, segment, weight, addresses=[(id, dist, heavy)])
    for c in db.scalars(select(Client).order_by(Client.id)):
        clients.append(dict(id=c.id, name=c.name, segment=DEMO_SEGMENT.get(c.client_type, "construction"), weight=1.6,
                            addresses=[(a.id, float(a.distance_km), a.heavy_restricted) for a in c.addresses]))
    for n, (name, kind, segment, places) in enumerate(CLIENTS):
        cid = ids(Client)
        inn = f"32{rnd.randint(10_000_000, 99_999_999)}" if not name.startswith(("ИП", "Кузнецов", "Орлова", "Тихонов", "Фомин")) \
            else f"32{rnd.randint(1_000_000_000, 9_999_999_999)}"
        rows[Client].append(dict(id=cid, name=name, inn=inn, kpp=f"32{rnd.randint(1, 99):02d}01001" if len(inn) == 10 else None,
                                 client_type=kind, phone=f"+7 (9{rnd.randint(10, 99)}) {rnd.randint(100, 999)}-{rnd.randint(10, 99)}-{rnd.randint(10, 99)}",
                                 legal_address=f"г. Брянск, {rnd.choice(STREETS)}, {rnd.randint(1, 120)}", is_active=True))
        addrs = []
        for place in places:
            lat, lon, heavy = PLACES[place]
            lat, lon = lat + rnd.uniform(-0.01, 0.01), lon + rnd.uniform(-0.01, 0.01)
            dist = provider.distance_km(base, (lat, lon))
            aid = ids(ClientAddress)
            prefix = "г." if place in ("Брянск", "Сельцо", "Дятьково", "Карачев", "Жуковка", "Почеп", "Трубчевск", "Фокино") else \
                "пгт" if place in ("Выгоничи", "Комаричи", "Навля", "Белые Берега", "Локоть") else "с."
            rows[ClientAddress].append(dict(id=aid, client_id=cid, address=f"{prefix} {place}, {rnd.choice(STREETS)}, {rnd.randint(1, 60)}",
                                            lat=lat, lon=lon, distance_km=Decimal(str(dist)), heavy_restricted=heavy))
            addrs.append((aid, dist, heavy))
        clients.append(dict(id=cid, name=name, segment=segment, weight=rnd.uniform(0.4, 2.0) ** 2, addresses=addrs))
    by_segment = defaultdict(list)
    for c in clients:
        by_segment[c["segment"]].append(c)

    # ── договоры: дорожники — на сезон с доставкой (по закупкам), два крупнейших завода ЖБИ — на год, самовывоз
    contracts = []  # dict(id, client, start, end, price, address, method, left, number, product, procurement, seeded)
    for c in db.scalars(select(Contract)):
        contracts.append(dict(id=c.id, client=c.client_id, start=c.date_from, end=c.date_to, price=Decimal(c.price_m3),
                              address=c.address_id, method=c.method, left=float(c.volume_m3), product=c.product_id,
                              procurement=c.procurement_no, seeded=True, shipped=0.0))
    for y in range(start.year, end.year + 1):
        k = 0
        for c in by_segment["road"]:
            if c["id"] in {x["client"] for x in contracts if x["seeded"]}:
                continue
            k += 1
            aid, dist, _ = c["addresses"][0]
            steps = pricing.delivery_steps(dist, STEP_KM)
            price = Decimal(math.ceil((SAND_PRICE[y] + steps * 200) / 50) * 50)
            proc = f"01273000011{y % 100:02d}000{rnd.randint(100, 999)}"
            contracts.append(dict(id=ids(Contract), client=c["id"], start=date(y, 3, 1), end=date(y, 11, 30), price=price,
                                  address=aid, method=DeliveryMethod.delivery, left=1e9, product=fine.id, procurement=proc,
                                  seeded=False, shipped=0.0, number=f"Д-{y}/{k:02d}", signed=date(y, 2, rnd.randint(10, 27))))
        for c in sorted(by_segment["concrete"], key=lambda c: -c["weight"])[:2]:
            k += 1
            contracts.append(dict(id=ids(Contract), client=c["id"], start=date(y, 1, 1), end=date(y, 12, 31),
                                  price=Decimal(SAND_PRICE[y]), address=None, method=DeliveryMethod.pickup, left=1e9,
                                  product=very.id, procurement=None, seeded=False, shipped=0.0, number=f"Д-{y}/{k:02d}",
                                  signed=date(y - 1, 12, rnd.randint(15, 28))))

    def find_contract(client_id, day, method):
        for ct in contracts:
            if ct["client"] == client_id and ct["method"] == method and ct["start"] <= day <= ct["end"] and ct["left"] > 0:
                return ct
        return None

    # ── состояние моделирования
    weather = Weather(rnd, start, end)
    stock = {s.id: 0.0 for s in sites.values()}
    doc_no = {k: 0 for k in DocKind}     # номера документов по видам, по порядку дат
    orders = {}            # id → dict
    pending_trips = []     # dict(order, m3, ready)
    pending_pickups = []   # dict(order, ready)
    acc = defaultdict(float)
    next_size = {}
    repair_until = {t.id: start - timedelta(days=1) for t in trucks}
    next_service = {t.id: start + timedelta(days=rnd.randint(5, 45)) for t in trucks}
    month_shock = {}

    def add_doc(kind, day, order, volume, amount, vat, trip_id=None, paid=None):
        doc_no[kind] += 1
        did = ids(Document)
        rows[Document].append(dict(id=did, kind=kind, number=str(doc_no[kind]), doc_date=day, order_id=order["id"], trip_id=trip_id,
                                   volume_m3=volume, amount=amount, vat=vat, paid_amount=paid[0] if paid else Decimal(0),
                                   paid_at=paid[1] if paid else None, created_at=at(day, 9 + rnd.random() * 9)))
        return did

    def move(site_id, kind, volume, when, **kw):
        rows[StockMovement].append(dict(id=ids(StockMovement), site_id=site_id, kind=kind, volume_m3=Decimal(str(round(volume, 2))),
                                        created_at=when, **kw))
        stock[site_id] += volume

    # начальный остаток на площадках (заменяет остаток из начальных данных)
    db.execute(delete(StockMovement).where(StockMovement.kind == MovementKind.adjustment))
    for sid, vol in zip(sorted(sites, key=lambda p: p), (14000, 10000)):
        move(sites[sid].id, MovementKind.adjustment, vol, at(start, 7), comment="Начальный остаток на начало истории")
    site_of = {pid: s.id for pid, s in sites.items()}

    lost = defaultdict(float)   # отказанный спрос: клиент ушёл к другому поставщику

    def new_order(day, segment):
        cfg = SEGMENTS[segment]
        if cfg["method"] == DeliveryMethod.delivery and len(pending_trips) > BACKLOG_REFUSE:
            lost[day.year] += next_size.pop(segment)
            return
        pool = by_segment[SEGMENT_CLIENTS.get(segment, segment)]
        client = rnd.choices(pool, weights=[c["weight"] for c in pool])[0]
        volume = next_size.pop(segment)
        method = cfg["method"]
        ct = find_contract(client["id"], day, method)
        product = (ct["product"] if ct else fine.id if rnd.random() < cfg["fine"] else very.id)
        y = day.year
        vat_rate = Decimal(22 if y >= 2026 else 20)
        aid, dist = None, None
        if method == DeliveryMethod.delivery:
            aid, dist, _ = (next(a for a in client["addresses"] if a[0] == ct["address"]) if ct and ct["address"]
                            else rnd.choice(client["addresses"]))
        if ct:
            unit_price, delivery = ct["price"], Decimal(0)
            ct["left"] -= volume
            ct["shipped"] += volume
        else:
            unit_price = Decimal(SAND_PRICE[y])
            delivery = pricing.delivery_steps(dist, STEP_KM) * STEP_PRICE if dist else Decimal(0)
        amount = money((unit_price + delivery) * volume)
        oid = ids(Order)
        cancelled = not ct and rnd.random() < 0.03
        created = at(day, 8 + rnd.random() * 9)
        desired = day + timedelta(days=rnd.choice([0, 1, 1, 2, 2, 3, 5]) if method == DeliveryMethod.delivery else rnd.choice([0, 0, 1, 2]))
        o = dict(id=oid, number=f"З-{oid}", client_id=client["id"], contract_id=ct["id"] if ct else None, product_id=product,
                 address_id=aid, volume_m3=Decimal(volume), method=method, desired_date=desired,
                 distance_km=Decimal(str(dist)) if dist else None, price_m3=unit_price, delivery_m3=delivery, amount=amount,
                 vat=pricing.vat_included(amount, vat_rate), vat_rate=vat_rate,
                 source=OrderSource.etp if ct and ct["procurement"] else rnd.choice([OrderSource.phone, OrderSource.phone, OrderSource.etp]),
                 procurement_no=ct["procurement"] if ct else None, status=OrderStatus.cancelled if cancelled else OrderStatus.planning,
                 created_by=manager, created_at=created, delivered=0.0, paid=bool(ct), contract=ct)
        orders[oid] = o
        if cancelled:
            return
        ready = desired
        if not ct:  # счёт, оплата через 0–2 дня; песок отгружается после оплаты
            pay_day = day + timedelta(days=rnd.choice([0, 0, 1, 1, 2]))
            paid = pay_day <= end
            add_doc(DocKind.invoice, day, o, o["volume_m3"], amount, o["vat"],
                    paid=(amount, pay_day) if paid else None)
            o["paid"] = paid
            if not paid:
                o["status"] = OrderStatus.awaiting_payment
                return
            ready = max(desired, pay_day)
        if method == DeliveryMethod.delivery:
            left = volume
            while left > 0:
                m3 = min(float(TRUCK_M3), left)
                pending_trips.append(dict(order=o, m3=m3, ready=ready))
                left -= m3
        else:
            pending_pickups.append(dict(order=o, ready=ready))

    def shipment_docs(day, o, volume, trip_id=None, when=None):
        """ТН (для рейса) и УПД на отгруженный объём; УПД по договору оплачивается через 3–20 дней."""
        unit = o["price_m3"] + o["delivery_m3"]
        amount = money(unit * Decimal(str(volume)))
        vat = pricing.vat_included(amount, o["vat_rate"])
        if trip_id:
            add_doc(DocKind.waybill, day, o, Decimal(str(volume)), amount, vat, trip_id=trip_id)
        paid = None
        if o["contract"]:
            pay_day = day + timedelta(days=rnd.randint(3, 20))
            paid = (amount, pay_day) if pay_day <= end else None
            if not paid:
                o["paid"] = False
        add_doc(DocKind.upd, day, o, Decimal(str(volume)), amount, vat, trip_id=trip_id, paid=paid)

    # ── моделирование по дням
    day = start
    while day <= end:
        m = day.month - 1
        key = (day.year, day.month)
        if key not in month_shock:
            month_shock[key] = rnd.lognormvariate(0, 0.08)
        frost, flood = day in weather.frost, day in weather.flood
        years_from_start = (day - start).days / 365.25

        # 1. добыча за смену (утром известна) — держим остаток около сезонной цели, не выше вместимости
        workday = day.weekday() < 6 and not frost and not flood
        for pid, site in sites.items():
            if not workday:
                continue
            need = STOCK_TARGET[m] - stock[site.id] + MONTHLY_M3 * SEASON[m] / 30.4 * 0.5
            vol = max(0.0, min(MAX_SITE_PER_DAY, need, float(site.capacity_m3) - stock[site.id]))
            vol = round(vol * rnd.uniform(0.85, 1.0) / 10) * 10
            if vol < 100:
                continue
            qs = quarries[site.id]
            share = rnd.uniform(0.4, 0.6)
            for q, part in zip(qs, (share, 1 - share)):
                v = round(vol * part / 10) * 10
                pr = ids(ProductionRecord)
                rows[ProductionRecord].append(dict(id=pr, quarry_id=q.id, shift_date=day, volume_m3=Decimal(v), entered_by=manager,
                                                   created_at=at(day, 7 + rnd.random())))
                move(site.id, MovementKind.production, v, at(day, 7.5), production_id=pr, comment=f"Добыча, {q.name}")

        # 2. новые заказы: спрос сегмента накапливается и превращается в заказы типичного размера
        for seg, cfg in SEGMENTS.items():
            mult = SEASON[m] * (1 + GROWTH) ** years_from_start * WEEKDAY[day.weekday()] * month_shock[key]
            mult *= rnd.lognormvariate(-NOISE ** 2 / 2, NOISE)
            if frost:
                mult *= 0.35
            if flood:
                mult *= 0.15 if cfg["method"] == DeliveryMethod.delivery else 0.6
            acc[seg] += MONTHLY_M3 * 12 / 365.25 * cfg["share"] * mult
            next_size.setdefault(seg, rnd.choice(cfg["sizes"]))
            while acc[seg] >= next_size[seg]:
                acc[seg] -= next_size[seg]
                new_order(day, seg)
                next_size.setdefault(seg, rnd.choice(cfg["sizes"]))

        # 3. самовывоз: отгрузка в транспорт клиента, если песка на площадке хватает
        if day.weekday() < 6:
            waiting = []
            for p in pending_pickups:
                o = p["order"]
                sid = site_of[o["product_id"]]
                if p["ready"] <= day and stock[sid] >= float(o["volume_m3"]):
                    when = at(day, 8 + rnd.random() * 8)
                    move(sid, MovementKind.shipment, -float(o["volume_m3"]), when, order_id=o["id"],
                         comment=f"Самовывоз по заказу {o['number']}")
                    o["delivered"] = float(o["volume_m3"])
                    shipment_docs(day, o, float(o["volume_m3"]), when=when)
                else:
                    waiting.append(p)
            pending_pickups[:] = waiting

        # 4. рейсы самосвалов: план дня, загрузка смены 12 ч, приоритет — раньше готовые заказы
        free = []
        for t in trucks:
            if day <= repair_until[t.id]:
                continue
            if day >= next_service[t.id] and day.weekday() < 6:   # плановое ТО — 1 день
                rows[MaintenanceRecord].append(dict(id=ids(MaintenanceRecord), vehicle_id=t.id, kind="ТО", started_at=at(day, 8),
                                                    planned_end=day, finished_at=at(day, 17), description="Плановое ТО",
                                                    mechanic_id=mechanic))
                next_service[t.id] = day + timedelta(days=rnd.randint(40, 55))
                continue
            if rnd.random() < 0.004:                                # внеплановый ремонт 1–4 дня
                days = rnd.randint(1, 4)
                repair_until[t.id] = day + timedelta(days=days - 1)
                rows[MaintenanceRecord].append(dict(id=ids(MaintenanceRecord), vehicle_id=t.id, kind="ремонт", started_at=at(day, 7),
                                                    planned_end=repair_until[t.id], finished_at=at(repair_until[t.id], 17),
                                                    description=rnd.choice(["Замена тормозных колодок", "Ремонт гидравлики кузова",
                                                                            "Замена рессоры", "Ремонт стартера", "Замена шины"]),
                                                    mechanic_id=mechanic))
                continue
            free.append(t)
        if flood:
            free = free[:2]
        elif day.weekday() == 6 and len(pending_trips) <= BACKLOG_SUNDAY:
            free = []
        ready = sorted((p for p in pending_trips if p["ready"] <= day), key=lambda p: (p["ready"], p["order"]["id"]))
        if free and ready:
            plan_id = ids(RoutePlan)
            hours = {t.id: 0.0 for t in free}
            seq = {t.id: 0 for t in free}
            total_km = Decimal(0)
            used = set()
            for p in ready:
                o = p["order"]
                sid = site_of[o["product_id"]]
                d = float(o["distance_km"])
                h = 2 * d / SPEED_KMH + LOAD_UNLOAD_H
                truck = min(free, key=lambda t: hours[t.id])
                if hours[truck.id] + h > SHIFT_H or stock[sid] < p["m3"]:
                    continue
                wait = rnd.choice([15, 30, 30, 45]) if rnd.random() < 0.04 else 0
                loaded = at(day, 7 + hours[truck.id] + 0.25)
                delivered = loaded + timedelta(hours=d / SPEED_KMH + 0.25, minutes=wait)
                hours[truck.id] += h + wait / 60
                seq[truck.id] += 1
                actual = p["m3"]
                if rnd.random() < 0.015 and actual >= 24:          # клиент принял не весь объём
                    actual = actual - rnd.randint(2, 6)
                    pending_trips.append(dict(order=o, m3=p["m3"] - actual, ready=day + timedelta(days=1)))
                tid = ids(Trip)
                km = Decimal(str(round(2 * d, 1)))
                total_km += km
                q = rnd.choice(quarries[sid])
                rows[Trip].append(dict(id=tid, plan_id=plan_id, order_id=o["id"], vehicle_id=truck.id, driver_id=truck.driver_id,
                                       quarry_id=q.id, seq=seq[truck.id], planned_m3=Decimal(str(p["m3"])),
                                       actual_m3=Decimal(str(actual)), distance_km=km, status=TripStatus.delivered,
                                       loaded_at=loaded, delivered_at=delivered, wait_minutes=wait,
                                       wait_reason=rnd.choice(WAIT_REASONS) if wait else None))
                move(sid, MovementKind.shipment, -actual, delivered, trip_id=tid, order_id=o["id"],
                     comment=f"Рейс №{seq[truck.id]}, заказ {o['number']}")
                o["delivered"] += actual
                shipment_docs(day, o, actual, trip_id=tid)
                used.add(id(p))
            pending_trips[:] = [p for p in pending_trips if id(p) not in used]
            if total_km:
                rows[RoutePlan].append(dict(id=plan_id, plan_date=day, status=PlanStatus.approved, total_km=total_km,
                                            baseline_km=total_km, approved_by=manager, created_at=at(day - timedelta(days=1), 17.5)))
            else:
                ids.next[RoutePlan] -= 1
        day += timedelta(days=1)

    # ── итоговые статусы заказов
    for o in orders.values():
        if o["status"] in (OrderStatus.cancelled, OrderStatus.awaiting_payment):
            continue
        if o["delivered"] >= float(o["volume_m3"]) - 1e-6 or (o["delivered"] > 0 and not any(p["order"] is o for p in pending_trips)):
            o["status"] = OrderStatus.done if o["paid"] else OrderStatus.shipped
        elif o["delivered"] > 0:
            o["status"] = OrderStatus.in_delivery
        else:
            o["status"] = OrderStatus.planning
    # договоры: объём — по фактической отгрузке с запасом
    for ct in contracts:
        if ct["seeded"]:
            continue
        volume = max(600, math.ceil(ct["shipped"] * rnd.uniform(1.0, 1.12) / 100) * 100)
        rows[Contract].append(dict(id=ct["id"], client_id=ct["client"], product_id=ct["product"], number=ct["number"],
                                   volume_m3=Decimal(volume), price_m3=ct["price"], date_from=ct["start"], date_to=ct["end"],
                                   procurement_no=ct["procurement"], signed_date=ct["signed"], method=ct["method"],
                                   address_id=ct["address"],
                                   payment_terms=None if ct["method"] == DeliveryMethod.delivery else
                                   "Оплата каждой партии на основании УПД в течение 20 календарных дней."))
    for o in orders.values():
        rows[Order].append({k: v for k, v in o.items() if k not in ("delivered", "paid", "contract")})

    # ── запись пакетами в порядке зависимостей
    for model in (Client, ClientAddress, Contract, Order, RoutePlan, ProductionRecord, Trip, Document, StockMovement,
                  MaintenanceRecord):
        batch = rows[model]
        for i in range(0, len(batch), 5000):
            db.execute(insert(model), batch[i:i + 5000])
        table = model.__tablename__
        db.execute(text(f"SELECT setval(pg_get_serial_sequence('{table}', 'id'), (SELECT COALESCE(MAX(id), 1) FROM {table}))"))
    return dict(start=start, end=end, orders=len(rows[Order]), trips=len(rows[Trip]), documents=len(rows[Document]),
                stock={sites[p].name: round(stock[s.id]) for p, s in sites.items()},
                pending_trips=len(pending_trips), pending_pickups=len(pending_pickups),
                lost={y: round(v) for y, v in lost.items()})


def main():
    ap = argparse.ArgumentParser(description="Генерация истории работы предприятия (демонстрационные данные)")
    ap.add_argument("--years", type=int, default=3)
    ap.add_argument("--seed", type=int, default=2026)
    ap.add_argument("--if-empty", action="store_true",
                    help="для автозапуска в контейнере: пропустить, если в базе уже есть заказы или DEMO_HISTORY=0")
    args = ap.parse_args()
    with SessionLocal() as db:
        if args.if_empty and (not settings.demo_history or db.scalar(select(func.count()).select_from(Order))):
            print("История не генерируется: в базе уже есть заказы или генерация отключена (DEMO_HISTORY=0).")
            return
        r = generate(db, args.years, args.seed)
        db.commit()
    print(f"История с {r['start']:%d.%m.%Y} по {r['end']:%d.%m.%Y}: заказов {r['orders']}, рейсов {r['trips']}, "
          f"документов {r['documents']}. Остатки: {r['stock']}. В работе: рейсов {r['pending_trips']}, "
          f"самовывозов {r['pending_pickups']}. Отказано из-за загрузки самосвалов, м³: {r['lost']}.")


if __name__ == "__main__":
    main()
