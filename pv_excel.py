"""Read BPV's six-sheet XLS, independent of the live WPS instance or formula engine."""

from __future__ import annotations

import math
import re
from pathlib import Path

import native_excel
import native_pv as pv
from verify_package import ensure

SHEETS = ("光伏发电", "25年发电量", "投资收益", "节能减排", "组件详表", "分时电价")
LIMITS = ((100, 8), (65, 9), (65, 15), (15, 10), (110, 12), (4, 26))
MAX_BYTES = 12 * 1024**2
MISMATCH = "光伏工作簿的数值与原生 XML 或工作表之间不一致"
SHAPE = "仅支持 BPV 2025 六张表的 25 年原生 XLS 模板"
NOTE = "工作簿由斯维尔生成，按独立表格进程、原任务时间和数据核对。默认参数对应样例工况，经济值与排放系数照录。未作投资建议或合规判定。"


def number(x):
    ensure(type(x) in (float, int) and math.isfinite(x) and abs(x) < 1e14, MISMATCH)
    return float(x)


def agree(actual, expected, absolute=1e-7):
    # Values stored in project and economic XML use a limited number of significant digits.
    ensure(abs(number(actual) - number(expected)) <= absolute + abs(expected) * 6e-6, MISMATCH)


def cell(rows, r, c):
    ensure(r <= len(rows) and c <= len(rows[r - 1]), SHAPE)
    return rows[r - 1][c - 1]


def text(value):
    ensure(isinstance(value, str) and len(value) <= 128, SHAPE)
    return value.strip()


