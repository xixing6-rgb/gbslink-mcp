"""Bind the standalone SEDU solver to its fresh native input before starting it."""

from __future__ import annotations

from hashlib import sha256

from defusedxml import ElementTree as ET
from defusedxml.common import DefusedXmlException

import bridge as b
import handoff as h
from noise_data import area_input, check, count, number, one, round_to, values

MODEL = "噪声计算模型数据.xml"


def parse(raw, expected_area):
    check(0 < len(raw) <= 25_000_000, "声环境求解输入过大或为空")
    try:
        root = ET.fromstring(
            raw.decode("gb18030" if b"GB2312" in raw[:100].upper() else "utf-8-sig"), forbid_dtd=True
        )
    except (UnicodeError, ET.ParseError, DefusedXmlException, LookupError) as e:
        raise ValueError("无法读取声环境求解输入") from e
    check(root.tag == "噪声项目", "声环境求解输入类型不符")
    opts = one(root, "全局设置")
    for key, val in (
        ("平面网格点离地高度", 1.5),
        ("平面网格水平间距", 20),
        ("立面网格水平间距", 3),
        ("建筑物达标统计方式", 0),
        ("地面高度", 0),
    ):
        check(number(one(opts, key).text) == val, "声环境原生网格、标高或沿线统计条件不符")
    region = one(root, "计算区域")
    rows = [values(v, 3) for v in region.findall("点坐标")]
    count(region, "顶点数", rows)
    x, y, z = [sorted(set(v)) for v in zip(*rows)]
    check(
        len(rows) == len(set(rows)) == 4
        and len(x) == len(y) == 2
        and z == [0]
        and all(a[0] == c[0] or a[1] == c[1] for a, c in zip(rows, rows[1:] + rows[:1])),
        "声环境算例边界不符",
    )
    area = round((x[1] - x[0]) * (y[1] - y[0]), 6)
    check(round_to(area, 100) == area_input(expected_area), "声环境求解输入与确认范围不符")
    buildings = {}
    for site in root.findall("建筑物"):
        name = one(site, "名称").text
        if name in ("未命名", "", None):
            continue
        check(name not in buildings and len(name) <= 64, "声环境参评名称重复或过长")
        buildings[name] = number(one(site, "高度").text)
        check(buildings[name] > 0, "声环境参评楼高度无效")
    check(0 < len(buildings) <= 4096, "声环境缺少可核对楼栋")
    return {"sha256": sha256(raw).hexdigest(), "area_m2": area, "heights": buildings}


def read(rec, process):
    p = b.SUITE / "SEDU2025" / "Noise" / MODEL
    check(
        p.resolve() == p and p.is_file() and 0 < p.stat().st_size <= 25_000_000,
        "未找到本次声环境原生求解输入",
    )
    mark = b.BASE / "studies" / b.valid(rec["run"]) / "sound-area.once"
    check(mark.resolve() == mark and mark.is_file(), "未确认本次计算范围回执")
    stamp = mark.stat().st_mtime
    check(
        rec["noise_started"] - 0.1 <= stamp <= process[1] + 0.1
        and stamp - 0.1 <= p.stat().st_mtime <= process[1] + 0.1
        and process[1] - p.stat().st_mtime <= 10,
        "声环境求解输入并非本次计算",
    )
    q = parse(p.read_bytes(), rec["noise_area_m2"])
    check(h.digest(p) == q["sha256"], "声环境求解输入在复核期间变化")
    return q


def compare(q, summary):
    check(
        summary["area_m2"] == q["area_m2"]
        and q["heights"] == {k: v["height_m"] for k, v in summary["buildings"].items()},
        "原生求解输入与结果的计算范围、楼栋或高度不符",
    )
