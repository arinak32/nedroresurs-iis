from datetime import date

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Role
from ..security import require
from ..services import dashboard as svc

router = APIRouter(prefix="/api/dashboard", tags=["Обзор"])
OFFICE = (Role.director, Role.manager, Role.accountant, Role.lawyer, Role.mechanic, Role.admin)


@router.get("", summary="Показатели панели «Обзор»",
            dependencies=[Depends(require(Role.director, Role.manager, Role.accountant, Role.admin))])
def dashboard(day: date | None = None, db: Session = Depends(get_db)):
    return svc.build(db, day)


@router.get("/sidebar", summary="Карточка «Сегодня» и числа на пунктах меню", dependencies=[Depends(require(*OFFICE))])
def sidebar(db: Session = Depends(get_db)):
    t = svc.today_summary(db, date.today())
    return {"today": {k: t[k] for k in ("delivered", "trips_total", "km", "shipped_m3")}, "badges": svc.badges(db)}
