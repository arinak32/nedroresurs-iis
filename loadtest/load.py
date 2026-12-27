"""Нагрузочная проверка: N сотрудников офиса и водителей одновременно работают с системой.

Каждый виртуальный пользователь входит под своей ролью и по кругу открывает экраны, как в рабочий день:
менеджер — «Обзор», заказы, рейсы, клиенты, расчёт цены; бухгалтер — документы; водитель — свои рейсы.
Между действиями — пауза 0,5–1,5 с (время на чтение экрана); --think 0 даёт предельную нагрузку.

    python loadtest/load.py --url http://localhost:8000 --users 50 --seconds 60 --password …
"""
import argparse
import asyncio
import random
import statistics
import time
from collections import defaultdict
from datetime import date, timedelta

import httpx

TOMORROW = (date.today() + timedelta(days=1)).isoformat()
SCENARIOS = {
    "manager": ["/api/dashboard", "/api/dashboard/sidebar", "/api/orders?limit=50", f"/api/route-plans?plan_date={TOMORROW}",
                "/api/clients/summary", "/api/stock", "/api/orders/quote?product_id=1&volume_m3=60&method=delivery&address_id=1"],
    "director": ["/api/dashboard", "/api/forecast?product_id=1", "/api/contracts", "/api/vehicles"],
    "buh": ["/api/documents?limit=50", "/api/dashboard/sidebar", "/api/orders?limit=50"],
    "driver1": ["/api/trips/my"],
}
MIX = ["manager"] * 4 + ["director"] * 2 + ["buh"] * 2 + ["driver1"] * 2   # доли ролей среди пользователей


async def user(client: httpx.AsyncClient, login: str, password: str, until: float, think: float, stats: dict, delay: float):
    await asyncio.sleep(delay)        # пользователи входят постепенно, как в начале смены, а не в одну секунду
    r = await client.post("/api/auth/login", data={"username": login, "password": password})
    r.raise_for_status()
    h = {"Authorization": f"Bearer {r.json()['access_token']}"}
    urls = SCENARIOS[login]
    while time.perf_counter() < until:
        url = random.choice(urls)
        t0 = time.perf_counter()
        try:
            resp = await client.get(url, headers=h)
            ok = resp.status_code < 400
        except httpx.HTTPError:
            ok = False
        stats[url.split("?")[0]].append(((time.perf_counter() - t0) * 1000, ok))
        if think:
            await asyncio.sleep(random.uniform(0.5 * think, 1.5 * think))


def pct(values: list[float], p: float) -> float:
    s = sorted(values)
    return s[min(len(s) - 1, int(round(p / 100 * (len(s) - 1))))]


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://localhost:8000")
    ap.add_argument("--users", type=int, default=50)
    ap.add_argument("--seconds", type=int, default=60)
    ap.add_argument("--think", type=float, default=1.0, help="средняя пауза между действиями, с")
    ap.add_argument("--password", required=True)
    ap.add_argument("--ramp", type=float, default=15, help="за сколько секунд входят все пользователи")
    a = ap.parse_args()
    stats: dict[str, list] = defaultdict(list)
    limits = httpx.Limits(max_connections=a.users, max_keepalive_connections=a.users)
    async with httpx.AsyncClient(base_url=a.url, timeout=30, limits=limits) as client:
        until = time.perf_counter() + a.ramp + a.seconds
        await asyncio.gather(*(user(client, MIX[i % len(MIX)], a.password, until, a.think, stats, a.ramp * i / a.users)
                               for i in range(a.users)))
    allv = [v for rows in stats.values() for v in rows]
    a.seconds += a.ramp / 2           # средняя длительность работы одного пользователя с учётом входа
    print(f"Пользователей: {a.users}, длительность {a.seconds:.0f} с, пауза {a.think} с")
    print(f"Запросов: {len(allv)}, в секунду: {len(allv) / a.seconds:.1f}, ошибок: {sum(1 for _, ok in allv if not ok)}")
    print(f"{'Адрес':32} {'запр.':>6} {'медиана':>8} {'95 %':>8} {'макс.':>8}  (мс)")
    for url, rows in sorted(stats.items()):
        ms = [m for m, _ in rows]
        print(f"{url:32} {len(ms):6} {statistics.median(ms):8.0f} {pct(ms, 95):8.0f} {max(ms):8.0f}")
    ms = [m for m, _ in allv]
    print(f"{'ВСЕГО':32} {len(ms):6} {statistics.median(ms):8.0f} {pct(ms, 95):8.0f} {max(ms):8.0f}")


if __name__ == "__main__":
    asyncio.run(main())
