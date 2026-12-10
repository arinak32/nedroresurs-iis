"""Начальное заполнение базы: справочники предприятия, пользователи по ролям и демонстрационные клиенты.
Запускается при каждом старте контейнера, но ничего не перезаписывает, если данные уже есть."""
import sys
from datetime import date
from decimal import Decimal

from sqlalchemy import select

from .config import settings
from .db import SessionLocal
from .services import contracts
from .models import (Client, ClientAddress, ClientType, License, MovementKind, Product, Quarry, Role, StockMovement,
                     StorageSite, User, Vehicle, VehicleKind)
from .security import hash_password

# Координаты — приблизительные (район пос. Свень); администратор уточняет их в настройках.
B_LAT, B_LON = settings.base_lat, settings.base_lon

USERS = [  # логин, ФИО, роль
    ("director", "Куликов Денис Геннадьевич", Role.director),
    ("manager", "Смирнова Ольга", Role.manager),
    ("buh", "Фролова Елена", Role.accountant),
    ("lawyer", "Ковалёва Марина", Role.lawyer),
    ("mechanic", "Ткачёв Сергей", Role.mechanic),
    ("admin", "Нестеров Игорь", Role.admin),
] + [(f"driver{i}", name, Role.driver) for i, name in enumerate(
    ["Петров Иван", "Громов Сергей", "Белов Андрей", "Лебедев Роман", "Орлов Дмитрий",
     "Ковалёв Павел", "Зайцев Никита", "Соколов Артём", "Морозов Илья", "Волков Егор"], start=1)]


def seed_reference(db):
    if db.scalar(select(Product.id).limit(1)):
        return False
    fine = Product(name="Мелкий", price_m3=Decimal(300))
    very = Product(name="Очень мелкий", price_m3=Decimal(300))
    db.add_all([fine, very])
    db.flush()
    s1 = StorageSite(product_id=fine.id, name="Площадка «Мелкий»", capacity_m3=Decimal(30000), lat=B_LAT, lon=B_LON)
    s2 = StorageSite(product_id=very.id, name="Площадка «Очень мелкий»", capacity_m3=Decimal(30000),
                     lat=B_LAT + 0.004, lon=B_LON + 0.006)
    db.add_all([s1, s2])
    db.flush()
    quarries = [Quarry(site_id=s1.id, name="Карьер №1", lat=B_LAT + 0.002, lon=B_LON - 0.004),
                Quarry(site_id=s1.id, name="Карьер №2", lat=B_LAT + 0.006, lon=B_LON - 0.002),
                Quarry(site_id=s2.id, name="Карьер №3", lat=B_LAT + 0.007, lon=B_LON + 0.009),
                Quarry(site_id=s2.id, name="Карьер №4", lat=B_LAT + 0.011, lon=B_LON + 0.006)]
    db.add_all(quarries)
    db.flush()
    # лицензии на участки №1 и №2 — по документам предприятия; №3 и №4 — условные, юрист заменит их
    lic_data = [
        dict(number="БРН 034753 ТП", kind="geology", area_name="Лесозавод-3", resources_m3=Decimal(280349),
             location="Брянский район, 4,5 км севернее н. п. Стяжное", registered_on=date(2025, 7, 4), valid_to=date(2027, 7, 4)),
        dict(number="БРН 034754 ТП", kind="geology", area_name="Объездной-2", resources_m3=Decimal(295958),
             location="Брянский район, 4,0 км севернее н. п. Стяжное", registered_on=date(2025, 7, 4), valid_to=date(2027, 7, 4)),
        dict(number="БРН 0003 ТЭ", kind="mining", area_name="Участок №3", location="Брянский район",
             registered_on=date(2021, 3, 15), valid_to=date(2031, 3, 15)),
        dict(number="БРН 0004 ТЭ", kind="mining", area_name="Участок №4", location="Брянский район",
             registered_on=date(2021, 3, 15), valid_to=date(2031, 3, 15)),
    ]
    for q, data in zip(quarries, lic_data):
        lic = License(quarry_id=q.id, **data)
        lic.obligations = contracts.default_obligations(lic)
        for ob in lic.obligations:          # прошедшие сроки считаем выполненными
            if ob.due_date < date.today():
                ob.done_on = ob.due_date
        db.add(lic)
    # пробег и моточасы — условные начальные значения, механик заменит их фактическими
    for i in range(1, 9):
        km = 138000 + i * 3100
        db.add(Vehicle(kind=VehicleKind.dump_truck, name=f"Самосвал №{i}", model="SsangYong", capacity_m3=Decimal(30),
                       odometer_km=km, service_interval=15000, last_service_at=km - 4000 * (i % 4) - 1200))
    for i in (1, 2):
        db.add(Vehicle(kind=VehicleKind.excavator, name=f"Экскаватор №{i}", model="Hitachi", capacity_m3=Decimal("1.5"),
                       engine_hours=8000 + 400 * i, service_interval=250, last_service_at=8000 + 400 * i - 170 + 60 * i))
        db.add(Vehicle(kind=VehicleKind.loader, name=f"Погрузчик №{i}", model="Фронтальный погрузчик", capacity_m3=Decimal(2),
                       engine_hours=5300 + 200 * i, service_interval=250, last_service_at=5300 + 200 * i - 230 + 40 * i))
    return True


