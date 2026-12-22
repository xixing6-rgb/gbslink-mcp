"""Labelled, unit-sensitive Word checks for the residential CEEB 2025 report chooser."""

from __future__ import annotations

import math
import re

from report_content import _W, _cell, _number, _plain
from report_content import carbon as carbon_summary

TITLES = {
    "lifecycle": "建筑碳排放报告书",
    "renewable": "建筑可再生能源利用报告书",
    "energy": "建筑全能耗报告书",
}
ERROR = "住宅报告类型、数据表标题、顺序、单位或数值与本次计算不一致"
BOOK_ERROR = "ceeb_book 仅用于 CEEB 的全新住宅计算，可选 lifecycle、renewable、energy"
LABELS = ["建筑材料生产", "建筑材料运输", "建筑建造", "建筑拆除", "运行·直接", "运行·间接", "全生命周期"]


def validate(module, calculate, book):
    if type(book) is not str or (book and (module != "CEEB" or calculate is not True or book not in TITLES)):
        raise ValueError(BOOK_ERROR)


def check(truth):
    if not truth:
        raise ValueError(ERROR)


def source(run, rec):
    from pathlib import Path

    import handoff as h
    import native_report
    from carbon_scope import REPORTS

    original = rec.get("report", {})
    book = rec["ceeb_book"]
    validate(rec.get("module"), rec.get("calculate"), book)
    check(
        rec.get("run") == run
        and rec.get("state") == "exported"
        and rec.get("export_verified") is True
        and original.get("carbon_totals_checked") is True
        and original.get("ceeb_book") == book
        and rec.get("command") == "LJ_TPJS"
        and rec.get("stages") == ["LJ_TPJS", "计算设置", "输出报告", REPORTS[book][1]]
    )
    path = h.case_path("CEEB", rec["drawing"])
    doc = Path(original["path"])
    folder = native_report.n.ROOT / run
    check(
        doc == folder / "CEEB.docx"
        and doc.resolve() == doc
        and all(
            (folder / ("ceeb-" + part + ".once")).is_file()
            for part in ("send", "load", "scope", "scope-report", "scope-choose", "scope-save", "result")
        )
    )
    current = native_report.verify(doc, "CEEB")
    survey = confirm(path, rec, current)
    check(
        h.digest(doc) == original["sha256"] == current["sha256"]
        and original["carbon_totals"] == current["carbon_totals"]
        and current["carbon_project"] == original["carbon_project"]
    )
    description = "住宅原生报告与设计数据复核。无参照建筑，不计算降碳比例或合规结论。"
    result = {
        "module": "CEEB",
        "state": "carbon_checked",
        "report_run": run,
        "ceeb_book": book,
        "title": TITLES[book],
        "word_sha256": current["sha256"],
        "drawing_sha256": rec["drawing_sha256"],
        "sources": survey["sources"],
        "simulation_verified": False,
        "project": current["carbon_project"],
        "area_m2": survey["design"]["area_m2"],
        "life_years": survey["years"],
        "data": current["carbon_totals"],
        "warnings": current["report_warnings"],
        "description": description,
    }
    return result, survey


