"""Cross-check the two native CEEB operating-emissions calculation files and the Word report."""

from __future__ import annotations

import hashlib
import math
import re
from pathlib import Path

from defusedxml import ElementTree as ET


def folder(dwg):
    path = dwg.parent / ".gbs" / dwg.stem
    if path.resolve() != path or path.is_symlink() or path.parent.is_symlink():
        raise ValueError("碳排计算目录异常")
    return path


def require_empty(dwg):
    dest = folder(dwg)
    if dest.exists() and (not dest.is_dir() or any(dest.iterdir())):
        raise ValueError("碳排计算需要无旧结果的独立工作副本")


def _xml(path, since, tag):
    if path.resolve() != path or not path.is_file():
        raise ValueError("缺少同一副本的碳排数据")
    before = path.stat()
    if not 0 < before.st_size <= 2_000_000 or before.st_mtime < since - 2:
        raise ValueError("碳排数据早于本次计算、为空或过大")
    raw = path.read_bytes()
    if path.stat().st_mtime_ns != before.st_mtime_ns or len(raw) != before.st_size:
        raise ValueError("碳排数据仍在写入")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("gb18030")
    try:
        root = ET.fromstring(text, forbid_dtd=True)
    except (ET.ParseError, ValueError) as exc:
        raise ValueError("碳排 XML 损坏或包含不允许的声明") from exc
    if root.tag != tag or len(root) > 5000:
        raise ValueError("碳排数据格式不匹配")
    return root, hashlib.sha256(raw).hexdigest()


def number(text, positive=False):
    if not isinstance(text, str) or not re.fullmatch(
        r"[0-9]{1,12}(?:\.[0-9]{1,10})?", text.strip()
    ):
        raise ValueError("碳排数值缺失或格式异常")
    value = float(text)
    if positive and value <= 0:
        raise ValueError("碳排关键值为零，请检查负荷和能耗计算是否完成")
    return value


def _read_load(esr, nr):
    def field(tag, positive=True):
        seq = esr.findall(tag)
        if len(seq) != 1 or len(seq[0]):
            raise ValueError("碳排数据字段缺失或重复")
        return number(seq[0].text, positive)

    area = field("Area")
    carbon = field("E_TolCarbon")
    heat = field("HLI", False)
    cool = field("CLI", False)
    if not (heat + cool > 0 and field("E_Li") > 0):
        raise ValueError("负荷或照明数据未生成")
    rooms = {}
    if len(nr.findall("LightEx")) != 1 or not 1 <= len(nr.find("LightEx")) <= 500:
        raise ValueError("照明结果缺失或重复")
    for a in nr.find("LightEx"):
        kind = a.get("name", "").strip()
        count = a.get("SpCount", "")
        if (
            a.tag != "rmtp"
            or not kind
            or len(kind) > 80
            or kind in rooms
            or not re.fullmatch("[1-9][0-9]{0,5}", count)
        ):
            raise ValueError("照明房间类型或数量不明确")
        size = number(a.get("TolArea"), True)
        annual = number(a.get("EnPerArea"))
        monthly = [
            number(k) for k in a.get("MonthEnPerArea", "").removesuffix(",").split(",")
        ]
        if len(monthly) != 12 or not math.isclose(
            sum(monthly), annual, abs_tol=0.0002, rel_tol=0.00002
        ):
            raise ValueError("照明分月数据无法与全年合计对应")
        rooms[kind] = {
            "count": int(count),
            "area_m2": size,
            "annual_kwh_m2": annual,
            "monthly_kwh_m2": monthly,
        }
    return {
        "area_m2": area,
        "lifetime_tco2": carbon,
        "hli": heat,
        "cli": cool,
        "lighting_kwh": sum(r["area_m2"] * r["annual_kwh_m2"] for r in rooms.values()),
        "rooms": rooms,
    }


