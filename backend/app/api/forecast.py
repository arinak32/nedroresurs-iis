import json
from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Forecast, Product, Quarry, Role, StorageSite
from ..security import require
from ..services import forecast as svc
from ..services import settings_store, stock

router = APIRouter(prefix="/api/forecast", tags=["Прогноз и план добычи"])
VIEW = (Role.director, Role.manager, Role.admin)
APPROVE = (Role.director, Role.admin)


class RunIn(BaseModel):
    product_id: int | None = None          # не указан — прогноз для всех видов песка
    horizon: int = 6
    model: str = "auto"


class QuarryParams(BaseModel):
    quarry_id: int
    cap_per_shift: float = Field(gt=0, le=5000)
    cost_m3: float = Field(ge=0, le=10000)


class PlanParams(BaseModel):
    safety_days: float = Field(ge=0, le=60)
    holding: float = Field(ge=0, le=1000)
    quarries: list[QuarryParams]


def history(db: Session, product_id: int, today: date) -> list[dict]:
    s = svc.daily_sales(db, product_id, today)
    if not len(s):
        return []
    m = s.resample("MS").sum().tail(25)
    cur = svc.month_start(today)
    return [{"month": d.date(), "value": round(float(v)), "partial": d.date() == cur} for d, v in m.items()]


def view(db: Session, product_id: int, fc: Forecast | None) -> dict:
    today = date.today()
    product = db.get(Product, product_id)
    site = stock.site_for_product(db, product_id)
    names = {q.id: q.name for q in db.scalars(select(Quarry))}
    out = dict(product_id=product_id, product_name=product.name, capacity=float(site.capacity_m3),
               current_stock=float(stock.site_volume(db, site.id)), history=history(db, product_id, today), id=None)
    if fc is None:
        return out
    meta = json.loads(fc.metrics_json)
    plan = {r["month"]: r for r in meta["plan"]}
    out.update(
        id=fc.id, created_at=fc.created_at, approved=fc.approved_by is not None, approved_at=fc.approved_at,
        horizon=meta["horizon"], auto=meta["auto"], chosen=fc.model_name, chosen_ru=svc.MODEL_RU[fc.model_name],
        start_stock=meta["start_stock"], params=meta["params"],
        models=[dict(key=k, name=svc.MODEL_RU[k], **v) for k, v in meta["models"].items()],
        forecast=[dict(month=v.month, value=float(v.value_m3), lower=float(v.lower_m3), upper=float(v.upper_m3),
                       plan=float(v.plan_m3) if v.plan_m3 is not None else None, contracted=meta["contracted"][i],
                       models={k: vals[i] for k, vals in meta["forecasts"].items()})
                  for i, v in enumerate(fc.values)],
        plan=[dict(month=r["month"], demand=float(next(v.value_m3 for v in fc.values if v.month.isoformat() == r["month"])),
                   stock_start=r["stock_start"], production=r["production"], stock_end=r["stock_end"],
                   shortage=r["shortage"], notes=r["notes"],
                   quarries=[{"id": int(q), "name": names[int(q)], "volume": v} for q, v in r["quarries"].items()])
              for r in plan.values()],
    )
    return out


def latest(db: Session, product_id: int) -> Forecast | None:
    return db.scalar(select(Forecast).where(Forecast.product_id == product_id).order_by(Forecast.id.desc()))


@router.get("", summary="Последний прогноз и план добычи по виду песка", dependencies=[Depends(require(*VIEW))])
def get_forecast(product_id: int, db: Session = Depends(get_db)):
    if db.get(Product, product_id) is None:
        raise HTTPException(404, "Вид песка не найден")
    return view(db, product_id, latest(db, product_id))


@router.post("/run", summary="Построить прогноз и план добычи")
def run(data: RunIn, db: Session = Depends(get_db), user=Depends(require(*VIEW))):
    ids = [data.product_id] if data.product_id else [p.id for p in db.scalars(select(Product).order_by(Product.id))]
    out = []
    for pid in ids:
        try:
            fc = svc.run(db, pid, data.horizon, data.model, user.id)
        except ValueError as e:
            raise HTTPException(422, str(e))
        out.append(fc)
    db.commit()
    return [view(db, f.product_id, f) for f in out]


@router.post("/{forecast_id}/approve", summary="Утвердить прогноз и план добычи")
def approve(forecast_id: int, db: Session = Depends(get_db), user=Depends(require(*APPROVE))):
    fc = db.get(Forecast, forecast_id)
    if fc is None:
        raise HTTPException(404, "Прогноз не найден")
    fc.approved_by, fc.approved_at = user.id, datetime.now(timezone.utc)
    db.commit()
    return view(db, fc.product_id, fc)


@router.get("/params", response_model=PlanParams, summary="Параметры плана добычи", dependencies=[Depends(require(*VIEW))])
def get_params(db: Session = Depends(get_db)):
    p = svc.plan_params(db)
    return PlanParams(safety_days=p["safety_days"], holding=p["holding"],
                      quarries=[QuarryParams(quarry_id=q, cap_per_shift=p["cap"][q], cost_m3=p["cost"][q]) for q in p["cap"]])


@router.put("/params", response_model=PlanParams, dependencies=[Depends(require(*APPROVE))])
def put_params(data: PlanParams, db: Session = Depends(get_db)):
    known = {q.id for q in db.scalars(select(Quarry))}
    if any(q.quarry_id not in known for q in data.quarries):
        raise HTTPException(422, "Карьер не найден")
    settings_store.set_plan_params(db, {"safety_days": data.safety_days, "holding": data.holding,
                                        "cap": {q.quarry_id: q.cap_per_shift for q in data.quarries},
                                        "cost": {q.quarry_id: q.cost_m3 for q in data.quarries}})
    db.commit()
    return get_params(db)