def csv_content(result, table):
    book = result["ceeb_book"]
    values = result["data"]
    rows = [
        ["建筑面积", "m²", result["area_m2"], "ESR"],
        ["寿命", "年", result["life_years"], "结果页"],
        ["热水需求量", "kWh/a", values["hot_water_kwh"], "Word"],
        ["太阳能供热量", "kWh/a", values["solar_heat_kwh"], "Word"],
    ]
    if book == "lifecycle":
        rows.extend(
            [
                ["运行排放", "tCO2", values["operational_tco2"], "Word / ESR"],
                ["全生命周期", "tCO2", values["lifecycle_tco2"], "Word"],
            ]
        )
        detail = table(
            [
                "阶段",
                "年均(tCO2/a)",
                "寿命期(tCO2)",
                "年均强度(kgCO2/(m²·a))",
                "寿命期强度(kgCO2/m²)",
                "缺明细",
            ],
            [
                [
                    r["label"],
                    r["year_t"],
                    r["total_t"],
                    r["year_kg_m2"],
                    r["total_kg_m2"],
                    "是" if r["label"].removeprefix("建筑") in values["empty_schedules"] else "",
                ]
                for r in values["phases"]
            ],
        )
    elif book == "renewable":
        rows.extend(
            [
                ["需求量", "kWh/m²", values["demand_kwh_m2"], "Word / ESR"],
                ["可再生供给量", "kWh/m²", values["supply_kwh_m2"], "Word / ESR"],
                ["可再生能源利用率", "%", values["renewable_pct"], "Word / ESR"],
            ]
        )
        detail = table(
            ["分组", "分项", "一次能源(kWh/m²)"],
            [
                [label, r["label"], "" if r["primary_kwh_m2"] is None else r["primary_kwh_m2"]]
                for label, key in [("需求", "demand"), ("可再生", "supply")]
                for r in values[key]
            ],
        )
    else:
        rows.extend(
            [
                ["建筑总电耗", "kWh/m²", values["energy_kwh_m2"], "Word / ESR"],
                ["建筑总能耗", "kgce/m²", values["coal_kgce_m2"], "Word"],
                ["供冷负荷年合计", "kWh", values["cool_kwh"], "Word 逐月求和"],
                ["供暖负荷年合计", "kWh", values["heat_kwh"], "Word 逐月求和"],
            ]
        )
        rows.extend(
            [[k, "kWh/m²", v if v is not None else "", "Word 合计行"] for k, v in values["yearly"].items()]
        )
        detail = table(
            [
                "月",
                "供暖(kWh)",
                "供冷(kWh)",
                "热负荷峰值(kW)",
                "冷负荷峰值(kW)",
                "供冷电耗(kWh/m²)",
                "供暖电耗(kWh/m²)",
                "空调风机(kWh/m²)",
                "照明(kWh/m²)",
            ],
            [
                [
                    r[k]
                    for k in (
                        "month",
                        "heat_kwh",
                        "cool_kwh",
                        "heat_peak_kw",
                        "cool_peak_kw",
                        "cool",
                        "heat",
                        "fan",
                        "lighting",
                    )
                ]
                for r in values["months"]
            ],
        )
    header = ["指标", "单位", "数值", "来源"]
    rows.extend([["复核提示", "", "", msg] for msg in result["warnings"]])
    return {"carbon_" + book + ".csv": detail, "carbon_basis.csv": table(header, rows)}


def check_exports(collector, folder, run, rec, result, pair, csv_files):
    """Pin the recomputed arrays, diagram and binary sources as one analysis receipt."""
    import hashlib
    from pathlib import Path
    from tempfile import TemporaryDirectory

    import carbon_home_board
    import handoff as h
    from carbon_report import native_files

    check(rec["export_id"] == run and Path(rec["summary"]) == folder / "summary.json")
    check(all(type(rec[k]) is bool for k in ("include_native_data", "export_board", "export_csv")))
    expected = {}
    if rec["export_board"]:
        with TemporaryDirectory() as tmp:
            expected.update({f.name: h.digest(f) for f in carbon_home_board.render(Path(tmp), result, pair)})
    if rec["export_csv"]:
        expected.update({key: hashlib.sha256(raw).hexdigest() for key, raw in csv_files.items()})
    if rec["include_native_data"]:
        expected.update({name: sha for name, (_, sha) in native_files(pair).items()})
    listed = {Path(a["file"]): a["sha256"] for a in rec["outputs"]}
    check(
        bool(expected)
        and len(listed) == len(rec["outputs"])
        and listed == {folder / k: v for k, v in expected.items()}
    )
    for path, digest in listed.items():
        collector.pin(path, digest)


def near(a, b, margin):
    check(math.isfinite(a) and math.isfinite(b) and abs(a - b) <= margin + 1e-7)


