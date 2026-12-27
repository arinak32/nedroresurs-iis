from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .models import ClientType, DeliveryMethod, OrderSource, OrderStatus, Role, VehicleKind, VehicleStatus


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"


class UserOut(ORM):
    id: int
    login: str
    full_name: str
    role: Role


class ProductOut(ORM):
    id: int
    name: str
    price_m3: Decimal


class SiteOut(BaseModel):
    id: int
    name: str
    product_id: int
    product_name: str
    capacity_m3: Decimal
    volume_m3: Decimal
    fill_pct: float


class QuarryOut(ORM):
    id: int
    name: str
    site_id: int


class Tariffs(BaseModel):
    delivery_step_km: Decimal = Field(gt=0)
    delivery_step_price: Decimal = Field(ge=0)
    vat_rate: Decimal = Field(ge=0, le=100)
    truck_capacity_m3: Decimal = Field(gt=0)
    prices: dict[int, Decimal] = {}  # id вида песка → цена за 1 м³


class AddressIn(BaseModel):
    address: str = Field(min_length=3)
    lat: float | None = None
    lon: float | None = None
    distance_km: Decimal | None = Field(default=None, ge=0)
    heavy_restricted: bool = False


class AddressOut(ORM):
    id: int
    address: str
    lat: float | None
    lon: float | None
    distance_km: Decimal
    heavy_restricted: bool


class ClientIn(BaseModel):
    name: str = Field(min_length=2)
    inn: str | None = Field(default=None, pattern=r"^\d{10}(\d{2})?$")
    kpp: str | None = Field(default=None, pattern=r"^\d{9}$")
    client_type: ClientType = ClientType.other
    phone: str | None = None
    email: str | None = None
    legal_address: str | None = None
    addresses: list[AddressIn] = []


class ClientOut(ORM):
    id: int
    name: str
    inn: str | None
    client_type: ClientType
    phone: str | None
    kpp: str | None = None
    legal_address: str | None = None
    addresses: list[AddressOut]


class ClientRow(BaseModel):
    """Строка списка клиентов: реквизиты и показатели работы с клиентом."""
    id: int
    name: str
    inn: str | None
    client_type: ClientType
    phone: str | None
    addresses_count: int
    orders_count: int
    volume_year_m3: Decimal          # заказано за последние 12 месяцев (без отменённых)
    last_order: date | None
    active_contracts: int
    debt: Decimal                    # неоплаченные счета и УПД


class ClientOrderShort(BaseModel):
    id: int
    number: str | None
    created: date
    volume_m3: Decimal
    method: DeliveryMethod
    status: OrderStatus
    amount: Decimal


class ClientCard(ClientRow):
    kpp: str | None
    email: str | None
    legal_address: str | None
    addresses: list[AddressOut]
    orders: list[ClientOrderShort]
    contracts: list[dict]


class ClientUpdate(BaseModel):
    name: str = Field(min_length=2)
    inn: str | None = Field(default=None, pattern=r"^\d{10}(\d{2})?$")
    kpp: str | None = Field(default=None, pattern=r"^\d{9}$")
    client_type: ClientType
    phone: str | None = None
    email: str | None = None
    legal_address: str | None = None


class QuoteOut(BaseModel):
    distance_km: Decimal | None
    price_m3: Decimal
    delivery_m3: Decimal
    unit_total: Decimal
    amount: Decimal
    vat: Decimal
    vat_rate: Decimal
    tariff_steps: int
    site_id: int
    site_name: str
    available_m3: Decimal
    enough: bool
    trips_needed: int


class OrderIn(BaseModel):
    client_id: int
    product_id: int
    volume_m3: Decimal = Field(gt=0, le=100000)
    method: DeliveryMethod
    address_id: int | None = None
    distance_km: Decimal | None = Field(default=None, ge=0)
    contract_id: int | None = None
    desired_date: date | None = None
    source: OrderSource = OrderSource.phone
    procurement_no: str | None = None
    comment: str | None = None


