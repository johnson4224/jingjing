from __future__ import annotations

from dataclasses import dataclass
from typing import List, Tuple

LatLng = Tuple[float, float]


@dataclass(frozen=True)
class MapNode:
    name: str
    lat: float
    lng: float
    minutes: int
    label: str = ""


DEFAULT_CITY_CENTER: dict[str, LatLng] = {
    "合肥": (31.8206, 117.2290),
    "北京": (39.9042, 116.4074),
    "上海": (31.2304, 121.4737),
    "广州": (23.1291, 113.2644),
    "深圳": (22.5431, 114.0579),
    "杭州": (30.2741, 120.1551),
    "南京": (32.0603, 118.7969),
    "武汉": (30.5928, 114.3055),
}


def city_center(city: str) -> LatLng:
    city = (city or "").strip()
    for key, value in DEFAULT_CITY_CENTER.items():
        if key in city:
            return value
    return DEFAULT_CITY_CENTER["合肥"]


def _time_label(minutes: int) -> str:
    h = 7 + minutes // 60
    m = minutes % 60
    return f"{h:02d}:{m:02d}"


def build_demo_route(city: str, go_out: str, calendar: str, inventory: str) -> List[MapNode]:
    lat, lng = city_center(city)
    out = "出门" in (go_out or "") and not any(x in (go_out or "") for x in ["不", "否", "不用", "不出"])
    active = any(x in (calendar or "") for x in ["开会", "客户", "通勤", "上班", "见面", "运动", "出差"])
    dinner_hint = any(x in (inventory or "") for x in ["鸡蛋", "牛奶", "番茄", "鸡胸肉", "青菜", "米", "面"])

    minutes = 0
    route = []

    def add(name, dlat, dlng, span):
        nonlocal minutes, lat, lng
        route.append(MapNode(name, lat + dlat, lng + dlng, minutes, label=f"{_time_label(minutes)} {name}"))
        minutes += span

    add("家", 0.0, 0.0, 45)
    add("早餐", 0.0025, 0.002, 45)

    if out or active:
        add("通勤", 0.010, 0.008, 35)
        add("日程地点", 0.016, 0.012, 180)
    else:
        add("居家工作", 0.004, 0.003, 180)

    if dinner_hint:
        add("晚餐", -0.004, 0.004, 60)
    else:
        add("晚餐", -0.005, 0.002, 60)

    add("回家", 0.0, 0.0, 40)
    return route


def interpolate_route(points: List[MapNode], steps_per_segment: int = 30) -> List[LatLng]:
    if len(points) < 2:
        return [(p.lat, p.lng) for p in points]
    coords: List[LatLng] = []
    for i in range(len(points) - 1):
        a = points[i]
        b = points[i + 1]
        for step in range(steps_per_segment):
            t = step / float(steps_per_segment)
            coords.append((a.lat + (b.lat - a.lat) * t, a.lng + (b.lng - a.lng) * t))
    coords.append((points[-1].lat, points[-1].lng))
    return coords


def route_bounds(points: List[MapNode]) -> Tuple[float, float, float, float]:
    lats = [p.lat for p in points]
    lngs = [p.lng for p in points]
    return min(lats), max(lats), min(lngs), max(lngs)


def fit_to_bounds(lat: float, lng: float, bounds: Tuple[float, float, float, float], width: float, height: float, pad: float = 28.0) -> Tuple[float, float]:
    min_lat, max_lat, min_lng, max_lng = bounds
    lat_span = max(max_lat - min_lat, 0.001)
    lng_span = max(max_lng - min_lng, 0.001)
    scale_x = (width - pad * 2) / lng_span
    scale_y = (height - pad * 2) / lat_span
    scale = min(scale_x, scale_y)
    x = pad + (lng - min_lng) * scale
    y = pad + (lat - min_lat) * scale
    return x, y