def table_data(root):
    def col(c):
        s = _cell(c)
        if re.fullmatch(r"[-+0-9,.]+", s) and _cell(c, number=True) != s:
            return "?"
        return s

    return [
        [[col(c) for c in row.findall(_W + "tc")] for row in t.findall(_W + "tr")]
        for t in root.iter(_W + "tbl")
    ]


def unique(seq):
    entries = list(seq)
    check(len(entries) == 1)
    return entries[0]


def table(tables, header):
    return unique(t for t in tables if t and t[0] == header)


def field(rows, label):
    row = unique(r for r in rows if r and r[0] == label)
    check(len(row) == 2 and row[1] not in ("", "?"))
    return row[1]


def phases(tb):
    check(
        len(tb) == 8
        and [r[:-2] for r in tb[1:]]
        == [
            ["建筑材料生产"],
            ["建筑材料运输"],
            ["建筑建造"],
            ["建筑拆除"],
            ["建筑运行", "直接碳排放"],
            ["", "间接碳排放"],
            ["全生命周期"],
        ]
    )
    return [[_number(x) for x in r[-2:]] for r in tb[1:]]


def life(tables, root, project):
    info = unique(t for t in tables if t and t[0] == ["工程名称", project])
    raw_y = field(info, "建筑寿命(年)")
    check(bool(re.fullmatch(r"[1-9]\d{0,2}", raw_y)))
    years = int(raw_y)
    annual = phases(table(tables, ["类别", "年均碳排放量(tCO2/a)", f"{years}年碳排放量(tCO2)"]))
    intensity = phases(table(tables, ["类别", "年均碳排放量kgCO2/(m2·a)", f"{years}年碳排放量(kgCO2/m2)"]))
    op = carbon_summary(root)["carbon_totals"]
    check(set(op) == {"operational_tco2"} and op["operational_tco2"] > 0)
    near(sum(x[1] for x in annual[4:6]), op["operational_tco2"], 0.0015)
    near(sum(x[1] for x in annual[:6]), annual[-1][1], 0.0035)
    areas = []
    for k, caption in enumerate(("建造", "拆除")):
        detail = table(
            tables, ["建筑面积(m2)", "地上层数", "单位面积碳排放量(kgCO2/m2)", f"{caption}碳排放量(tCO2)"]
        )
        check(len(detail) == 2 and len(detail[1]) == 4)
        areas.append(_number(detail[1][0]))
        near(_number(detail[1][-1]), annual[2 + k][1], 0.0005)
    area = areas[0]
    check(area == areas[1] and area > 0)
    rows = []
    for label, (per_a, total), (unit_a, unit_total) in zip(LABELS, annual, intensity, strict=True):
        # The native total can be the sum of separately displayed (rounded) annual rows.
        if label == "全生命周期" and abs(total / years - per_a) > 0.0005 + 0.0005 / years:
            near(sum(x[0] for x in annual[:-1]), per_a, 0.0005)
        else:
            near(total / years, per_a, 0.0005 + 0.0005 / years)
        near(unit_total / years, unit_a, 0.005 + 0.005 / years)
        near(total * 1000 / area, unit_total, 0.005 + (0.50 + abs(unit_total) * 0.005) / area)
        rows.append(
            {
                "label": label,
                "year_t": per_a,
                "total_t": total,
                "year_kg_m2": unit_a,
                "total_kg_m2": unit_total,
            }
        )
    absent = []
    for i, (caption, prefix, last) in enumerate(
        (
            ("材料生产", ["材料", "单位", "用量"], "合计"),
            ("材料运输", ["材料", "重量(t)", "运输距离(km)"], "总计"),
            ("绿植碳汇", ["绿植", "CO2固定量kg/(m2·a)", "面积(m2)"], "合计"),
        )
    ):
        detail = unique(t for t in tables if t and t[0][:3] == prefix)
        check(len(detail) >= 2 and len(detail[-1]) == 2 and detail[-1][0] == last)
        value = _number(detail[-1][1])
        if i < 2:
            near(value, annual[i][1], 0.0005)
        if len(detail) == 2:
            check(value == 0)
            absent.append(caption)
    return {
        **op,
        "area_m2": area,
        "years": years,
        "lifecycle_tco2": annual[-1][1],
        "phases": rows,
        "empty_schedules": absent,
    }


