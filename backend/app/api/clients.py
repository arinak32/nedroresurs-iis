from datetime import date, timedelta
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import Date, cast, func, or_, select
from sqlalchemy.orm import Session, selectinload

from ..config import settings
from ..db import get_db
from ..models import Client, ClientAddress, Contract, DocKind, Document, Order, OrderStatus, Role
from ..schemas import AddressIn, AddressOut, ClientCard, ClientIn, ClientOrderShort, ClientOut, ClientRow, ClientUpdate
from ..services import contracts as contract_svc
from ..security import ORDERS_EDIT, ORDERS_READ, require
from ..services.distance import provider

router = APIRouter(prefix="/api/clients", tags=["Клиенты"])


def make_address(a: AddressIn) -> ClientAddress:
    distance = a.distance_km
    if distance is None:
        if a.lat is None or a.lon is None:
            raise HTTPException(422, f"Для адреса «{a.address}» укажите координаты или расстояние от карьера")
        distance = Decimal(str(provider.distance_km((settings.base_lat, settings.base_lon), (a.lat, a.lon))))
    return ClientAddress(address=a.address, lat=a.lat, lon=a.lon, distance_km=distance,
                         heavy_restricted=a.heavy_restricted)


@router.get("", response_model=list[ClientOut], dependencies=[Depends(require(*ORDERS_READ))])
def list_clients(q: str | None = None, db: Session = Depends(get_db)):
    stmt = select(Client).options(selectinload(Client.addresses)).where(Client.is_active).order_by(Client.name)
    if q:
        stmt = stmt.where(or_(Client.name.ilike(f"%{q}%"), Client.inn.ilike(f"{q}%")))
    return db.scalars(stmt).all()


def _stats(db: Session, ids: list[int] | None = None) -> dict[int, dict]:
    """Показатели по клиентам одним набором запросов (а не по запросу на клиента)."""
    year_ago = date.today() - timedelta(days=365)
    created = cast(func.timezone(settings.timezone, Order.created_at), Date)
    flt = [Order.client_id.in_(ids)] if ids else []
    out: dict[int, dict] = {}
    for cid, n, vol, last in db.execute(
            select(Order.client_id, func.count(), func.coalesce(func.sum(Order.volume_m3).filter(created >= year_ago,
                                                                                               Order.status != OrderStatus.cancelled), 0),
                   func.max(created)).where(*flt).group_by(Order.client_id)):
        out[cid] = dict(orders_count=n, volume_year_m3=vol, last_order=last)
    debt = (select(Order.client_id, func.sum(Document.amount - Document.paid_amount))
            .join(Order, Order.id == Document.order_id)
            .where(Document.kind.in_([DocKind.invoice, DocKind.upd]), Document.amount > Document.paid_amount, *flt)
            .group_by(Order.client_id))
    # счёт и УПД по одному заказу без договора — одна и та же сумма: долг считаем по счёту, если он выставлен
    for cid, d in db.execute(debt.where(~((Document.kind == DocKind.upd) & Order.contract_id.is_(None)))):
        out.setdefault(cid, {})["debt"] = d
    today = date.today()
    for cid, n in db.execute(select(Contract.client_id, func.count()).where(Contract.date_from <= today, Contract.date_to >= today,
                                                                           *([Contract.client_id.in_(ids)] if ids else []))
                             .group_by(Contract.client_id)):
        out.setdefault(cid, {})["active_contracts"] = n
    return out


def _row(c: Client, st: dict) -> dict:
    return dict(id=c.id, name=c.name, inn=c.inn, client_type=c.client_type, phone=c.phone, addresses_count=len(c.addresses),
                orders_count=st.get("orders_count", 0), volume_year_m3=st.get("volume_year_m3", 0), last_order=st.get("last_order"),
                active_contracts=st.get("active_contracts", 0), debt=st.get("debt", 0) or 0)


@router.get("/summary", response_model=list[ClientRow], summary="Клиенты с показателями",
            dependencies=[Depends(require(*ORDERS_READ))])
def clients_summary(db: Session = Depends(get_db)):
    clients = db.scalars(select(Client).options(selectinload(Client.addresses)).where(Client.is_active).order_by(Client.name)).all()
    st = _stats(db)
    return [_row(c, st.get(c.id, {})) for c in clients]


@router.get("/{client_id}", response_model=ClientCard, summary="Карточка клиента", dependencies=[Depends(require(*ORDERS_READ))])
def client_card(client_id: int, db: Session = Depends(get_db)):
    c = db.get(Client, client_id)
    if c is None or not c.is_active:
        raise HTTPException(404, "Клиент не найден")
    st = _stats(db, [c.id]).get(c.id, {})
    created = cast(func.timezone(settings.timezone, Order.created_at), Date)
    orders = db.execute(select(Order, created).where(Order.client_id == c.id).order_by(Order.id.desc()).limit(10)).all()
    contracts = db.scalars(select(Contract).where(Contract.client_id == c.id).order_by(Contract.date_to.desc()).limit(10)).all()
    return ClientCard(**_row(c, st), kpp=c.kpp, email=c.email, legal_address=c.legal_address,
                      addresses=[AddressOut.model_validate(a) for a in c.addresses],
                      orders=[ClientOrderShort(id=o.id, number=o.number, created=d, volume_m3=o.volume_m3, method=o.method,
                                               status=o.status, amount=o.amount) for o, d in orders],
                      contracts=[dict(id=k.id, number=k.number, date_to=k.date_to, volume_m3=float(k.volume_m3),
                                      shipped_m3=float(contract_svc.shipped_m3(db, k.id))) for k in contracts])


@router.put("/{client_id}", response_model=ClientOut, summary="Изменить реквизиты клиента",
            dependencies=[Depends(require(*ORDERS_EDIT, Role.admin))])
def update_client(client_id: int, data: ClientUpdate, db: Session = Depends(get_db)):
    c = db.get(Client, client_id)
    if c is None or not c.is_active:
        raise HTTPException(404, "Клиент не найден")
    for k, v in data.model_dump().items():
        setattr(c, k, v or None if k not in ("name", "client_type") else v)
    db.commit()
    return c


@router.post("", response_model=ClientOut, status_code=201, dependencies=[Depends(require(*ORDERS_EDIT))])
def create_client(data: ClientIn, db: Session = Depends(get_db)):
    client = Client(**data.model_dump(exclude={"addresses"}))
    client.addresses = [make_address(a) for a in data.addresses]
    db.add(client)
    db.commit()
    return client


@router.post("/{client_id}/addresses", response_model=AddressOut, status_code=201,
             dependencies=[Depends(require(*ORDERS_EDIT, Role.lawyer, Role.admin))])  # новый объект клиента: из заказа или договора
def add_address(client_id: int, data: AddressIn, db: Session = Depends(get_db)):
    client = db.get(Client, client_id)
    if client is None:
        raise HTTPException(404, "Клиент не найден")
    addr = make_address(data)
    client.addresses.append(addr)
    db.commit()
    return addr
