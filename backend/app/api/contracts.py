from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Client, ClientAddress, Contract, DeliveryMethod, License, LicenseObligation, Product, Quarry, Role
from ..schemas import ContractIn, ContractOut, LicenseIn, LicenseOut, ObligationIn, ObligationOut
from ..security import require
from ..services import contracts as svc
from ..services import documents

router = APIRouter(prefix="/api", tags=["Договоры и лицензии"])
READ = (Role.director, Role.manager, Role.accountant, Role.lawyer, Role.admin)
EDIT = (Role.lawyer, Role.admin)


def c_out(db: Session, c: Contract, shipped: Decimal | None = None) -> ContractOut:
    shipped = svc.shipped_m3(db, c.id) if shipped is None else shipped
    addr = db.get(ClientAddress, c.address_id) if c.address_id else None
    return ContractOut(id=c.id, number=c.number, client_id=c.client_id, client_name=db.get(Client, c.client_id).name,
                       product_id=c.product_id, product_name=db.get(Product, c.product_id).name, volume_m3=c.volume_m3,
                       price_m3=c.price_m3, amount=c.volume_m3 * c.price_m3, shipped_m3=shipped, date_from=c.date_from,
                       date_to=c.date_to, signed_date=c.signed_date, procurement_no=c.procurement_no, method=c.method,
                       address_id=c.address_id, address=addr.address if addr else None, payment_terms=c.payment_terms,
                       status=svc.status(c, shipped), days_left=(c.date_to - date.today()).days)


def validate(db: Session, data: ContractIn):
    if data.date_to < data.date_from:
        raise HTTPException(422, "Дата окончания раньше даты начала")
    if db.get(Client, data.client_id) is None or db.get(Product, data.product_id) is None:
        raise HTTPException(422, "Клиент или вид песка не найден")
    if data.method == DeliveryMethod.delivery:
        addr = db.get(ClientAddress, data.address_id) if data.address_id else None
        if addr is None or addr.client_id != data.client_id:
            raise HTTPException(422, "Для договора с доставкой выберите адрес клиента")


@router.get("/contracts", response_model=list[ContractOut], dependencies=[Depends(require(*READ))])
def list_contracts(status: str | None = None, client_id: int | None = None, db: Session = Depends(get_db)):
    q = select(Contract).order_by(Contract.date_to.desc())
    if client_id:
        q = q.where(Contract.client_id == client_id)
    rows = list(db.scalars(q))
    shipped = svc.shipped_by_contract(db, [c.id for c in rows])
    out = [c_out(db, c, shipped[c.id]) for c in rows]
    return [c for c in out if not status or c.status == status]


@router.post("/contracts", response_model=ContractOut, status_code=201, dependencies=[Depends(require(*EDIT))])
def create_contract(data: ContractIn, db: Session = Depends(get_db)):
    validate(db, data)
    if db.scalar(select(Contract.id).where(Contract.number == data.number)):
        raise HTTPException(409, "Договор с таким номером уже есть")
    c = Contract(**data.model_dump())
    db.add(c)
    db.commit()
    return c_out(db, c)


@router.put("/contracts/{contract_id}", response_model=ContractOut, dependencies=[Depends(require(*EDIT))])
def update_contract(contract_id: int, data: ContractIn, db: Session = Depends(get_db)):
    c = db.get(Contract, contract_id)
    if c is None:
        raise HTTPException(404, "Договор не найден")
    validate(db, data)
    for k, v in data.model_dump().items():
        setattr(c, k, v)
    db.commit()
    return c_out(db, c)


@router.get("/contracts/{contract_id}/pdf", summary="Печатная форма договора", dependencies=[Depends(require(*READ))])
def contract_pdf(contract_id: int, db: Session = Depends(get_db)):
    c = db.get(Contract, contract_id)
    if c is None:
        raise HTTPException(404, "Договор не найден")
    return Response(documents.render_contract_pdf(db, c), media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="contract-{c.id}.pdf"'})


def o_out(ob: LicenseObligation) -> ObligationOut:
    st, days = svc.obligation_status(ob)
    return ObligationOut(id=ob.id, title=ob.title, due_date=ob.due_date, done_on=ob.done_on, status=st, days_left=days)


def l_out(db: Session, lic: License) -> LicenseOut:
    st, days = svc.license_status(lic)
    return LicenseOut(id=lic.id, quarry_ids=[q.id for q in lic.quarries], quarry_names=[q.name for q in lic.quarries],
                      number=lic.number, valid_to=lic.valid_to, kind=lic.kind, kind_ru=svc.KIND_RU.get(lic.kind, lic.kind),
                      area_name=lic.area_name, location=lic.location, resources_m3=lic.resources_m3,
                      registered_on=lic.registered_on, status=st, days_left=days,
                      obligations=[o_out(o) for o in lic.obligations])


@router.get("/licenses", response_model=list[LicenseOut], dependencies=[Depends(require(*READ))])
def licenses(db: Session = Depends(get_db)):
    return [l_out(db, x) for x in db.scalars(select(License).order_by(License.valid_to, License.number))]


def set_quarries(db: Session, lic: License, ids: list[int]):
    qs = list(db.scalars(select(Quarry).where(Quarry.id.in_(ids))))
    if len(qs) != len(set(ids)):
        raise HTTPException(422, "Карьер не найден")
    lic.quarries = qs   # карьер относится к одному участку: прежняя привязка заменяется


@router.post("/licenses", response_model=LicenseOut, status_code=201, dependencies=[Depends(require(*EDIT))])
def add_license(data: LicenseIn, db: Session = Depends(get_db)):
    lic = License(**data.model_dump(exclude={"quarry_ids"}))
    set_quarries(db, lic, data.quarry_ids)
    lic.obligations = svc.default_obligations(lic)  # сроки по типовым условиям пользования недрами
    db.add(lic)
    db.commit()
    return l_out(db, lic)


@router.put("/licenses/{license_id}", response_model=LicenseOut, dependencies=[Depends(require(*EDIT))])
def edit_license(license_id: int, data: LicenseIn, db: Session = Depends(get_db)):
    lic = db.get(License, license_id)
    if lic is None:
        raise HTTPException(404, "Лицензия не найдена")
    for k, v in data.model_dump(exclude={"quarry_ids"}).items():
        setattr(lic, k, v)
    set_quarries(db, lic, data.quarry_ids)
    db.commit()
    return l_out(db, lic)


@router.post("/licenses/{license_id}/obligations", response_model=LicenseOut, status_code=201,
             summary="Добавить обязательство по лицензии", dependencies=[Depends(require(*EDIT))])
def add_obligation(license_id: int, data: ObligationIn, db: Session = Depends(get_db)):
    lic = db.get(License, license_id)
    if lic is None:
        raise HTTPException(404, "Лицензия не найдена")
    lic.obligations.append(LicenseObligation(**data.model_dump()))
    db.commit()
    db.refresh(lic)
    return l_out(db, lic)


@router.post("/obligations/{obligation_id}/done", response_model=ObligationOut,
             summary="Отметить обязательство выполненным (повторно — снять отметку)", dependencies=[Depends(require(*EDIT))])
def toggle_obligation(obligation_id: int, db: Session = Depends(get_db)):
    ob = db.get(LicenseObligation, obligation_id)
    if ob is None:
        raise HTTPException(404, "Обязательство не найдено")
    ob.done_on = None if ob.done_on else date.today()
    db.commit()
    return o_out(ob)
