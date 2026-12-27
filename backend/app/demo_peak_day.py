"""Демонстрация планирования в пиковый день: заказы самого загруженного летнего дня истории
повторяются на выбранную дату (только для демонстрационной базы — для показа и скриншотов).

    python -m app.demo_peak_day --date 2027-01-11
"""
import argparse
import random
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import func, select

from .db import SessionLocal
from .models import Order, OrderStatus, RoutePlan, Trip

DEMO = "Демонстрация пикового дня"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", type=date.fromisoformat, required=True)
    ap.add_argument("--extra", type=float, default=0.3, help="доля дополнительных заказов сверх того дня")
    a = ap.parse_args()
    rnd = random.Random(3)
    with SessionLocal() as db:
        busiest = db.execute(select(RoutePlan.id, func.count(Trip.id)).join(Trip, Trip.plan_id == RoutePlan.id)
                             .where(func.extract("month", RoutePlan.plan_date).in_([6, 7, 8]), RoutePlan.plan_date >= date(date.today().year - 1, 1, 1))
                             .group_by(RoutePlan.id).order_by(func.count(Trip.id).desc()).limit(1)).first()
        if busiest is None:
            raise SystemExit("В истории нет летних планов рейсов")
        # прежние демонстрационные заказы, ещё не попавшие в утверждённый план, удаляются
        for old in db.scalars(select(Order).where(Order.comment == DEMO, Order.status == OrderStatus.planning)):
            if not db.scalar(select(Trip.id).where(Trip.order_id == old.id)):
                db.delete(old)
        db.flush()
        counts = dict(db.execute(select(Trip.order_id, func.count()).where(Trip.plan_id == busiest[0]).group_by(Trip.order_id)).all())
        src = [(o, counts[o.id]) for o in db.scalars(select(Order).where(Order.id.in_(counts)))]
        src += [(o, k) for o, k in src if rnd.random() < a.extra]
        n = 0
        for o, k in src:
            m3 = Decimal(30 * k)
            unit = o.price_m3 + o.delivery_m3
            amount = unit * m3
            new = Order(client_id=o.client_id, contract_id=o.contract_id, product_id=o.product_id, address_id=o.address_id,
                        volume_m3=m3, method=o.method, desired_date=a.date - timedelta(days=rnd.choice([0, 0, 0, 1, 2])),
                        distance_km=o.distance_km, price_m3=o.price_m3, delivery_m3=o.delivery_m3, amount=amount,
                        vat=(amount * o.vat_rate / (100 + o.vat_rate)).quantize(Decimal("0.01")), vat_rate=o.vat_rate,
                        source=o.source, status=OrderStatus.planning, comment=DEMO,
                        created_by=o.created_by, created_at=datetime.now(timezone.utc))
            db.add(new)
            db.flush()
            new.number = f"З-{new.id}"
            n += 1
        db.commit()
        print(f"Создано заказов: {n} (по образцу плана {busiest[0]}, {busiest[1]} рейсов)")


if __name__ == "__main__":
    main()
