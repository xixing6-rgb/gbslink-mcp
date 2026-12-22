"""Strict, metre-based, data-only model for comparable daylight runs."""

from __future__ import annotations

import hashlib
import json
import math
import re

from verify_package import ensure

SCHEMA = "GBSLink.daylight/1"
MODEL_BYTES = 12_000_000
# Number of ambient divisions, bounces. Both steps are retained in the receipt.
PRESETS = {"preview": (512, 3), "study": (2048, 5), "fine": (8192, 5), "deep": (8192, 7), "audit": (8192, 9)}
FLAGS = {
    "module": "DALI",
    "mode": "offline_daylight",
    "native_verified": False,
    "simulation_verified": False,
    "compliance_verified": False,
}
MODEL_NAME = re.compile(r"[A-Za-z0-9_-]{1,64}\.json")
LABEL = re.compile(r"[A-Za-z0-9一-鿿][A-Za-z0-9一-鿿 _·-]{0,11}")
RESERVED = re.compile(r"(?:AUX|NUL|CON|PRN|COM[0-9]|LPT[0-9])", re.I)


def one_key(pairs):
    obj = {}
    for k, v in pairs:
        ensure(k not in obj, "JSON 内有重复字段")
        obj[k] = v
    return obj


def decode(raw):
    ensure(0 < len(raw) <= MODEL_BYTES, "模型须为非空、最大 12 MB 的 UTF-8 JSON")
    try:
        return json.loads(raw.decode("utf-8-sig"), object_pairs_hook=one_key)
    except (UnicodeError, RecursionError, json.JSONDecodeError) as exc:
        raise ValueError("模型 JSON 编码、结构或嵌套深度错误") from exc


def plain(path, root):
    ensure(
        path.parent == root
        and root.resolve() == root
        and path.resolve() == path
        and path.is_file()
        and not path.is_symlink(),
        "数据须为指定目录中的常规文件",
    )
    return path


def read_bytes(path, root, limit=MODEL_BYTES):
    plain(path, root)
    ensure(0 < path.stat().st_size <= limit, "数据文件为空或超过大小限制")
    with path.open("rb") as f:
        raw = f.read(limit + 1)
    ensure(0 < len(raw) <= limit, "读取时文件大小异常")
    return raw


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def number(x, a, b):
    return type(x) in (int, float) and a <= x <= b


def settings(preset, latitude, target_pct):
    ensure(type(preset) is str and preset in PRESETS, "未知精度档")
    ensure(number(latitude, -60, 60) and number(target_pct, 0.1, 30), "纬度范围 ±60°，比较线范围 0.1 至 30%")
    ad, ab = PRESETS[preset]
    return {
        "preset": preset,
        "latitude": float(latitude),
        "target_pct": float(target_pct),
        "ad": ad,
        "ab": ab,
    }


def fields(d, names):
    ensure(type(d) is dict and set(d) == set(names.split()), "JSON 字段不符合 GBSLink.daylight/1")


def array(a, lo, hi):
    ensure(type(a) is list and lo <= len(a) <= hi, f"列表长度范围 {lo} 至 {hi}")
    return a


def xyz(v):
    ensure(
        type(v) is list and len(v) == 3 and all(number(x, -2000, 2000) for x in v),
        "坐标必须为 ±2000 m 内的有限三维数值",
    )
    return tuple(v)


def mesh(d, materials, allow_empty=False, *, vertex_ids=None, occupied=None):
    fields(d, "vertices triangles")
    v = array(d["vertices"], 0 if allow_empty else 3, 120000)
    fs = array(d["triangles"], 0 if allow_empty else 1, 180000)
    ensure(bool(v) == bool(fs), "空附加面也须使用空顶点表")
    coords = [xyz(p) for p in v]
    canonical = {} if vertex_ids is None else vertex_ids
    ids = [canonical.setdefault(p, len(canonical)) for p in coords]
    tris = set()
    used = set()
    for row in fs:
        ensure(
            type(row) is list and len(row) == 4 and all(type(i) is int for i in row),
            "每个三角面需要材料和三个顶点的整数索引",
        )
        m, a, b, c = row
        ensure(0 <= m < len(materials) and min(a, b, c) >= 0 and max(a, b, c) < len(v), "材料或顶点索引越界")
        key = tuple(sorted((ids[a], ids[b], ids[c])))
        ensure(key not in tris, "同一网格存在重复三角面")
        ensure(occupied is None or key not in occupied, "附加方案与基础网格存在重叠三角面")
        tris.add(key)
        used.add(m)
        x0, y0, z0 = coords[a]
        x, y, z = coords[b]
        i, j, k = coords[c]
        x -= x0
        y -= y0
        z -= z0
        i -= x0
        j -= y0
        k -= z0
        ensure(
            (y * k - z * j) ** 2 + (z * i - x * k) ** 2 + (x * j - y * i) ** 2 >= 4e-16, "三角面退化或过小"
        )
    return len(fs), used, max((p[2] for p in coords), default=-2000), tris


