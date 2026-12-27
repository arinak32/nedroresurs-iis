"""Договоры поставки и лицензии на недра: отгрузка по договору и контроль сроков."""
from datetime import date
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import Contract, License, LicenseObligation, MovementKind, Order, StockMovement, Trip, TripStatus

EXPIRING_DAYS = 14          # договор «истекает», если до конца ≤ 14 дней и объём не вывезен
LICENSE_WARN_DAYS = 180     # лицензия требует внимания за полгода до окончания
OBLIGATION_WARN_DAYS = 45   # обязательство по лицензии — предупреждать за полтора месяца
KIND_RU = {"geology": "геологическое изучение", "mining": "разведка и добыча"}


def shipped_m3(db: Session, contract_id: int) -> Decimal:
    """Отгружено по договору: доставленные рейсы + самовывоз по заказам этого договора."""
    by_trips = db.scalar(select(func.coalesce(func.sum(Trip.actual_m3), 0)).join(Order, Order.id == Trip.order_id)
                         .where(Order.contract_id == contract_id, Trip.status == TripStatus.delivered))
    by_pickup = db.scalar(select(func.coalesce(func.sum(-StockMovement.volume_m3), 0)).join(Order, Order.id == StockMovement.order_id)
                          .where(Order.contract_id == contract_id, StockMovement.kind == MovementKind.shipment,
                                 StockMovement.trip_id.is_(None)))
    return Decimal(by_trips) + Decimal(by_pickup)


def shipped_by_contract(db: Session, ids: list[int]) -> dict[int, Decimal]:
    """То же, что shipped_m3, для многих договоров двумя запросами (список договоров)."""
    out = {i: Decimal(0) for i in ids}
    if not ids:
        return out
    for cid, v in db.execute(select(Order.contract_id, func.sum(Trip.actual_m3)).join(Order, Order.id == Trip.order_id)
                             .where(Order.contract_id.in_(ids), Trip.status == TripStatus.delivered).group_by(Order.contract_id)):
        out[cid] += Decimal(v or 0)
    for cid, v in db.execute(select(Order.contract_id, func.sum(-StockMovement.volume_m3)).join(Order, Order.id == StockMovement.order_id)
                             .where(Order.contract_id.in_(ids), StockMovement.kind == MovementKind.shipment,
                                    StockMovement.trip_id.is_(None)).group_by(Order.contract_id)):
        out[cid] += Decimal(v or 0)
    return out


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


def add_months(d: date, months: int) -> date:
    m = d.month - 1 + months
    y, m = d.year + m // 12, m % 12 + 1
    last = [31, 29 if y % 4 == 0 and (y % 100 or y % 400 == 0) else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][m - 1]
    return date(y, m, min(d.day, last))


def default_obligations(lic: License) -> list[LicenseObligation]:
    """Сроки из типовых условий пользования недрами (приложение № 1 к лицензии)."""
    reg = lic.registered_on or lic.valid_to.replace(year=lic.valid_to.year - 2)
    items = []
    if lic.kind == "geology":
        items.append(("Утвердить проектную документацию на геологическое изучение", add_months(reg, 6)))
        items.append(("Представить материалы геологического изучения на государственную экспертизу запасов",
                      add_months(reg, 22)))
    else:
        items.append(("Утвердить технический проект разработки месторождения", add_months(reg, 12)))
    items.append(("Подготовить проект ликвидации выработок и рекультивации земель", add_months(lic.valid_to, -12)))
    for year in range(reg.year + 1, lic.valid_to.year + 1):
        items.append((f"Годовой отчёт о работах на участке за {year - 1} год в фонды геологической информации",
                      date(year, 2, 15)))
    return [LicenseObligation(title=t, due_date=d) for t, d in sorted(items, key=lambda x: x[1]) if d <= lic.valid_to]


def obligation_status(ob: LicenseObligation, today: date | None = None) -> tuple[str, int]:
    """done — выполнено, overdue — просрочено, soon — скоро срок, planned — запланировано."""
    days = (ob.due_date - (today or date.today())).days
    if ob.done_on:
        return "done", days
    return ("overdue" if days < 0 else "soon" if days <= OBLIGATION_WARN_DAYS else "planned"), days
