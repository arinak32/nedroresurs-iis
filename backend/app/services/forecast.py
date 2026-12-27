"""Прогноз спроса на песок по месяцам и план добычи по карьерам.

Модели (для каждого вида песка отдельно):
  • сезонный наивный — продажи того же месяца год назад (базовая модель для сравнения);
  • SARIMA(0,1,1)(0,1,1)₁₂ на логарифме продаж — классическая модель сезонного ряда;
  • CatBoost — градиентный бустинг на дневных продажах обоих видов песка: месяц, день недели и года,
    продажи в те же дни год назад; прогноз дней суммируется по месяцам;
  • ансамбль — среднее трёх моделей.
Качество оценивается на истории: каждая модель несколько раз прогнозирует уже известные месяцы,
которых не видела при обучении; выбирается модель с наименьшей средней ошибкой в процентах (MAPE).

План добычи — задача линейного программирования (GLOP из OR-Tools): сколько добывать на каждом
карьере по месяцам, чтобы покрыть прогноз с учётом страхового запаса, не превысить вместимость
площадки и сменную производительность карьеров, при минимальных затратах на добычу и хранение.
"""
import json
import math
import warnings
from datetime import date, timedelta
from decimal import Decimal

import numpy as np
import pandas as pd
from sqlalchemy import Date, cast, func, select
from sqlalchemy.orm import Session

from ..config import settings
from ..models import Contract, Forecast, ForecastValue, MovementKind, PlanItem, Product, Quarry, StockMovement, StorageSite
from . import contracts as contract_svc
from . import settings_store, stock

MODEL_RU = {"naive": "Сезонный наивный", "sarima": "SARIMA", "catboost": "CatBoost", "ensemble": "Ансамбль"}
HORIZONS = (3, 6, 12)
BACKTEST_ORIGINS = (12, 9, 6)     # прогноз «из прошлого»: за 12, 9 и 6 месяцев до конца истории
INTERVAL_Z = 1.28                 # 80 %-й интервал
# рабочих смен в месяце с учётом воскресений, морозов (декабрь–февраль) и половодья (апрель)
WORK_SHIFTS = [18, 17, 22, 17, 25, 25, 26, 26, 25, 25, 23, 19]
SHORTAGE_PENALTY, SAFETY_PENALTY = 100_000.0, 5_000.0   # штрафы дороже любой добычи
MONTHS_RU = ["январь", "февраль", "март", "апрель", "май", "июнь", "июль", "август", "сентябрь", "октябрь",
             "ноябрь", "декабрь"]


# ───────────────────────── данные

def daily_sales(db: Session, product_id: int, until: date) -> pd.Series:
    """Отгрузки вида песка по дням (м³), включая самовывоз; пропущенные дни — нули."""
    site = stock.site_for_product(db, product_id)
    day = cast(func.timezone(settings.timezone, StockMovement.created_at), Date)
    rows = db.execute(select(day, func.sum(-StockMovement.volume_m3))
                      .where(StockMovement.site_id == site.id, StockMovement.kind == MovementKind.shipment)
                      .group_by(day)).all()
    if not rows:
        return pd.Series(dtype=float)
    s = pd.Series({pd.Timestamp(d): float(v) for d, v in rows}).sort_index()
    return s.reindex(pd.date_range(s.index.min(), pd.Timestamp(until)), fill_value=0.0)


