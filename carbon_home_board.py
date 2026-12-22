"""Review boards for native residential Word tables. Never invent a reference building."""

from __future__ import annotations

from load_board import BG, HEAT, INK, MUTED, Sheet

DARK = "#164c58"
TEAL = "#08736d"
FAINT = "#e5eeeb"
BLUE = "#376b9a"
WARM = "#94461f"
GOLD = "#efb46c"
SLATE = "#546573"


def fmt(x, n=2):
    if x is None:
        return "—"
    return f"{x:,.{n}f}" if abs(x) < 1e7 else f"{x:.3g}"


def sheet(result, title):
    page = Sheet(title)
    page.text(60, 60, "CEEB     /     住宅     ·     斯维尔原生报告复核", 21, TEAL, True)
    page.text(1680, 60, "WORD    +    ESR    +    NR", 19, MUTED, True, "end")
    page.line([(60, 84), (1680, 84)])
    page.text(60, 163, title, 46, INK, True)
    page.text(
        1680,
        135,
        fmt(result["area_m2"]) + " m²    ·    " + str(result["life_years"]) + " 年",
        25,
        INK,
        True,
        "end",
    )
    page.text(1680, 170, "面积取自 ESR，寿命取自原生结果页", 17, MUTED, False, "end")
    return page


def stats(s, items):
    for n, (caption, num, unit, digits) in enumerate(items):
        x = 60 + 546 * n
        s.rect(x, 214, 528, 142, FAINT if n else DARK)
        s.text(x + 24, 254, caption, 20, MUTED if n else "#badcda", True)
        s.text(x + 24, 322, fmt(num, digits), 42, INK if n else BG, True)
        s.text(x + 498, 319, unit, 18, SLATE if n else BG, False, "end")


def footer(s, r, lines):
    s.line([(60, 992), (1680, 992)])
    for i, msg in enumerate(lines):
        s.text(60, 1038 + i * 37, msg, 20, WARM if i == 0 else SLATE, i == 0)
    s.text(
        60,
        1191,
        r["title"] + "     /     图表由 GBSLink 复绘      ·      单栋设计数据，不作达标判断",
        17,
        MUTED,
        False,
    )
    s.text(1680, 1191, "WORD     " + r["word_sha256"][:16], 17, MUTED, False, "end")


def life(r, v):
    s = sheet(r, "全生命周期碳排放分项")
    rows = v["phases"]
    total = rows[-1]
    stats(
        s,
        [
            ("寿命期合计", total["total_t"], "tCO2", 3),
            ("运行排放", v["operational_tco2"], "tCO2", 3),
            ("年均排放强度", total["year_kg_m2"], "kgCO2/(m²·a)", 2),
        ],
    )
    for x, t in [
        (60, "阶段"),
        (403, "寿命期排放量"),
        (1130, "寿命期  /  tCO2"),
        (1370, "年均  /  tCO2"),
        (1680, "年均  /  kgCO2/(m²·a)"),
    ]:
        s.text(x, 426, t, 19, MUTED, True, "start" if x < 1000 else "end")
    s.line([(60, 447), (1680, 447)])
    for i, a in enumerate(rows):
        y = 500 + i * 72
        last = i == 6
        if last:
            s.rect(60, y - 44, 1620, 65, FAINT)
        label = a["label"]
        missing = label.removeprefix("建筑") in v["empty_schedules"]
        color = WARM if missing else TEAL if last else INK
        s.text(76, y, label, 23, color, True)
        if missing:
            s.text(403, y, "缺明细，合计栏列零", 19, WARM)
        elif not last:
            s.rect(403, y - 21, 488, 18, FAINT)
            s.rect(403, y - 21, 488 * a["total_t"] / total["total_t"], 18, TEAL if i >= 4 else HEAT)
        for x, k, n in [(1130, "total_t", 3), (1370, "year_t", 3), (1660, "year_kg_m2", 2)]:
            s.text(x, y, fmt(a[k], n), 22, color, last, "end")
    absent = "、".join(v["empty_schedules"])
    footer(
        s,
        r,
        [
            f"{absent}表没有明细。原文列示的零值不能证明没有排放或抵消量。"
            if absent
            else "按原表显示值复核。材料用量及碳汇边界仍需专业核实。",
            "运行合计已与原生 E_TolCarbon 核对。上表保留 Word 的年均值和寿命期值，显示精度会引入舍入差异。",
            "住宅热水分区含「办公」，请核对原图用途及用水假设。"
            if any("办公" in w for w in r["warnings"])
            else "本图不含参照建筑或降碳比例。",
        ],
    )
    return s


def bar(s, x, y, w, rows, color, limit):
    for i, a in enumerate(rows):
        text = a["label"].replace("\\", " / ")
        val = a["primary_kwh_m2"]
        j = y + i * 59
        s.text(x, j, text, 20, INK)
        if val is not None:
            s.rect(x + 226, j - 18, w - 343, 14, FAINT)
            s.rect(x + 226, j - 18, (w - 343) * val / limit, 14, color)
        s.text(x + w, j, fmt(val), 19, SLATE, True, "end")


