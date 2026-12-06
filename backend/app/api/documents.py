from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy import Integer, cast, func, or_, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Client, DocKind, Document, Order, Role
from ..schemas import DocumentOut, DocumentsPage, PaymentIn
from ..security import require
from ..services import documents as svc

router = APIRouter(prefix="/api", tags=["Документы"])
READ = (Role.director, Role.manager, Role.accountant, Role.lawyer, Role.admin)
EDIT = (Role.accountant,)


def payment_state(d: Document, o: Order) -> str:
    # оплата ведётся по счёту; по заказу из договора счёта нет — оплачивается УПД
    if d.kind == DocKind.waybill or (d.kind == DocKind.upd and o.contract_id is None):
        return "none"
    if d.paid_amount >= d.amount:
        return "paid"
    return "partial" if d.paid_amount > 0 else "unpaid"


def d_out(d: Document, o: Order, c: Client) -> DocumentOut:
    return DocumentOut(id=d.id, kind=d.kind.value, number=d.number, doc_date=d.doc_date, order_id=o.id, order_number=o.number,
                       client_name=c.name, trip_id=d.trip_id, volume_m3=d.volume_m3, amount=d.amount, vat=d.vat,
                       paid_amount=d.paid_amount, paid_at=d.paid_at, payment=payment_state(d, o))


def month_bounds(day: date) -> tuple[date, date]:
    start = day.replace(day=1)
    nxt = start.replace(year=start.year + (start.month == 12), month=start.month % 12 + 1)
    return start, nxt


@router.get("/documents", response_model=DocumentsPage, dependencies=[Depends(require(*READ))])
def list_documents(kind: DocKind | None = None, unpaid: bool = False, q: str | None = None, order_id: int | None = None,
                   limit: int = Query(50, le=200), offset: int = 0, db: Session = Depends(get_db)):
    base = select(Document, Order, Client).join(Order, Order.id == Document.order_id).join(Client, Client.id == Order.client_id)
    if q:
        base = base.where(or_(Client.name.ilike(f"%{q}%"), Order.number.ilike(f"%{q}%"), Document.number == q))
    if order_id:
        base = base.where(Document.order_id == order_id)
    counts = {k.value: n for k, n in db.execute(base.with_only_columns(Document.kind, func.count()).group_by(Document.kind))}
    payable = Document.kind != DocKind.waybill
    is_unpaid = ((Document.kind == DocKind.invoice) | ((Document.kind == DocKind.upd) & Order.contract_id.is_not(None))) \
        & (Document.paid_amount < Document.amount)
    stmt = base
    if kind:
        stmt = stmt.where(Document.kind == kind)
    if unpaid:
        stmt = stmt.where(is_unpaid)
    total = db.scalar(stmt.with_only_columns(func.count()))
    rows = db.execute(stmt.order_by(Document.doc_date.desc(), Document.id.desc()).limit(limit).offset(offset)).all()
    m0, m1 = month_bounds(date.today())
    in_month = (Document.doc_date >= m0) & (Document.doc_date < m1)
    # выставлено за месяц — по счетам и УПД без счёта (по договору), чтобы не считать одну продажу дважды
    issued = db.scalar(select(func.coalesce(func.sum(Document.amount), 0)).where(in_month, Document.kind == DocKind.invoice))
    issued += db.scalar(select(func.coalesce(func.sum(Document.amount), 0)).join(Order, Order.id == Document.order_id)
                        .where(in_month, Document.kind == DocKind.upd, Order.contract_id.is_not(None)))
    paid = db.scalar(select(func.coalesce(func.sum(Document.paid_amount), 0)).where(payable, Document.paid_at >= m0, Document.paid_at < m1))
    unpaid_sum = db.scalar(select(func.coalesce(func.sum(Document.amount - Document.paid_amount), 0))
                           .join(Order, Order.id == Document.order_id).where(is_unpaid))
    return DocumentsPage(items=[d_out(*r) for r in rows], total=total, counts=counts, month_issued=Decimal(issued),
                         month_paid=Decimal(paid), month_unpaid=Decimal(unpaid_sum),
                         unpaid_count=db.scalar(select(func.count()).select_from(Document).join(Order, Order.id == Document.order_id).where(is_unpaid)))


@router.get("/documents/registry", summary="Реестр документов за период (Excel)", dependencies=[Depends(require(*READ))])
def registry(date_from: date, date_to: date, db: Session = Depends(get_db)):
    data = svc.registry_xlsx(db, date_from, date_to)
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="reestr-{date_from}-{date_to}.xlsx"'})


@router.get("/documents/{doc_id}/pdf", summary="Печатная форма документа", dependencies=[Depends(require(*READ))])
def document_pdf(doc_id: int, db: Session = Depends(get_db)):
    d = db.get(Document, doc_id)
    if d is None:
        raise HTTPException(404, "Документ не найден")
    name = {DocKind.invoice: "schet", DocKind.waybill: "tn", DocKind.upd: "upd"}[d.kind]
    return Response(svc.render_pdf(db, d), media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="{name}-{d.number}.pdf"'})


@router.post("/documents/{doc_id}/payment", response_model=DocumentOut, summary="Отметить оплату")
def add_payment(doc_id: int, data: PaymentIn, db: Session = Depends(get_db), _=Depends(require(*EDIT))):
    d = db.scalar(select(Document).where(Document.id == doc_id).with_for_update())
    if d is None:
        raise HTTPException(404, "Документ не найден")
    svc.pay(db, d, data.amount, data.paid_on)
    db.commit()
    o = db.get(Order, d.order_id)
    return d_out(d, o, db.get(Client, o.client_id))


@router.post("/orders/{order_id}/invoice", response_model=DocumentOut, status_code=201, summary="Выставить счёт по заказу")
def invoice(order_id: int, db: Session = Depends(get_db), _=Depends(require(Role.accountant, Role.manager))):
    o = db.get(Order, order_id)
    if o is None:
        raise HTTPException(404, "Заказ не найден")
    d = svc.create_invoice(db, o)
    db.commit()
    return d_out(d, o, db.get(Client, o.client_id))
