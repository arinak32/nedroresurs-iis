"""Документы: номера, счета, оплата, печатные формы (PDF) и реестр в Excel."""
import io
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from jinja2 import Environment, FileSystemLoader, select_autoescape
from num2words import num2words
from sqlalchemy import Integer, cast, func, select
from sqlalchemy.orm import Session

from ..config import settings
from ..models import (Client, ClientAddress, Contract, DeliveryMethod, DocKind, Document, Order, OrderStatus, Product,
                      Quarry, Trip, User, Vehicle)
from . import pricing, settings_store

DOC_RU = {DocKind.invoice: "Счёт", DocKind.waybill: "ТН", DocKind.upd: "УПД"}
TEMPLATES = Environment(loader=FileSystemLoader(Path(__file__).parent.parent / "templates"),
                        autoescape=select_autoescape(["html"]))
SAND_DENSITY = Decimal("1.5")  # т/м³ — насыпная плотность песка для массы груза в ТН (оценка)


def next_number(db: Session, kind: DocKind) -> str:
    last = db.scalar(select(func.max(cast(Document.number, Integer))).where(Document.kind == kind))
    return str(int(last or 0) + 1)


def create_pickup_upd(db: Session, order: Order) -> Document:
    """УПД на отгрузку в транспорт клиента (самовывоз): транспортную накладную оформляет перевозчик — клиент."""
    unit = Decimal(order.price_m3) + Decimal(order.delivery_m3)
    amount = (unit * Decimal(order.volume_m3)).quantize(Decimal("0.01"), ROUND_HALF_UP)
    doc = Document(kind=DocKind.upd, number=next_number(db, DocKind.upd), doc_date=date.today(), order_id=order.id,
                   volume_m3=order.volume_m3, amount=amount, vat=pricing.vat_included(amount, Decimal(order.vat_rate)),
                   paid_amount=Decimal(0))
    db.add(doc)
    db.flush()
    return doc


def create_invoice(db: Session, order: Order) -> Document:
    """Счёт на оплату всего заказа (один на заказ)."""
    doc = db.scalar(select(Document).where(Document.order_id == order.id, Document.kind == DocKind.invoice))
    if doc:
        return doc
    doc = Document(kind=DocKind.invoice, number=next_number(db, DocKind.invoice), doc_date=date.today(),
                   order_id=order.id, volume_m3=order.volume_m3, amount=order.amount, vat=order.vat,
                   paid_amount=Decimal(0))
    db.add(doc)
    db.flush()
    return doc


def pay(db: Session, doc: Document, amount: Decimal, paid_on: date | None) -> Document:
    """Отметить оплату (в том числе частичную). Полностью оплаченный счёт переводит заказ в планирование."""
    if doc.kind == DocKind.waybill:
        raise HTTPException(422, "Транспортная накладная не оплачивается — отметьте оплату по счёту или УПД")
    if amount <= 0:
        raise HTTPException(422, "Сумма оплаты должна быть больше нуля")
    left = Decimal(doc.amount) - Decimal(doc.paid_amount)
    if amount > left:
        raise HTTPException(422, f"Сумма больше остатка к оплате ({left:.2f} руб.)")
    doc.paid_amount = Decimal(doc.paid_amount) + amount
    doc.paid_at = paid_on or date.today()
    order = db.scalar(select(Order).where(Order.id == doc.order_id).with_for_update())
    if doc.kind == DocKind.invoice and doc.paid_amount >= doc.amount and order.status == OrderStatus.awaiting_payment:
        order.status = OrderStatus.planning
    return doc


def mark_invoice_paid(db: Session, order: Order) -> None:
    """Менеджер отметил «оплата получена» — закрываем счёт полностью."""
    doc = db.scalar(select(Document).where(Document.order_id == order.id, Document.kind == DocKind.invoice))
    if doc and doc.paid_amount < doc.amount:
        doc.paid_amount, doc.paid_at = doc.amount, date.today()


# ── сумма прописью: «Один миллион тридцать пять тысяч рублей 00 копеек»
def _plural(n: int, one: str, few: str, many: str) -> str:
    n = abs(n) % 100
    if 11 <= n <= 14:
        return many
    return {1: one, 2: few, 3: few, 4: few}.get(n % 10, many)


def amount_in_words(amount: Decimal) -> str:
    amount = Decimal(amount).quantize(Decimal("0.01"), ROUND_HALF_UP)
    rub, kop = int(amount), int((amount - int(amount)) * 100)
    words = num2words(rub, lang="ru")
    return f"{words[0].upper() + words[1:]} {_plural(rub, 'рубль', 'рубля', 'рублей')} {kop:02d} {_plural(kop, 'копейка', 'копейки', 'копеек')}"


def fmt_money(v) -> str:
    return f"{Decimal(v):,.2f}".replace(",", " ").replace(".", ",")


def fmt_num(v) -> str:
    d = Decimal(v)
    s = f"{d:,.2f}".replace(",", " ").replace(".", ",")
    return s[:-3] if s.endswith(",00") else s


def local_time(dt) -> str:
    """Дата и время по часовому поясу предприятия (сервер в контейнере работает в UTC)."""
    return dt.astimezone(ZoneInfo(settings.timezone)).strftime("%d.%m.%Y %H:%M") if dt else ""


TEMPLATES.filters.update(money=fmt_money, num=fmt_num, words=amount_in_words, dt=local_time,
                         ru_date=lambda d: d.strftime("%d.%m.%Y") if d else "")