def info_from_rows(rows):
    """Verify sheet pairing and totals also when scanning a workbook independently."""
    ensure(len(rows) == 6, SHAPE)
    for table, (nr, nc) in zip(rows, LIMITS):
        ensure(0 < len(table) <= nr and all(0 < len(row) <= nc for row in table), SHAPE)
    a, g, y, e, c, p = rows
    anchors = (
        (a, 1, 1, "光伏组件发电项目产能预估报告书"),
        (a, 5, 1, "地点"),
        (a, 10, 1, "组件数量"),
        (a, 17, 3, "交流发电量MWh"),
        (a, 30, 1, "全年"),
        (a, 31, 1, "年总发电量"),
        (g, 4, 4, "发电量（MWh）"),
        (y, 4, 5, "年收益（万元）"),
        (y, 4, 6, "累计收益（万元）"),
        (y, 35, 2, "NPV（万元）"),
        (y, 35, 5, "IRR"),
        (y, 35, 8, "静态投资回收期(年)"),
        (e, 3, 2, "发电量"),
        (e, 6, 2, "CO₂"),
        (e, 6, 4, "kg/kWh"),
        (e, 6, 7, "吨"),
        (c, 1, 1, "序号"),
        (c, 1, 5, "功率(Wp)"),
        (p, 1, 1, "时刻"),
        (p, 2, 1, "上网单价(元)"),
        (p, 3, 1, "市网单价(元)"),
    )
    ensure(all(text(cell(t, i, j)) == v for t, i, j, v in anchors), SHAPE)
    place = text(cell(a, 5, 2))
    ensure(0 < len(place) <= 60, SHAPE)
    months = []
    for m in range(1, 13):
        ensure(text(cell(a, m + 17, 1)) == f"{m}月", SHAPE)
        rad, energy, share = [number(cell(a, m + 17, j)) for j in (2, 3, 4)]
        ensure(min(rad, energy, share) >= 0, MISMATCH)
        months.append(dict(month=m, irradiation_kwh_m2=rad, mwh=energy, share_percent=share))
    first = number(cell(a, 30, 3))
    ensure(first > 0, MISMATCH)
    agree(math.fsum(t["mwh"] for t in months), first, 0.0002)
    agree(cell(a, 31, 2), first)
    agree(cell(a, 30, 4), 100)
    for v in months:
        agree(v["share_percent"], v["mwh"] / first * 100, 0.05001)
    for sheet in (g, y):
        agree(cell(sheet, 2, 5), first, 0.0002)
    years = []
    for k in range(1, 26):
        i = k + 4
        ensure(cell(g, i, 2) == cell(y, i, 2) == k, SHAPE)
        for col, other in [(3, 3), (4, 4), (5, 7)]:
            agree(cell(g, i, col), cell(y, i, other))
        decline, energy, benefit, net, hours = [number(cell(y, i, j)) for j in (3, 4, 5, 6, 7)]
        ensure(min(decline, energy, hours) >= 0, MISMATCH)
        years.append(
            dict(
                year=k,
                mwh=energy,
                degradation_pct=decline,
                utilization_h=hours,
                revenue_wan=benefit,
                cumulative_wan=net,
            )
        )
    total = math.fsum(z["mwh"] for z in years)
    revenue = math.fsum(z["revenue_wan"] for z in years)
    agree(years[0]["mwh"], first, 0.0005)
    agree(cell(g, 30, 4), total, 0.001)
    agree(cell(y, 30, 4), total, 0.001)
    agree(cell(y, 30, 5), revenue, 0.0002)
    agree(cell(y, 34, 4), revenue, 0.0051)
    agree(cell(e, 3, 6), total, 0.001)
    agree(cell(e, 3, 5), total / 25, 0.00051)
    ensure(cell(e, 3, 7) == "MWh", SHAPE)
    for i in range(4, 9):
        unit = cell(e, i, 4)
        ensure((unit, cell(e, i, 7)) in (("kg/kWh", "吨"), ("g/kWh", "千克")), SHAPE)
        factor = number(cell(e, i, 3))
        ensure(factor >= 0, MISMATCH)
        agree(cell(e, i, 5), total * factor / 25, 0.0051)
        agree(cell(e, i, 6), total * factor, 0.0051)
    components = []
    for row in c[1:]:
        if all(v in (None, "") for v in row):
            continue
        ensure(len(row) >= 10 and row[0] == len(components) + 1, SHAPE)
        count, power, price, loss0, loss = [number(row[j]) for j in (3, 4, 5, 8, 9)]
        ensure(count.is_integer() and min(count, power) > 0 and 0 <= loss0 < 1 and 0 <= loss < 1, MISMATCH)
        components.append(dict(count=int(count), watts=power, cost_per_watt=price, loss0=loss0, loss=loss))
    modules = sum(c["count"] for c in components)
    ensure(modules > 0 and cell(a, 10, 2) == modules, MISMATCH)
    capacity = math.fsum(c["watts"] * c["count"] for c in components) / 1000
    for sheet, i, j in ((a, 10, 4), (g, 2, 3), (y, 2, 3)):
        v = re.fullmatch(r"(\d+(?:\.\d+)?)\s*kW", text(cell(sheet, i, j)))
        ensure(v, SHAPE)
        agree(float(v[1]), capacity, 0.05001)
    prices = []
    for hour in range(1, 25):
        ensure(str(cell(p, 1, hour + 1)) == str(hour), SHAPE)
        export, buy = [number(cell(p, i, hour + 1)) for i in (2, 3)]
        prices.append(dict(hour=hour, export_yuan=export, purchase_yuan=buy))
    irr = cell(y, 35, 7)
    payback = cell(y, 35, 10)
    if payback != "未收回":
        ensure(0 < number(payback) <= 25, SHAPE)
    if irr != "--":
        number(irr)
    return dict(
        weather_site=place,
        sheets=6,
        modules=modules,
        capacity_kwp=round(capacity, 6),
        first_year_mwh=first,
        total_mwh=round(total, 7),
        revenue_wan=round(revenue, 7),
        investment_wan=number(cell(y, 2, 13)),
        interest_wan=number(cell(y, 34, 10)),
        net_wan=number(cell(y, 34, 7)),
        npv_wan=number(cell(y, 35, 4)),
        irr_raw=irr,
        payback_raw=payback,
        co2_factor=number(cell(e, 6, 3)),
        co2_t=number(cell(e, 6, 6)),
        months=months,
        years=years,
        components=components,
        prices=prices,
    )


def read(path):
    import xlrd

    path = Path(path)
    ensure(
        path.suffix.lower() == ".xls"
        and path.resolve() == path
        and path.is_file()
        and 0 < path.stat().st_size <= MAX_BYTES,
        SHAPE,
    )
    native_excel.check_ole(path)
    try:
        book = xlrd.open_workbook(filename=str(path), on_demand=True)
        try:
            ensure(tuple(book.sheet_names()) == SHEETS and book.biff_version == 80, SHAPE)
            data = []
            for ix, (nr, nc) in enumerate(LIMITS):
                sheet = book.sheet_by_index(ix)
                ensure(sheet.nrows <= nr and sheet.ncols <= nc and sheet.visibility == 0, SHAPE)
                ensure(
                    not any(
                        v == xlrd.XL_CELL_ERROR for row in range(sheet.nrows) for v in sheet.row_types(row)
                    ),
                    SHAPE,
                )
                data.append([sheet.row_values(row) for row in range(sheet.nrows)])
            return info_from_rows(data)
        finally:
            book.release_resources()
    except (ValueError, OSError):
        raise
    except Exception as exc:
        raise ValueError(SHAPE) from exc