class OrderOut(ORM):
    id: int
    number: str
    client_id: int
    client_name: str
    product_id: int
    product_name: str
    volume_m3: Decimal
    method: DeliveryMethod
    address: str | None
    distance_km: Decimal | None
    desired_date: date | None
    price_m3: Decimal
    delivery_m3: Decimal
    amount: Decimal
    vat: Decimal
    vat_rate: Decimal
    source: OrderSource
    procurement_no: str | None
    contract_number: str | None
    status: OrderStatus
    created_at: datetime


class OrdersPage(BaseModel):
    items: list[OrderOut]
    total: int
    counts: dict[str, int]


class StatusAction(BaseModel):
    action: str


class ProductionIn(BaseModel):
    quarry_id: int
    shift_date: date
    volume_m3: Decimal = Field(gt=0, le=5000)


class ProductionOut(BaseModel):
    id: int
    shift_date: date
    quarry_name: str
    product_name: str
    volume_m3: Decimal
    author: str | None


class MaintenanceOut(BaseModel):
    id: int
    kind: str
    description: str | None
    started_at: datetime
    planned_end: date | None
    finished_at: datetime | None
    mechanic: str | None


class VehicleOut(BaseModel):
    id: int
    kind: VehicleKind
    name: str
    model: str
    reg_number: str | None
    capacity_m3: Decimal
    status: VehicleStatus
    odometer_km: int
    engine_hours: int
    counter_unit: str            # «км» или «моточ.»
    service_interval: int
    service_left: int            # сколько осталось до ТО (может быть < 0 — ТО просрочено)
    service_soon: bool
    driver_id: int | None
    driver_name: str | None
    current: MaintenanceOut | None
    history: list[MaintenanceOut] = []


class MaintenanceStart(BaseModel):
    kind: str = Field(pattern="^(ТО|ремонт)$")
    description: str | None = Field(default=None, max_length=1000)
    planned_end: date | None = None


class MaintenanceFinish(BaseModel):
    counter: int | None = Field(default=None, ge=0)   # пробег или моточасы на момент окончания


class VehiclePatch(BaseModel):
    driver_id: int | None = None
    counter: int | None = Field(default=None, ge=0)
    service_interval: int | None = Field(default=None, gt=0)
    reg_number: str | None = None


class DriverShort(BaseModel):
    id: int
    full_name: str
    vehicle_name: str | None


class PlanRequest(BaseModel):
    plan_date: date
    algorithm: Literal["optimal", "baseline"] = "optimal"


class RouteParams(BaseModel):
    speed_kmh: float = Field(gt=10, le=90)
    shift_h: float = Field(ge=4, le=14)
    load_min: float = Field(ge=0, le=120)
    unload_min: float = Field(ge=0, le=120)
    fuel_l100: float = Field(gt=0, le=100)
    fuel_price: float = Field(gt=0, le=1000)
    time_limit_s: float = Field(ge=1, le=60)


class TripOut(BaseModel):
    id: int
    seq: int
    order_id: int
    order_number: str
    client_name: str
    client_phone: str | None
    address: str | None
    heavy_restricted: bool
    product_name: str
    quarry_name: str | None
    vehicle_id: int | None
    vehicle_name: str | None
    driver_name: str | None
    planned_m3: Decimal
    actual_m3: Decimal | None
    distance_km: Decimal | None
    status: str
    loaded_at: datetime | None
    delivered_at: datetime | None
    wait_minutes: int = 0
    wait_reason: str | None = None
    waiting_until: datetime | None = None
    lat: float | None = None          # точка выгрузки — для карты маршрутов
    lon: float | None = None


class TruckOut(BaseModel):
    id: int
    name: str
    driver_name: str | None
    status: str


class PlanOut(BaseModel):
    id: int
    plan_date: date
    status: str
    total_km: Decimal | None
    trips: list[TripOut]
    trucks: list[TruckOut]
    unplanned: list[dict] = []
    orders_count: int
    blocked: list[int] = []      # рейсы на самосвалах, ушедших в ремонт после утверждения плана
    algorithm: str | None = None
    stats: dict | None = None    # сравнение с базовым вариантом: м³, рейсы, пробег, загрузка смены, топливо
    points: list[dict] = []      # карьеры и стоянка — для карты