def _context(db: Session, doc: Document) -> dict:
    order = db.get(Order, doc.order_id)
    client = db.get(Client, order.client_id)
    product = db.get(Product, order.product_id)
    trip = db.get(Trip, doc.trip_id) if doc.trip_id else None
    vehicle = db.get(Vehicle, trip.vehicle_id) if trip and trip.vehicle_id else None
    driver = db.get(User, trip.driver_id) if trip and trip.driver_id else None
    quarry = db.get(Quarry, trip.quarry_id) if trip and trip.quarry_id else None
    address = db.get(ClientAddress, order.address_id) if order.address_id else None
    contract = db.get(Contract, order.contract_id) if order.contract_id else None
    company = settings_store.get_company(db)
    volume = Decimal(doc.volume_m3 or order.volume_m3)
    unit = Decimal(order.price_m3) + Decimal(order.delivery_m3)
    rate = Decimal(order.vat_rate)
    unit_net = (unit * 100 / (100 + rate)).quantize(Decimal("0.01"), ROUND_HALF_UP)
    goods = f"Песок строительный «{product.name}»" + (" с доставкой" if order.method == DeliveryMethod.delivery else "")
    basis = (f"Договор № {contract.number} от {contract.signed_date.strftime('%d.%m.%Y')}" if contract and contract.signed_date
             else f"Договор № {contract.number}" if contract else f"Счёт на оплату по заказу {order.number}")
    return dict(doc=doc, order=order, client=client, product=product, trip=trip, vehicle=vehicle, driver=driver,
                quarry=quarry, address=address, contract=contract, co=company, volume=volume, unit=unit,
                unit_net=unit_net, net=Decimal(doc.amount) - Decimal(doc.vat), rate=rate, goods=goods, basis=basis,
                mass_t=(volume * SAND_DENSITY).quantize(Decimal("0.1")),
                loaded=trip.planned_m3 if trip else volume,  # погружено на карьере (раздел 8 ТН)
                loaded_mass=((trip.planned_m3 if trip else volume) * SAND_DENSITY).quantize(Decimal("0.1")),
                due=doc.doc_date + timedelta(days=int(company["invoice_due_days"] or 3)),
                pickup=order.method == DeliveryMethod.pickup)


def render_pdf(db: Session, doc: Document) -> bytes:
    from weasyprint import HTML  # тяжёлый импорт — только при печати
    name = {DocKind.invoice: "invoice.html", DocKind.waybill: "waybill.html", DocKind.upd: "upd.html"}[doc.kind]
    html = TEMPLATES.get_template(name).render(**_context(db, doc))
    return HTML(string=html).write_pdf()


def render_contract_pdf(db: Session, contract: Contract) -> bytes:
    from weasyprint import HTML
    html = TEMPLATES.get_template("contract.html").render(
        c=contract, client=db.get(Client, contract.client_id), product=db.get(Product, contract.product_id),
        address=db.get(ClientAddress, contract.address_id) if contract.address_id else None,
        co=settings_store.get_company(db), amount=Decimal(contract.volume_m3) * Decimal(contract.price_m3),
        vat_rate=settings_store.get_all(db)["vat_rate"])
    return HTML(string=html).write_pdf()


def registry_xlsx(db: Session, date_from: date, date_to: date) -> bytes:
    """Реестр документов за период для бухгалтерии."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    wb = Workbook()
    ws = wb.active
    ws.title = "Реестр"
    ws.append([f"Реестр документов ООО «Недроресурс» с {date_from:%d.%m.%Y} по {date_to:%d.%m.%Y}"])
    ws["A1"].font = Font(bold=True, size=12)
    head = ["Вид", "№", "Дата", "Клиент", "ИНН", "Заказ", "Объём, м³", "Сумма, руб.", "В т. ч. НДС, руб.", "Оплачено, руб.", "Дата оплаты"]
    ws.append([])
    ws.append(head)
    for c in ws[3]:
        c.font = Font(bold=True)
        c.fill = PatternFill("solid", fgColor="F3F1EC")
        c.alignment = Alignment(wrap_text=True, vertical="center")
    rows = db.execute(select(Document, Order, Client).join(Order, Order.id == Document.order_id)
                      .join(Client, Client.id == Order.client_id)
                      .where(Document.doc_date >= date_from, Document.doc_date <= date_to)
                      .order_by(Document.doc_date, Document.kind, cast(Document.number, Integer))).all()
    for d, o, c in rows:
        ws.append([DOC_RU[d.kind], int(d.number), d.doc_date, c.name, c.inn, o.number,
                   float(d.volume_m3 or 0), float(d.amount), float(d.vat),
                   float(d.paid_amount) if d.kind != DocKind.waybill else None, d.paid_at])
    n = ws.max_row
    ws.append(["Итого", None, None, None, None, None, f"=SUM(G4:G{n})", f"=SUM(H4:H{n})", f"=SUM(I4:I{n})", f"=SUM(J4:J{n})"])
    for c in ws[ws.max_row]:
        c.font = Font(bold=True)
    for row in ws.iter_rows(min_row=4):
        row[2].number_format = row[10].number_format = "DD.MM.YYYY"
        for i in (7, 8, 9):
            row[i].number_format = "#,##0.00"
    for col, w in zip("ABCDEFGHIJK", (8, 7, 11, 34, 14, 10, 11, 15, 15, 15, 12)):
        ws.column_dimensions[col].width = w
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def vat_of(amount: Decimal, rate: Decimal) -> Decimal:
    return pricing.vat_included(amount, rate)