def check_file(path):
    """Structural screening only. A standalone file is not a matched result pair."""
    ext = path.suffix.lower()
    root, _ = _xml(path, 0, "ResRoot" if ext == ".nr" else "Root")
    if ext == ".nr":
        if len(root.findall("LightEx")) != 1 or not root.findall("LightEx/rmtp"):
            raise ValueError("文件缺少月照明数据")
        for item in root.findall("LightEx/rmtp"):
            values = [
                number(x)
                for x in item.get("MonthEnPerArea", "").removesuffix(",").split(",")
            ]
            if len(values) != 12 or not math.isclose(
                sum(values),
                number(item.get("EnPerArea")),
                abs_tol=0.0002,
                rel_tol=0.00002,
            ):
                raise ValueError("照明分月数据无法与全年合计对应")
        return
    fields = {
        ".esr": ("Area", "E_TolCarbon", "HLI", "CLI"),
        ".beecres": ("AreaLights", "SpaceHeat", "SpaceCool", "Tolal"),
    }
    if ext not in fields:
        raise ValueError("不支持的碳排文件")
    for name in fields[ext]:
        if len(root.findall(name)) != 1:
            raise ValueError("碳排数据字段缺失或重复")
        number(root.findtext(name), name == "Area")


def read_pair(dwg, since=0):
    base = folder(Path(dwg))
    designs = list(base.glob("*_CEEB.esr"))
    if len(designs) != 1 or len(list(base.glob("*_CEEB_REF.esr"))) != 1:
        raise ValueError("需要唯一的设计和参照碳排结果")
    result = {"sources": {}}
    for key, suffix in (("design", ""), ("reference", "_REF")):
        prefix = designs[0].stem + suffix
        paths = [base / (prefix + x) for x in (".esr", ".nr")]
        data = []
        for path, tag in zip(paths, ("Root", "ResRoot")):
            xml, digest = _xml(path, since, tag)
            result["sources"][path.name] = digest
            data.append(xml)
        result[key] = _read_load(*data)
    a, b = result["design"], result["reference"]
    if (
        abs(a["area_m2"] - b["area_m2"]) > 0.01
        or a["rooms"].keys() != b["rooms"].keys()
        or any(
            a["rooms"][k]["count"] != b["rooms"][k]["count"]
            or abs(a["rooms"][k]["area_m2"] - b["rooms"][k]["area_m2"]) > 0.01
            for k in a["rooms"]
        )
    ):
        raise ValueError("设计和参照的面积或房间范围不同")
    return result


def project(pair, area, years):
    if (
        type(years) is not int
        or not 0 < years < 1000
        or type(area) not in (float, int)
        or not math.isfinite(area)
        or abs(pair["design"]["area_m2"] - area) > 0.01
    ):
        raise ValueError("碳排结果与原生面积或寿命不匹配")
    design, reference = (
        pair[k]["lifetime_tco2"] * 1000 / (years * pair[k]["area_m2"])
        for k in ("design", "reference")
    )
    return {
        "area_m2": pair["design"]["area_m2"],
        "life_years": years,
        "design_kgco2_m2_a": design,
        "reference_kgco2_m2_a": reference,
        "reduction_kgco2_m2_a": reference - design,
        "reduction_percent": 100 * (1 - design / reference),
    }


def compare_totals(totals, calculated):
    for key in ("design_kgco2_m2_a", "reference_kgco2_m2_a"):
        if (
            key not in totals
            or totals[key] <= 0
            or not math.isfinite(totals[key])
            or abs(totals[key] - calculated[key]) > 0.005001
        ):
            raise ValueError("碳排 Word 与两套原生计算的设计或参照强度不符")


def bound_pair(path, rec):
    """Re-check the same four files at each handoff without rewriting the receipt."""
    import handoff as h

    if h.digest(path) != rec["drawing_sha256"]:
        raise ValueError("碳排计算图纸已改变")
    pair = read_pair(path, rec["carbon_started"])
    if pair["sources"] != rec["carbon_sources"]:
        raise ValueError("碳排原始结果文件已变化")
    previous = rec["carbon_summary"]
    if previous != project(pair, previous["area_m2"], previous["life_years"]):
        raise ValueError("碳排计算回执不匹配")
    return pair


def confirm_report(path, rec, evidence):
    if rec.get("ceeb_book"):
        import carbon_books
        carbon_books.confirm(path,rec,evidence)
        return
    bound_pair(path, rec)
    compare_totals(evidence["carbon_totals"], rec["carbon_summary"])
    evidence["carbon_totals_checked"] = True