def label(name, seen):
    ensure(
        type(name) is str and LABEL.fullmatch(name) and name.strip() == name and name.casefold() not in seen,
        "方案和区域需有不同的短名称，限 12 个汉字、字母或数字，可含空格、点号 ·、下划线和短横线",
    )
    seen.add(name.casefold())
    return name


def check_model(d):
    fields(d, "schema units materials base variants zones outdoor")
    ensure(d["schema"] == SCHEMA and d["units"] == "m", "模型版本或单位不符，坐标须为米，+Y 北、+Z 上")
    materials = array(d["materials"], 1, 48)
    for pair in materials:
        kind, x = array(pair, 2, 2)
        ensure(
            (kind == "diffuse" and number(x, 0, 0.95)) or (kind == "glass" and number(x, 0.01, 0.91)),
            "漫反射率范围 0 至 0.95，单片玻璃法向可见光透射比范围 0.01 至 0.91",
        )
    ids = {}
    n, used, zmax, original = mesh(d["base"], materials, vertex_ids=ids)
    ensure(any(materials[m][0] == "glass" for m in used), "室内基础网格至少要有一片透光玻璃")
    variants = {}
    names = set()
    for var in array(d["variants"], 1, 6):
        fields(var, "name mesh")
        name = label(var["name"], names)
        f, _, z, _ = mesh(var["mesh"], materials, True, vertex_ids=ids, occupied=original)
        ensure(n + f <= 180000, "单方案含基础面不能超过 18 万个三角面")
        variants[name] = f
        zmax = max(zmax, z)
    groups = {}
    points = set()
    for which, lo, hi, maxpoints in (("zones", 1, 4, 1200), ("outdoor", 0, 4, 6000)):
        counts = {}
        for group in array(d[which], lo, hi):
            inside = which == "zones"
            fields(group, "name points spacing_m" if inside else "name points")
            name = label(group["name"], names)
            pts = array(group["points"], 1, maxpoints)
            if inside:
                step = group["spacing_m"]
                ensure(number(step, 0.05, 10), "室内网格间距须为 0.05 到 10 m")
                x0, y0, z0 = xyz(pts[0])
                cells = set()
            for p in pts:
                x, y, z = xyz(p)
                q = (round(x, 6), round(y, 6), round(z, 6))
                ensure(q not in points, "测点重复或间距小于坐标精度")
                points.add(q)
                zmax = max(zmax, z)
                if inside:
                    a, b = (x - x0) / step, (y - y0) / step
                    cell = round(a), round(b)
                    ensure(
                        abs(z - z0) <= 1e-6
                        and abs(a - cell[0]) < 1e-5
                        and abs(b - cell[1]) < 1e-5
                        and cell not in cells,
                        "每个室内分区须为同高度、等间距、无重复的正交网格，可以缺格",
                    )
                    cells.add(cell)
            counts[name] = len(pts)
        ensure(sum(counts.values()) <= maxpoints, "室内或室外合计点数超限")
        groups[which] = counts
    return {
        "base_triangles": n,
        "variant_triangles": variants,
        "materials": len(materials),
        **groups,
        "reference_z_m": zmax + 10.0,
    }


def source(root, model):
    ensure(
        isinstance(model, str) and MODEL_NAME.fullmatch(model) and not RESERVED.fullmatch(model[:-5]),
        "请给出 models 下的普通 JSON 文件名，只用英文字母、数字、短横线和下划线",
    )
    raw = read_bytes(root / model, root)
    return raw, check_model(decode(raw))


def results_of(floats, cut):
    import statistics

    ensure(len(floats) > 0 and all(math.isfinite(v) and v >= 0 for v in floats), "采光读数异常")
    count = sum(v >= cut for v in floats)
    return {
        "n": len(floats),
        "mean": statistics.fmean(floats),
        "median": statistics.median(floats),
        "minimum": min(floats),
        "maximum": max(floats),
        "count": count,
        "share_pct": 100 * count / len(floats),
    }