def verify(path):
    info = read(path)
    return dict(
        template="BPV2025",
        sheets=info["sheets"],
        months_checked=12,
        years_checked=25,
        tariff_hours=24,
        module_totals_checked=True,
        simulation_verified=False,
    )


def compare(info, drawing, result):
    """Cross-check the native spreadsheet against the original project, hourly CSV and economics."""
    project, hourly, econ = pv.case_files(drawing)
    ensure(
        result["weather_site"] == info["weather_site"]
        and result["modules"] == info["modules"]
        and result["hourly_verified"] is True
        and result["word_tables_match"] is True
        and result["word_months_checked"] == 12
        and result["word_years_checked"] == 25,
        MISMATCH,
    )
    agree(info["capacity_kwp"], result["capacity_kwp"], 0.00001)
    agree(info["first_year_mwh"], result["first_year_mwh"], 0.0005)
    agree(info["total_mwh"], result["word_lifetime_mwh"], 0.0055)
    for x, a in zip(info["months"], result["monthly"], strict=True):
        ensure(x["month"] == a["month"], MISMATCH)
        agree(x["mwh"], a["first_year_mwh"], 0.00001)
        agree(x["irradiation_kwh_m2"], a["irradiation_kwh_m2"], 0.0501)
    root = pv.xml(project, "工程设置")
    groups = root.findall("组件参数/组件类型")
    ensure(len(info["components"]) == len(groups), MISMATCH)
    for typ, group in zip(info["components"], groups):
        for key, name, scale in (
            ("count", "数量", 1),
            ("watts", "峰值功率", 1),
            ("cost_per_watt", "每瓦成本", 1),
            ("loss0", "首年衰减", 100),
            ("loss", "其它年衰减", 100),
        ):
            agree(typ[key] * scale, pv.numeric(pv.scalar(group, name)), 0.00001)
    z = pv.xml(econ, "经济效益")
    for name, key in (("上网", "export_yuan"), ("市网", "purchase_yuan")):
        rates = pv.series(z, "计算设置/电价/" + name, 24)
        for v, hour in zip(rates, info["prices"], strict=True):
            agree(hour[key], v)
    a = pv.series(z, "计算输出/年经济收益/上网", 25)
    c = pv.series(z, "计算输出/年经济收益/自用", 25)
    for i, year in enumerate(info["years"]):
        agree(year["mwh"] * 1000, result["economics"]["generation_kwh"][i], 0.001)
        agree(year["revenue_wan"] * 10000, a[i] + c[i], 0.01)

    def raw(key):
        return pv.numeric(pv.scalar(z, "计算输出/" + key), -1e13, 1e13)

    for field, xml_name in (
        ("npv_wan", "NPV"),
        ("investment_wan", "项目总投资"),
        ("interest_wan", "贷款利息"),
    ):
        agree(info[field], raw(xml_name) / 10000, 0.0051)
    agree(info["net_wan"], info["revenue_wan"] - raw("项目总投资") / 10000, 0.0051)
    agree(info["years"][-1]["cumulative_wan"], info["net_wan"], 0.0051)
    if info["payback_raw"] == "未收回":
        ensure(raw("回收期") == 0 and result.get("payback_unrecovered"), MISMATCH)
    else:
        agree(info["payback_raw"], raw("回收期"), 0.0051)
        ensure(not result.get("payback_unrecovered"), MISMATCH)
    if info["irr_raw"] == "--":
        ensure(raw("IRR") == 0, MISMATCH)
    ensure(all(pv.h.digest(f) == result["sources"][f.name] for f in (project, hourly, econ)), MISMATCH)
    return dict(
        months_checked=12,
        years_checked=25,
        tariff_hours=24,
        tariff_series=2,
        types=len(groups),
        total_mwh=info["total_mwh"],
        first_year_mwh=info["first_year_mwh"],
        payback_raw=info["payback_raw"],
        npv_wan=info["npv_wan"],
        co2_t=info["co2_t"],
        net_wan=info["net_wan"],
        revenue_wan=info["revenue_wan"],
        sheets=6,
        source_agreement=True,
        simulation_verified=False,
    )