def renewable(r, v):
    s = sheet(r, "可再生能源供给与需求")
    stats(
        s,
        [
            ("可再生能源利用率", v["renewable_pct"], "%", 2),
            ("一次能源需求", v["demand_kwh_m2"], "kWh/m²", 2),
            ("可再生供给", v["supply_kwh_m2"], "kWh/m²", 2),
        ],
    )
    limit = max([1.0] + [a["primary_kwh_m2"] or 0 for a in v["demand"] + v["supply"]])
    for i, (title, rows, color) in enumerate(
        [("需求分项", v["demand"], BLUE), ("供给分项", v["supply"], TEAL)]
    ):
        x = 60 + i * 848
        s.text(x, 432, title, 26, INK, True)
        s.text(x + 770, 432, "一次能源    /    kWh/m²", 18, MUTED, False, "end")
        s.line([(x, 454), (x + 770, 454)])
        bar(s, x, 509, 770, rows, color, limit)
    s.rect(908, 852, 770, 94, FAINT)
    s.text(930, 890, "按原表显示值复算", 18, TEAL, True)
    s.text(
        930,
        926,
        f"{fmt(v['supply_kwh_m2'])}   ÷   {fmt(v['demand_kwh_m2'])}   ×   100   =   {fmt(v['supply_kwh_m2'] / v['demand_kwh_m2'] * 100)}%",
        23,
        INK,
        True,
    )
    solar = v["supply"][4]["primary_kwh_m2"]
    footer(
        s,
        r,
        [
            f"光伏发电折算一次能源为 {fmt(solar)} kWh/m²。可再生能源利用率还包含其他供给分项。",
            f"原表热水年需求 {fmt(v['hot_water_kwh'], 0)} kWh，太阳能年供热 {fmt(v['solar_heat_kwh'], 0)} kWh。实际可利用量受需求限制。",
            "横线保留原表缺项。已核对原生文件的需求、供给与利用率。请复核热水分区和集热器分组。",
        ],
    )
    return s


def energy(r, v):
    s = sheet(r, "全年电耗与逐月冷热负荷")
    stats(
        s,
        [
            ("建筑总电耗", v["energy_kwh_m2"], "kWh/m²", 2),
            ("全年供暖负荷", v["heat_kwh"], "kWh", 0),
            ("全年供冷负荷", v["cool_kwh"], "kWh", 0),
        ],
    )
    s.text(60, 432, "各月负荷量", 26, INK, True)
    s.text(290, 432, "kWh", 19, MUTED)
    for label, x, c in (("供暖", 732, HEAT), ("供冷", 858, BLUE)):
        s.rect(x, 414, 24, 16, c)
        s.text(x + 35, 432, label, 19, MUTED)
    y0 = 887
    peak = max(max(x["heat_kwh"], x["cool_kwh"]) for x in v["months"])
    step = max(1, round(peak / 4000 + 0.4999)) * 1000
    for k in range(5):
        s.text(145, y0 + 6 - k * 95, fmt(k * step, 0), 17, MUTED, False, "end")
        s.line([(160, y0 - k * 95), (998, y0 - k * 95)])
    for m, row in enumerate(v["months"]):
        x = 174 + 69 * m
        for j, (field, color) in enumerate((("heat_kwh", HEAT), ("cool_kwh", BLUE))):
            h = row[field] / step * 95
            s.rect(x + j * 22, y0 - h, 20, h, color, str(row[field]))
        s.text(x + 21, 928, str(m + 1), 18, MUTED, False, "middle")
    s.text(995, 928, "月", 17, MUTED)
    s.text(1086, 432, "年电耗分项", 26, INK, True)
    s.text(1680, 432, "kWh/m²", 18, MUTED, False, "end")
    s.line([(1086, 455), (1680, 455)])
    hi = max([1.0] + [x or 0 for x in v["yearly"].values()])
    for i, (label, y) in enumerate(v["yearly"].items()):
        yb = 507 + 59 * i
        s.text(1086, yb, label, 20, INK)
        if y is not None:
            s.rect(1230, yb - 16, 308, 13, FAINT)
            s.rect(1230, yb - 16, 308 * y / hi, 13, TEAL)
        s.text(1678, yb, fmt(y), 20, SLATE, True, "end")
    footer(
        s,
        r,
        [
            "排风机、电梯和热水在 12 个月间为纵向合并单元格，只读年值，不均摊到月份。插座设备横线保留。",
            f"照明月值求和 {fmt(v['lighting_sum'])}，原表全年值 {fmt(v['yearly']['照明'])} kWh/m²。右图取原表年合计。供冷供暖负荷与用电量口径不同。",
            "总电耗已与 ESR 寿命期值除以寿命年数核对。请复核住宅热水分区及排风机运行时长。",
        ],
    )
    return s


def render(folder, result, pair):
    book = result["ceeb_book"]
    page = {"lifecycle": life, "renewable": renewable, "energy": energy}[book](result, result["data"])
    return page.save(folder, "carbon_" + book)
