"""Тарифы и параметры системы, которые меняет администратор (экран «Настройки»)."""
from decimal import Decimal

from sqlalchemy.orm import Session

from ..models import Setting

DEFAULTS = {
    "delivery_step_km": "20",      # шаг тарифа: каждые 20 км пробега туда и обратно
    "delivery_step_price": "200",  # надбавка за шаг, руб./м³
    "vat_rate": "22",              # ставка НДС, %
    "truck_capacity_m3": "30",     # вместимость кузова самосвала
}


def get_all(db: Session) -> dict[str, Decimal]:
    stored = {s.key: s.value for s in db.query(Setting).all()}
    return {k: Decimal(stored.get(k, v)) for k, v in DEFAULTS.items()}


def set_values(db: Session, values: dict[str, Decimal]) -> None:
    for key, value in values.items():
        if key not in DEFAULTS:
            raise KeyError(key)
        row = db.get(Setting, key)
        if row is None:
            db.add(Setting(key=key, value=str(value)))
        else:
            row.value = str(value)


# ── реквизиты предприятия для печатных форм: вводит администратор, в коде и репозитории их нет
COMPANY_FIELDS = {
    "name": "Полное наименование",
    "short_name": "Краткое наименование",
    "inn": "ИНН",
    "kpp": "КПП",
    "ogrn": "ОГРН",
    "address": "Юридический адрес",
    "phone": "Телефон",
    "email": "Электронная почта",
    "bank": "Банк",
    "bik": "БИК",
    "corr_account": "Корреспондентский счёт",
    "account": "Расчётный счёт",
    "director": "Руководитель (ФИО)",
    "director_gen": "Руководитель в родительном падеже (для договора)",
    "accountant": "Бухгалтер (ФИО)",
    "loading_address": "Адрес места погрузки (карьеры)",
    "invoice_due_days": "Срок оплаты счёта, дней",
}


def get_company(db: Session) -> dict[str, str]:
    stored = {s.key[3:]: s.value for s in db.query(Setting).filter(Setting.key.like("co_%")).all()}
    out = {k: stored.get(k, "") for k in COMPANY_FIELDS}
    out["invoice_due_days"] = out["invoice_due_days"] or "3"
    return out


def set_company(db: Session, values: dict[str, str]) -> None:
    for key, value in values.items():
        if key not in COMPANY_FIELDS:
            raise KeyError(key)
        row = db.get(Setting, "co_" + key)
        if row is None:
            db.add(Setting(key="co_" + key, value=value or ""))
        else:
            row.value = value or ""


# ── параметры плана добычи: сменная производительность и затраты по карьерам, страховой запас, хранение
PLAN_DEFAULTS = {"safety_days": 7.0, "holding": 3.0, "cap": 750.0, "cost": 120.0}


def get_plan_params(db: Session, quarry_ids: list[int]) -> dict:
    stored = {s.key[3:]: float(s.value) for s in db.query(Setting).filter(Setting.key.like("pl_%")).all()}
    return {"safety_days": stored.get("safety_days", PLAN_DEFAULTS["safety_days"]),
            "holding": stored.get("holding", PLAN_DEFAULTS["holding"]),
            "cap": {q: stored.get(f"cap_{q}", PLAN_DEFAULTS["cap"]) for q in quarry_ids},
            "cost": {q: stored.get(f"cost_{q}", PLAN_DEFAULTS["cost"]) for q in quarry_ids}}


def set_plan_params(db: Session, params: dict) -> None:
    flat = {"safety_days": params["safety_days"], "holding": params["holding"]}
    flat.update({f"cap_{q}": v for q, v in params["cap"].items()})
    flat.update({f"cost_{q}": v for q, v in params["cost"].items()})
    for key, value in flat.items():
        row = db.get(Setting, "pl_" + key)
        if row is None:
            db.add(Setting(key="pl_" + key, value=str(value)))
        else:
            row.value = str(value)


# ── параметры планирования рейсов: скорость, смена, погрузка и выгрузка, расход и цена топлива
ROUTE_DEFAULTS = {"speed_kmh": 45.0, "shift_h": 12.0, "load_min": 15.0, "unload_min": 15.0,
                  "fuel_l100": 35.0, "fuel_price": 74.0, "time_limit_s": 5.0}


def get_route_params(db: Session) -> dict[str, float]:
    stored = {s.key[3:]: float(s.value) for s in db.query(Setting).filter(Setting.key.like("rt_%")).all()}
    return {k: stored.get(k, v) for k, v in ROUTE_DEFAULTS.items()}


def set_route_params(db: Session, params: dict[str, float]) -> None:
    for key, value in params.items():
        if key not in ROUTE_DEFAULTS:
            raise KeyError(key)
        row = db.get(Setting, "rt_" + key)
        if row is None:
            db.add(Setting(key="rt_" + key, value=str(value)))
        else:
            row.value = str(value)