class MoveTrip(BaseModel):
    vehicle_id: int


class DriverEvent(BaseModel):
    event_id: str | None = Field(default=None, max_length=64)


class WaitIn(DriverEvent):
    minutes: int
    reason: str | None = Field(default=None, max_length=200)


class DeliverIn(DriverEvent):
    actual_m3: Decimal = Field(gt=0)


class DeliverOut(BaseModel):
    trip: TripOut
    documents: list[str]


class DriverDay(BaseModel):
    driver_name: str
    vehicle_name: str | None
    vehicle_model: str | None
    plan_date: date
    trips: list[TripOut]


class ContractIn(BaseModel):
    client_id: int
    product_id: int
    number: str = Field(min_length=1, max_length=50)
    volume_m3: Decimal = Field(gt=0)
    price_m3: Decimal = Field(gt=0)
    date_from: date
    date_to: date
    signed_date: date | None = None
    procurement_no: str | None = None
    method: DeliveryMethod = DeliveryMethod.delivery
    address_id: int | None = None
    payment_terms: str | None = None


class ContractOut(BaseModel):
    id: int
    number: str
    client_id: int
    client_name: str
    product_id: int
    product_name: str
    volume_m3: Decimal
    price_m3: Decimal
    amount: Decimal
    shipped_m3: Decimal
    date_from: date
    date_to: date
    signed_date: date | None
    procurement_no: str | None
    method: DeliveryMethod
    address_id: int | None
    address: str | None
    payment_terms: str | None
    status: str
    days_left: int


class LicenseIn(BaseModel):
    quarry_ids: list[int] = Field(min_length=1)   # карьеры в границах участка недр
    number: str = Field(min_length=1, max_length=50)
    valid_to: date
    kind: Literal["geology", "mining"] = "mining"
    area_name: str | None = Field(default=None, max_length=100)
    location: str | None = Field(default=None, max_length=200)
    resources_m3: Decimal | None = Field(default=None, ge=0)
    registered_on: date | None = None


class ObligationIn(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    due_date: date


class ObligationOut(BaseModel):
    id: int
    title: str
    due_date: date
    done_on: date | None
    status: str
    days_left: int


class LicenseOut(BaseModel):
    id: int
    quarry_ids: list[int]
    quarry_names: list[str]
    number: str
    valid_to: date
    kind: str
    kind_ru: str
    area_name: str | None
    location: str | None
    resources_m3: Decimal | None
    registered_on: date | None
    status: str
    days_left: int
    obligations: list[ObligationOut]


class DocumentOut(BaseModel):
    id: int
    kind: str
    number: str
    doc_date: date
    order_id: int
    order_number: str
    client_name: str
    trip_id: int | None
    volume_m3: Decimal | None
    amount: Decimal
    vat: Decimal
    paid_amount: Decimal
    paid_at: date | None
    payment: str          # paid / partial / unpaid / none (для ТН)


class DocumentsPage(BaseModel):
    items: list[DocumentOut]
    total: int
    counts: dict[str, int]
    month_issued: Decimal
    month_paid: Decimal
    month_unpaid: Decimal
    unpaid_count: int


class PaymentIn(BaseModel):
    amount: Decimal = Field(gt=0)
    paid_on: date | None = None


class Company(BaseModel):
    name: str = ""
    short_name: str = ""
    inn: str = Field(default="", pattern=r"^(\d{10}|\d{12})?$")
    kpp: str = Field(default="", pattern=r"^(\d{9})?$")
    ogrn: str = Field(default="", pattern=r"^(\d{13}|\d{15})?$")
    address: str = ""
    phone: str = ""
    email: str = ""
    bank: str = ""
    bik: str = Field(default="", pattern=r"^(\d{9})?$")
    corr_account: str = Field(default="", pattern=r"^(\d{20})?$")
    account: str = Field(default="", pattern=r"^(\d{20})?$")
    director: str = ""
    director_gen: str = ""
    accountant: str = ""
    loading_address: str = ""
    invoice_due_days: str = Field(default="3", pattern=r"^\d{1,3}$")
