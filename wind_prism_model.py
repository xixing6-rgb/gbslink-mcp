"""Data-only input for outdoor comparisons. +X east, +Y north, +Z up, lengths in m."""

from __future__ import annotations

import math

from shapely import Polygon

from light_model import (
    MODEL_NAME,
    RESERVED,
    array,
    decode,
    label,
    number,
    read_bytes,
    xyz,
)
from verify_package import ensure

SCHEMA = "GBSLink.wind/1"
ROLE = "offscreen_wind_v1"
FLAGS = dict(
    module="VENT",
    mode="offline_project_wind",
    native_verified=False,
    simulation_verified=False,
    compliance_verified=False,
)
PITCHES = {"screen": 1.3, "refine": 2.6 / 3, "detail": 0.65}
DIRECTIONS = {"W": (1, 0), "E": (-1, 0), "S": (0, 1), "N": (0, -1)}
NOTE = (
    "斯维尔 VENT 随附求解器的独立试算。定常、均匀来流，薄片及挡片按不透风处理。"
    "不代表现场气候、CAD 原生计算、规范判定或织物实际性能。"
)
BYTES = 1_000_000


def settings(wind_from, speed_m_s, preset, iteration_cap, section_y_m):
    ensure(type(wind_from) is str and wind_from in DIRECTIONS, "来流方向用 W、E、S 或 N 表示风从何方吹来")
    ensure(number(speed_m_s, 1, 12), "风速须为 1 至 12 m/s")
    ensure(type(preset) is str and preset in PITCHES, "风场网格档为 screen、refine 或 detail")
    ensure(type(iteration_cap) is int and 2 <= iteration_cap <= 3000, "迭代上限须为 2 至 3000 的整数")
    ensure(number(section_y_m, -62, 62), "东西剖面的 Y 坐标须在 ±62 m 内")
    return dict(
        wind_from=wind_from,
        speed_m_s=float(speed_m_s),
        preset=preset,
        iteration_cap=iteration_cap,
        section_y_m=float(section_y_m),
    )


def fields(item, keys):
    ensure(type(item) is dict and set(item) == set(keys.split()), "JSON 字段不符合 GBSLink.wind/1")


def polygon(points):
    for xy in array(points, 3, 512):
        ensure(all(number(x, -62, 62) for x in array(xy, 2, 2)), "平面坐标须在 ±62 m 内")
    poly = Polygon(points)
    ensure(
        poly.is_valid and poly.area >= 0.05 and len(set(map(tuple, points))) == len(points),
        "轮廓须为不自交的简单多边形，请移除重复点",
    )
    return len(points)


def wall(v, panel):
    a, b, c, d, lo, hi = array(v, 6, 6)
    ensure(
        all(number(q, -62, 62) for q in (a, b, c, d))
        and math.hypot(c - a, d - b) >= 0.25
        and number(lo, -0.6, 16)
        and number(hi, lo + 0.15, 16.6),
        "挡片端点或高度超出有效范围",
    )
    if panel:
        ensure(a == c or b == d, "对照挡片请沿 X 或 Y 轴布置，以便各方案共用贴合端点的网格")
    return (*min((a, b), (c, d)), *max((a, b), (c, d)), lo, hi)


def check_model(d):
    fields(d, "schema units prisms plates walls terrain variants zones")
    ensure(d["schema"] == SCHEMA and d["units"] == "m", "模型版本或单位不符，坐标须为米，+Y 北、+Z 上")
    total = 0
    for v in array(d["prisms"], 1, 200):
        lo, hi, xy = array(v, 3, 3)
        ensure(
            number(lo, -0.6, 16) and number(hi, lo + 0.15, 16.6), "体量高度须在 -0.6 至 16.6 m 内且顶高于底"
        )
        total += polygon(xy)
    for key, count, lo, hi in (("plates", 320, 0.6, 16.6), ("terrain", 16, -0.6, -0.15)):
        for v in array(d[key], 0, count):
            z, xy = array(v, 2, 2)
            ensure(number(z, lo, hi), "水平薄片或下沉区高度不合要求")
            if key == "terrain":
                ensure(abs(round(z / 0.15) * 0.15 - z) < 1e-7, "下沉区按 0.15 m 分档，最深 0.60 m")
            total += polygon(xy)
    ensure(total <= 24000, "多边形顶点总数过多")
    existing = [wall(v, False) for v in array(d["walls"], 0, 200)]
    ensure(len(existing) == len(set(existing)), "基础墙片重复")
    seen = set()
    variants = {}
    unique = set()
    for case in array(d["variants"], 1, 4):
        fields(case, "name walls")
        name = label(case["name"], seen)
        panels = [wall(v, True) for v in array(case["walls"], 0, 12)]
        key = tuple(sorted(panels))
        ensure(
            len(set(panels)) == len(panels)
            and not set(panels).intersection(existing)
            and key not in unique,
            "挡片或方案重复，请合并后再比较",
        )
        unique.add(key)
        variants[name] = len(panels)
    pts = set()
    zones = {}
    for group in array(d["zones"], 1, 8):
        fields(group, "name points")
        name = label(group["name"], seen)
        for p in array(group["points"], 1, 4000):
            x, y, z = xyz(p)
            ensure(max(abs(x), abs(y)) <= 62 and -0.6 < z <= 16.6, "测点坐标超出项目网格范围")
            pt = tuple(round(q, 6) for q in p)
            ensure(pt not in pts, "测点重复或间距小于坐标精度")
            pts.add(pt)
        zones[name] = len(group["points"])
    ensure(len(pts) <= 4000, "测点总数超过 4000")
    return {
        **{k: len(d[k]) for k in ("prisms", "plates", "walls", "terrain")},
        "variants": variants,
        "zones": zones,
        "total_probes": len(pts),
    }


def source(root, model):
    ensure(
        isinstance(model, str) and MODEL_NAME.fullmatch(model) and not RESERVED.fullmatch(model[:-5]),
        "请给出 models 下的普通 JSON 文件名，只用英文字母、数字、短横线和下划线",
    )
    raw = read_bytes(root / model, root, BYTES)
    return raw, check_model(decode(raw))