def general(tables, project, *, has_years=True):
    info = unique(t for t in tables if t and t[0] == ["工程名称", project])
    result = {}
    if has_years:
        raw_y = field(info, "建筑寿命(年)")
        check(bool(re.fullmatch(r"[1-9]\d{0,2}", raw_y)))
        result["years"] = int(raw_y)
    else:
        check(not any(r and r[0] == "建筑寿命(年)" for r in info))
    area = re.fullmatch(r"地上([0-9]+)地下([0-9]+)", field(info, "计算建筑面积(m2)"))
    check(area is not None)
    return dict(**result, display_m2=int(area[1]) + int(area[2]))


def thermal(tables):
    demand = unique(
        t for t in tables if t and t[0][:2] == ["分区", "用水定额(L/人·d)"] and t[0][-1] == "所需热量(kWh/a)"
    )
    supply = unique(
        t
        for t in tables
        if t and t[0][:2] == ["太阳能板分组名称", "集热器面积(m2)"] and t[0][-1] == "太阳能供热(kWh/a)"
    )
    data = {
        "hot_water_kwh": _number(field(demand, "总计")),
        "solar_heat_kwh": _number(field(supply, "总计")),
        "service_zones": [row[0] for row in demand[1:-1] if row],
        "collector_groups": [row[0] for row in supply[1:-1] if row],
    }
    for tb, key in ((demand, "hot_water_kwh"), (supply, "solar_heat_kwh")):
        check(len(tb) >= 2 and tb[-1][0] == "总计" and all(len(r) == len(tb[0]) for r in tb[1:-1]))
        near(sum(_number(r[-1]) for r in tb[1:-1]), data[key], 0.5 * (len(tb) - 1))
    return data


def renewable(tables, project):
    tb = table(tables, ["能耗分项", "需求量(电)(kWh/m2)", "需求量(热)(kWh/m2)", "一次能源(kWh/m2)"])
    check(
        len(tb) == 19
        and tb[10] == ["可再生分项", "可再生发电(kWh/m2)", "可再生利用(热)(kWh/m2)", "一次能源(kWh/m2)"]
    )

    def section(block, labels):
        check([r[0] if r else "" for r in block] == labels + ["合计"])
        total = _number(field(block, "合计"))
        check(all(len(r) == 4 for r in block[:-1]))
        entries = [
            {"label": r[0], "primary_kwh_m2": None if r[-1] == "-" else _number(r[-1])} for r in block[:-1]
        ]
        near(sum(r["primary_kwh_m2"] or 0 for r in entries), total, 0.005 * len(block))
        return entries, total

    demand, required = section(
        tb[1:10], ["耗冷量", "耗热量", "照明", "电梯", "生活热水", "插座设备", "排风机", "其他设备"]
    )
    supply, available = section(
        tb[11:18],
        [r"集中地源\空气源供热", r"单体空调\多联机供热", "太阳能热水", "热泵热水", "光伏发电", "风力发电"],
    )
    ratio = _number(field(tb[18:], "可再生能源利用率(%)"))
    check(required > 0 and available >= 0 and ratio >= 0)
    near(available / required * 100, ratio, 0.005 + 0.005 * (100 + ratio) / required)
    return {
        **general(tables, project),
        **thermal(tables),
        "demand": demand,
        "supply": supply,
        "demand_kwh_m2": required,
        "supply_kwh_m2": available,
        "renewable_pct": ratio,
    }


