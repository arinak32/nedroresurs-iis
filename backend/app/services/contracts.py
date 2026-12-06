"""Договоры поставки и лицензии на недра: отгрузка по договору и контроль сроков."""
from datetime import date
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import Contract, License, MovementKind, Order, StockMovement, Trip, TripStatus

EXPIRING_DAYS = 14          # договор «истекает», если до конца ≤ 14 дней и объём не вывезен
LICENSE_WARN_DAYS = 180     # лицензия требует внимания за полгода до окончания


def shipped_m3(db: Session, contract_id: int) -> Decimal:
    """Отгружено по договору: доставленные рейсы + самовывоз по заказам этого договора."""
    by_trips = db.scalar(select(func.coalesce(func.sum(Trip.actual_m3), 0)).join(Order, Order.id == Trip.order_id)
                         .where(Order.contract_id == contract_id, Trip.status == TripStatus.delivered))
    by_pickup = db.scalar(select(func.coalesce(func.sum(-StockMovement.volume_m3), 0)).join(Order, Order.id == StockMovement.order_id)
                          .where(Order.contract_id == contract_id, StockMovement.kind == MovementKind.shipment,
                                 StockMovement.trip_id.is_(None)))
    return Decimal(by_trips) + Decimal(by_pickup)


def status(c: Contract, shipped: Decimal, today: date | None = None) -> str:
    today = today or date.today()
    if shipped >= c.volume_m3 or c.date_to < today:
        return "finished"
    if c.date_from > today:
        return "not_started"
    if (c.date_to - today).days <= EXPIRING_DAYS:
        return "expiring"
    return "active"


def license_status(lic: License, today: date | None = None) -> tuple[str, int]:
    days = (lic.valid_to - (today or date.today())).days
    return ("expired" if days < 0 else "warn" if days <= LICENSE_WARN_DAYS else "ok"), days