def month_start(d: date, shift: int = 0) -> date:
    m = d.year * 12 + d.month - 1 + shift
    return date(m // 12, m % 12 + 1, 1)


# ───────────────────────── модели: каждая получает историю до cut и возвращает h месячных значений

def f_naive(monthly: pd.Series, h: int, **_) -> np.ndarray:
    y = monthly.values
    if len(y) < 12:
        return np.full(h, y.mean() if len(y) else 0.0)
    return np.array([y[len(y) - 12 + (i % 12)] for i in range(h)])


def f_sarima(monthly: pd.Series, h: int, **_) -> np.ndarray:
    from statsmodels.tsa.statespace.sarimax import SARIMAX
    if len(monthly) < 25:
        return f_naive(monthly, h)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        fit = SARIMAX(np.log1p(monthly.values), order=(0, 1, 1), seasonal_order=(0, 1, 1, 12)).fit(disp=False)
    return np.clip(np.expm1(fit.forecast(h)), 0, None)


def _features(s: pd.Series, product_id: int) -> pd.DataFrame:
    f = pd.DataFrame({"y": s})
    f["month"], f["dow"], f["doy"], f["product"] = s.index.month, s.index.day_of_week, s.index.day_of_year, product_id
    f["ly"] = np.log1p(s.rolling(15, center=True, min_periods=1).mean().shift(364))    # те же дни год назад
    f["ly28"] = np.log1p(s.rolling(28, min_periods=1).mean().shift(364))
    return f


FEATURES = ["month", "dow", "doy", "product", "ly", "ly28"]


def f_catboost(monthly: pd.Series, h: int, *, cut: pd.Timestamp, daily: dict[int, pd.Series], product_id: int,
               iterations: int = 400, **_) -> np.ndarray:
    from catboost import CatBoostRegressor
    train = pd.concat([_features(s, p)[lambda f: f.index < cut].dropna() for p, s in daily.items()])
    if len(train) < 200:
        return f_naive(monthly, h)
    model = CatBoostRegressor(iterations=iterations, depth=5, learning_rate=0.05, verbose=False, random_seed=1,
                              cat_features=["dow", "product"], thread_count=2, allow_writing_files=False)
    model.fit(train[FEATURES], np.log1p(train.y) - train.ly)   # цель — отношение к прошлому году
    days = pd.date_range(cut, cut + pd.DateOffset(months=h) - pd.Timedelta(days=1))
    s = daily[product_id]
    ext = s[s.index < cut].reindex(s[s.index < cut].index.union(days), fill_value=0.0)
    f = _features(ext, product_id).loc[days]
    pred = np.expm1(model.predict(f[FEATURES]) + f.ly.fillna(np.log1p(s[s.index < cut].tail(28).mean())))
    return pd.Series(np.clip(pred, 0, None), index=days).resample("MS").sum().values[:h]


MODELS = {"naive": f_naive, "sarima": f_sarima, "catboost": f_catboost}


def forecast_all(monthly: pd.Series, h: int, ctx: dict) -> dict[str, np.ndarray]:
    out = {name: fn(monthly, h, **ctx) for name, fn in MODELS.items()}
    out["ensemble"] = (out["naive"] + out["sarima"] + out["catboost"]) / 3
    return out


def backtest(monthly: pd.Series, daily: dict, product_id: int, h: int, iterations: int) -> dict[str, dict]:
    """Ошибки моделей на известных месяцах: MAE (тыс. м³), MAPE (%) и знаковые ошибки для интервала."""
    errors = {name: [] for name in MODEL_RU}
    for k in BACKTEST_ORIGINS:
        if len(monthly) - k < 13:
            continue
        cut_i = len(monthly) - k
        train, test = monthly.iloc[:cut_i], monthly.iloc[cut_i:cut_i + min(h, k)]
        ctx = dict(cut=monthly.index[cut_i], daily=daily, product_id=product_id, iterations=iterations)
        for name, f in forecast_all(train, len(test), ctx).items():
            for fc, act in zip(f, test.values):
                if act > 0:
                    errors[name].append((fc - act, (fc - act) / act))
    out = {}
    for name, e in errors.items():
        if not e:
            continue
        abs_e = [abs(a) for a, _ in e]
        pct = [p for _, p in e]
        out[name] = dict(mae=round(float(np.mean(abs_e)) / 1000, 2), mape=round(float(np.mean(np.abs(pct))) * 100, 1),
                         spread=float(np.std(pct)), n=len(e))
    return out


# ───────────────────────── известный спрос по договорам

def contracted(db: Session, product_id: int, months: list[date], today: date) -> list[float]:
    """Остаток невывезенного объёма действующих договоров, равномерно по оставшимся месяцам договора."""
    out = [0.0] * len(months)
    for c in db.scalars(select(Contract).where(Contract.product_id == product_id, Contract.date_to >= today)):
        left = float(c.volume_m3 - contract_svc.shipped_m3(db, c.id))
        if left <= 0:
            continue
        span = [month_start(max(c.date_from, today), i) for i in range(60)]
        span = [m for m in span if m <= c.date_to]
        per = left / max(len(span), 1)
        for i, m in enumerate(months):
            if m in span:
                out[i] += per
    return out


# ───────────────────────── план добычи (линейное программирование)

def plan_params(db: Session) -> dict:
    return settings_store.get_plan_params(db, [q.id for q in db.scalars(select(Quarry).order_by(Quarry.id))])


def balance(prod: dict[int, float], params: dict, shifts: int) -> dict[int, int]:
    """У карьеров с одинаковой себестоимостью решение не единственное: делим их общий объём
    пропорционально сменной производительности, чтобы не нагружать один карьер."""
    out: dict[int, float] = {}
    groups: dict[float, list[int]] = {}
    for q in prod:
        groups.setdefault(params["cost"][q], []).append(q)
    for qs in groups.values():
        total, cap = sum(prod[q] for q in qs), sum(params["cap"][q] for q in qs)
        for q in qs:
            out[q] = min(total * params["cap"][q] / cap, params["cap"][q] * shifts)
    return {q: int(round(v / 10) * 10) for q, v in out.items()}


def production_plan(demand: list[float], months: list[date], start_stock: float, capacity: float,
                    quarries: list[Quarry], params: dict) -> list[dict]:
    """Минимум затрат на добычу и хранение при покрытии спроса и страхового запаса."""
    from ortools.linear_solver import pywraplp
    solver = pywraplp.Solver.CreateSolver("GLOP")
    inf = solver.infinity()
    n = len(months)
    x = {(q.id, t): solver.NumVar(0, params["cap"][q.id] * WORK_SHIFTS[months[t].month - 1], f"x{q.id}_{t}")
         for q in quarries for t in range(n)}
    s = [solver.NumVar(0, capacity, f"s{t}") for t in range(n)]          # остаток на конец месяца
    short = [solver.NumVar(0, inf, f"short{t}") for t in range(n)]       # непокрытый спрос
    gap = [solver.NumVar(0, inf, f"gap{t}") for t in range(n)]           # недобор страхового запаса
    for t in range(n):
        prev = start_stock if t == 0 else s[t - 1]
        solver.Add(s[t] == prev + sum(x[q.id, t] for q in quarries) - demand[t] + short[t])
        nxt = demand[t + 1] if t + 1 < n else demand[t]
        solver.Add(s[t] + gap[t] >= min(params["safety_days"] / 30 * nxt, capacity))
    solver.Minimize(sum(params["cost"][q.id] * x[q.id, t] for q in quarries for t in range(n))
                    + sum(params["holding"] * s[t] + SHORTAGE_PENALTY * short[t] + SAFETY_PENALTY * gap[t] for t in range(n)))
    if solver.Solve() != pywraplp.Solver.OPTIMAL:
        raise RuntimeError("План добычи не рассчитан")
    rows, stock_start = [], start_stock
    for t, m in enumerate(months):
        prod = balance({q.id: x[q.id, t].solution_value() for q in quarries}, params, WORK_SHIFTS[m.month - 1])
        notes = []
        if m.month in (12, 1, 2):
            notes.append("морозы — меньше рабочих смен")
        if m.month == 4:
            notes.append("половодье — около 7 дней без добычи")
        if s[t].solution_value() >= capacity - 1:
            notes.append("площадка заполнена")
        if short[t].solution_value() > 1:
            notes.append(f"не хватает мощности карьеров: {round(short[t].solution_value()):,} м³".replace(",", " "))
        rows.append(dict(month=m, stock_start=round(stock_start), production=sum(prod.values()), quarries=prod,
                         stock_end=round(s[t].solution_value()), shortage=round(short[t].solution_value()), notes=notes))
        stock_start = s[t].solution_value()
    return rows


# ───────────────────────── запуск

def run(db: Session, product_id: int, horizon: int = 6, model: str = "auto", user_id: int | None = None,
        today: date | None = None, iterations: int = 400) -> Forecast:
    today = today or date.today()
    if horizon not in HORIZONS:
        raise ValueError("Горизонт — 3, 6 или 12 месяцев")
    if model != "auto" and model not in MODEL_RU:
        raise ValueError("Неизвестная модель")
    first = month_start(today)                         # текущий месяц ещё не закончился — его тоже прогнозируем
    products = [p.id for p in db.scalars(select(Product).order_by(Product.id))]
    daily = {p: daily_sales(db, p, first - timedelta(days=1)) for p in products}
    monthly = daily[product_id].resample("MS").sum() if len(daily[product_id]) else pd.Series(dtype=float)
    if len(monthly) < 13:
        raise ValueError("Для прогноза нужна история продаж минимум за 13 месяцев")
    metrics = backtest(monthly, daily, product_id, horizon, iterations)
    chosen = model if model != "auto" else min(metrics, key=lambda k: metrics[k]["mape"])
    ctx = dict(cut=pd.Timestamp(first), daily=daily, product_id=product_id, iterations=iterations)
    forecasts = forecast_all(monthly, horizon, ctx)
    months = [month_start(first, i) for i in range(horizon)]
    floor = contracted(db, product_id, months, today)
    value = [max(float(v), f) for v, f in zip(forecasts[chosen], floor)]
    q = min(max(INTERVAL_Z * metrics[chosen]["spread"], 0.05), 0.6)

    # план: текущий месяц частично прошёл — остаток уменьшаем на ожидаемые продажи оставшихся дней
    site = stock.site_for_product(db, product_id)
    quarries = list(db.scalars(select(Quarry).where(Quarry.site_id == site.id).order_by(Quarry.id)))
    days_in = (month_start(first, 1) - first).days
    left_share = (days_in - today.day + 1) / days_in
    start_stock = max(float(stock.site_volume(db, site.id)) - value[0] * left_share, 0.0)
    params = plan_params(db)
    plan = production_plan(value[1:], months[1:], start_stock, float(site.capacity_m3), quarries, params) if horizon > 1 else []

    fc = Forecast(product_id=product_id, model_name=chosen, mae=Decimal(str(metrics[chosen]["mae"])),
                  mape=Decimal(str(metrics[chosen]["mape"])))
    fc.metrics_json = json.dumps(dict(
        horizon=horizon, auto=model == "auto", chosen=chosen,
        models={k: {kk: v[kk] for kk in ("mae", "mape", "n")} for k, v in metrics.items()},
        forecasts={k: [round(float(x)) for x in v] for k, v in forecasts.items()}, contracted=[round(f) for f in floor],
        current_stock=round(float(stock.site_volume(db, site.id))), start_stock=round(start_stock),
        params={"safety_days": params["safety_days"], "holding": params["holding"]}, created_by=user_id,
        plan=[{**r, "month": r["month"].isoformat(), "quarries": {str(k): v for k, v in r["quarries"].items()}} for r in plan],
    ), ensure_ascii=False)
    plan_by_month = {r["month"]: r for r in plan}
    for m, v in zip(months, value):
        r = plan_by_month.get(m)
        fc.values.append(ForecastValue(month=m, value_m3=Decimal(round(v)), lower_m3=Decimal(round(v * (1 - q))),
                                       upper_m3=Decimal(round(v * (1 + q))),
                                       plan_m3=Decimal(r["production"]) if r else None))
        for qid, vol in (r["quarries"].items() if r else []):
            fc.plan_items.append(PlanItem(quarry_id=qid, month=m, volume_m3=Decimal(vol)))
    db.add(fc)
    db.flush()
    return fc