def energy(tables, root, project):
    sub = table(tables, ["能耗分类", "能耗子类", "设计建筑(kWh/m2)", "备注"])
    final = unique(r for r in sub if r and r[0] == "建筑总能耗(E1):电耗(kWh/m2)")
    coal = unique(r for r in sub if r and r[0] == "建筑总能耗(E1):标煤(kgce/m2)")
    check(len(final) == len(coal) == 3)
    e1 = _number(final[1])
    check(e1 > 0)
    monthly = table(tables, ["月", "供冷", "供暖", "空调风机", "照明", "插座设备", "排风机", "电梯", "热水"])
    check(len(monthly) == 14 and all(len(r) == 9 for r in monthly))
    check([r[0] for r in monthly[1:]] == [str(m) for m in range(1, 13)] + ["合计"])
    # In this template the last three columns are annual, spanning months 1…12.
    tb = list(root.iter(_W + "tbl"))[tables.index(monthly)]
    for i, tr in enumerate(tb.findall(_W + "tr")):
        for j, c in enumerate(tr.findall(_W + "tc")):
            vm = c.findall(_W + "tcPr/" + _W + "vMerge")
            if 1 <= i <= 12 and j >= 6:
                check(
                    len(vm) == 1
                    and vm[0].get(_W + "val", "continue") == ("restart" if i == 1 else "continue")
                )
                check(monthly[i][j] == (monthly[-1][j] if i == 1 else ""))
            else:
                check(not vm)
    check(all(r[5] == "-" for r in monthly[1:]))
    powers = [_number(c) if c != "-" else None for c in monthly[-1][1:]]
    check(all(c is not None and c >= 0 for i, c in enumerate(powers) if i != 4))
    shown = [[_number(c) for c in r[1:5]] for r in monthly[1:13]]
    for j, value in enumerate(powers[:4]):
        near(sum(row[j] for row in shown), value, 0.065)
    for i, label in enumerate(("供冷合计", "供暖合计", "风机合计")):
        detail = unique(r for r in sub if len(r) == 4 and r[1] == label)
        near(_number(detail[2]), powers[i], 0.0005)
    lighting = unique(r for r in sub if len(r) == 3 and r[0] == "照明电耗")
    near(_number(lighting[1]), powers[3], 0.0005)
    other = unique(r for r in sub if len(r) == 4 and r[1] == "合计")
    near(_number(other[2]), sum(powers[5:]), 0.02)
    credits = [
        _number(unique(r for r in sub if len(r) == 4 and r[1] == label)[2])
        for label in ("光伏发电(Ep)", "风力发电(Ew)")
    ]
    near(sum(x for x in powers if x is not None) - sum(credits), e1, 0.05)
    loads = table(
        tables,
        [
            "月份",
            "供暖(kWh)",
            "供冷(kWh)",
            "热负荷峰值(kW)",
            "热负荷峰值时刻",
            "冷负荷峰值(kW)",
            "冷负荷峰值时刻",
        ],
    )
    check(len(loads) == 13 and all(len(r) == 7 for r in loads))
    check([r[0] for r in loads[1:]] == [f"{m}月" for m in range(1, 13)])
    points = [
        {
            "month": i + 1,
            "heat_kwh": _number(r[1]),
            "cool_kwh": _number(r[2]),
            "heat_peak_kw": _number(r[3]),
            "cool_peak_kw": _number(r[5]),
            "cool": power[0],
            "heat": power[1],
            "fan": power[2],
            "lighting": power[3],
        }
        for i, (r, power) in enumerate(zip(loads[1:], shown, strict=True))
    ]
    return {
        **general(tables, project, has_years=False),
        **thermal(tables),
        "energy_kwh_m2": e1,
        "coal_kgce_m2": _number(coal[1]),
        "yearly": dict(zip(monthly[0][1:], powers, strict=True)),
        "credit_kwh_m2": sum(credits),
        "months": points,
        "heat_kwh": sum(r["heat_kwh"] for r in points),
        "cool_kwh": sum(r["cool_kwh"] for r in points),
        "lighting_sum": round(sum(v[3] for v in shown), 2),
    }


