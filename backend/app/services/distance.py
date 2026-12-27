"""Источник расстояний — шаблон «Стратегия» (рисунок 2.12).

По умолчанию расстояние по дорогам оценивается по прямой с коэффициентом извилистости 1,3.
Если задан адрес сервера OSRM (переменная OSRM_URL), расстояние берётся по реальной дорожной
сети OpenStreetMap; при недоступности сервера система продолжает работать с оценкой по прямой.
"""
import json
import logging
import math
import urllib.request
from functools import lru_cache

from ..config import settings

ROAD_FACTOR = 1.3
log = logging.getLogger(__name__)


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


class HaversineProvider:
    name = "по прямой × 1,3"

    def distance_km(self, a: tuple[float, float], b: tuple[float, float]) -> float:
        return round(haversine_km(*a, *b) * ROAD_FACTOR, 1)


class OsrmProvider:
    name = "OSRM (дороги OpenStreetMap)"

    def __init__(self, url: str, fallback: HaversineProvider):
        self.url, self.fallback = url.rstrip("/"), fallback

    @lru_cache(maxsize=20000)
    def distance_km(self, a: tuple[float, float], b: tuple[float, float]) -> float:
        try:
            q = f"{self.url}/route/v1/driving/{a[1]},{a[0]};{b[1]},{b[0]}?overview=false"
            with urllib.request.urlopen(q, timeout=3) as r:
                data = json.load(r)
            return round(data["routes"][0]["distance"] / 1000, 1)
        except Exception as e:   # сервер недоступен — не останавливаем планирование
            log.warning("OSRM недоступен (%s), расстояние по прямой", e)
            return self.fallback.distance_km(a, b)


provider = OsrmProvider(settings.osrm_url, HaversineProvider()) if settings.osrm_url else HaversineProvider()