def seed_users(db):
    if db.scalar(select(User.id).limit(1)):
        return False
    if not settings.seed_password:
        print("SEED_PASSWORD не задан — пользователи не созданы. Укажите его в .env и перезапустите.")
        return False
    pwd = hash_password(settings.seed_password)
    for login, name, role in USERS:
        db.add(User(login=login, full_name=name, role=role, password_hash=pwd))
    db.flush()
    drivers = db.scalars(select(User).where(User.role == Role.driver).order_by(User.id)).all()
    trucks = db.scalars(select(Vehicle).where(Vehicle.kind == VehicleKind.dump_truck).order_by(Vehicle.id)).all()
    for truck, driver in zip(trucks, drivers):
        truck.driver_id = driver.id
    return True


def seed_demo(db):
    """Демонстрационные клиенты (названия вымышленные) и начальные остатки на площадках."""
    if db.scalar(select(Client.id).limit(1)):
        return False
    demo = [
        ("ООО «ДорСтройПроект»", "3250000001", ClientType.road, "г. Брянск, ул. Литейная, 68", 53.258, 34.371),
        ("АО «Бетон-Сервис»", "3250000002", ClientType.concrete, "г. Брянск, ул. Сталелитейная, 1", 53.276, 34.330),
        ("ООО «СтройИнвест»", "3250000003", ClientType.construction, "пгт Выгоничи, ул. Ленина, 12", 53.090, 34.070),
        ("ИП Сафонов А. В.", "325000000004", ClientType.private, "д. Супонево, ул. Садовая, 5", 53.203, 34.276),
    ]
    for name, inn, kind, addr, lat, lon in demo:
        c = Client(name=name, inn=inn, client_type=kind)
        from .services.distance import provider
        d = provider.distance_km((B_LAT, B_LON), (lat, lon))
        c.addresses = [ClientAddress(address=addr, lat=lat, lon=lon, distance_km=Decimal(str(d)))]
        db.add(c)
    db.flush()
    # демонстрационные договоры (условные номера): один действующий по закупке, один истекающий
    from datetime import timedelta
    from .models import Contract, DeliveryMethod
    today = date.today()
    road, concrete = db.scalars(select(Client).order_by(Client.id)).all()[:2]
    db.add(Contract(client_id=road.id, product_id=1, number="ДП-2026/014", volume_m3=Decimal(3000), price_m3=Decimal(1150),
                    date_from=today - timedelta(days=60), date_to=today + timedelta(days=120), signed_date=today - timedelta(days=62),
                    procurement_no="0127300001126000412", method=DeliveryMethod.delivery, address_id=road.addresses[0].id))
    db.add(Contract(client_id=concrete.id, product_id=2, number="ДП-2026/009", volume_m3=Decimal(1200), price_m3=Decimal(980),
                    date_from=today - timedelta(days=150), date_to=today + timedelta(days=9), signed_date=today - timedelta(days=152),
                    method=DeliveryMethod.pickup, payment_terms="Предоплата 100 % за каждую партию на основании счёта Продавца."))
    for site, vol in zip(db.scalars(select(StorageSite).order_by(StorageSite.id)), (18400, 12900)):
        db.add(StockMovement(site_id=site.id, kind=MovementKind.adjustment, volume_m3=Decimal(vol),
                             comment="Начальный остаток (демонстрационные данные)"))
    return True


def main():
    with SessionLocal() as db:
        r = seed_reference(db)
        u = seed_users(db)
        d = seed_demo(db) if "--no-demo" not in sys.argv else False
        db.commit()
    print(f"seed: справочники={'созданы' if r else 'есть'}, пользователи={'созданы' if u else 'есть/пропущено'}, "
          f"демо={'созданы' if d else 'есть/пропущено'}")


if __name__ == "__main__":
    main()