def read(root, book):
    tables = table_data(root)
    check(
        tables
        and len(tables[0]) >= 2
        and tables[0][0] == [TITLES[book] + "居住建筑"]
        and len(tables[0][1]) == 1
    )
    project = tables[0][1][0]
    check(project not in ("", "?"))
    if book == "lifecycle":
        data = {**life(tables, root, project), **thermal(tables)}
    elif book == "renewable":
        data = renewable(tables, project)
    elif book == "energy":
        data = energy(tables, root, project)
    else:
        raise ValueError(ERROR)  # unsupported report profile

    warnings = [s + "表没有明细，原表零值不能证明没有排放或抵消量。" for s in data.get("empty_schedules", [])]
    if book == "energy":
        warnings.append(
            "排风机、电梯和热水使用跨 12 个月的合并单元格，只按全年读取。插座设备的横线保留为空。"
        )
        if data["lighting_sum"] != data["yearly"]["照明"]:
            warnings.append("逐月照明显示值相加与年合计有舍入差异，两者分别保留。")
    if "办公" in data.get("service_zones", []) + data.get("collector_groups", []):
        warnings.append("住宅报告的热水分区或集热器分组含「办公」，应复核原图用途。")
    if data.get("solar_heat_kwh", 0) > data.get("hot_water_kwh", 0):
        warnings.append("太阳能供热量高于热水需求，不能按全额供热量计作可利用量。")
    return {"ceeb_book": book, "carbon_project": project, "carbon_totals": data, "report_warnings": warnings}


def confirm(path, record, evidence):
    import carbon_scope as scope
    import handoff as h

    book = record["ceeb_book"]
    validate(record["module"], record["calculate"], book)
    check(book and evidence.get("ceeb_book") == book and h.digest(path) == record["drawing_sha256"])
    prev = record["carbon_summary"]
    survey = scope.result_sources(
        path, record["carbon_started"], (None, None, prev["display_area_m2"], prev["years"])
    )
    check(survey["sources"] == record["carbon_sources"] and survey == prev)
    check(_plain(survey["project"]) == evidence["carbon_project"])
    aligned(book, evidence["carbon_totals"], survey)
    evidence["carbon_totals_checked"] = True
    return survey


def aligned(book, values, survey):
    if book == "lifecycle":
        check(values["years"] == survey["years"])
        near(values["area_m2"], survey["design"]["area_m2"], 0.005)
        near(values["operational_tco2"], survey["design"]["lifetime_tco2"], 0.0005)
    elif book == "renewable":
        check(values["years"] == survey["years"])
        near(values["display_m2"], survey["design"]["area_m2"], 1.0)
        for key, tag in (
            ("demand_kwh_m2", "E_BudDemandQ"),
            ("supply_kwh_m2", "E_RenewSupplyQ"),
            ("renewable_pct", "RenewRatio"),
        ):
            near(values[key], survey["values"][tag], 0.005)
    elif book == "energy":
        years = survey["years"]
        check(years > 0)
        near(values["display_m2"], survey["design"]["area_m2"], 1.0)
        near(values["energy_kwh_m2"], survey["values"]["E_TolEnergy"] / years, 0.005)
        for label, tag in (
            ("供冷", "E_Ac"),
            ("供暖", "E_He"),
            ("空调风机", "E_AcPowerEnergy"),
            ("照明", "E_Li"),
        ):
            near(values["yearly"][label], survey["values"][tag] / years, 0.005)
        near(
            sum(values["yearly"][k] for k in ("排风机", "电梯", "热水")),
            survey["values"]["E_OtherEnergy"] / years,
            0.016,
        )
        near(values["yearly"]["照明"], survey["design"]["lighting_kwh"] / survey["design"]["area_m2"], 0.005)
    else:
        raise ValueError(ERROR)
