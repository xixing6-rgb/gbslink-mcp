"""Plot only verified BPV rows. Do not infer a site, calendar year or economic return."""

import math

from load_board import Sheet, INK, MUTED, COOL, HEAT, BG, BLUE, scale, number


def render(folder, result, values):
    months = result["monthly"]
    days = len(values) // 24
    sheet = Sheet("光伏发电 · 首年逐月发电、辐照量与原始逐时分布")
    t = sheet.text
    sheet.rect(58, 37, 8, 22, COOL)
    sheet.rect(70, 37, 8, 22, HEAT)
    t(95, 56, "GBSLink     /     BPV     +     光伏发电分析", 18, MUTED, True)
    site = result["weather_site"]
    if len(site) > 24:
        site = site[:23] + "…"
    t(1680, 56, f"气象地点   {site}      /      {result['hours']:,} 条逐时记录", 18, MUTED, False, "end")
    t(58, 132, "首年光伏发电量", 54, INK, True)
    origin = (
        "Word、工程 XML 和逐时 CSV 已核对" if result["word_totals_match"] else "工程 XML 和逐时 CSV 已核对"
    )
    t(1680, 126, origin + "     ·     GBSLink 制图", 21, MUTED, False, "end")
    sheet.line([(58, 160), (1680, 160)], INK, 2)
    best = max(months, key=lambda m: m["first_year_mwh"])
    before = result["basis"] == "before_degradation"
    caption = "衰减前逐时合计" if before else "原始逐时合计"
    loss = f"首年衰减    {result['first_year_loss_pct']:g} %" if before else "与软件首年月值直接核对"
    fields = [
        ("装机容量", "kWp", result["capacity_kwp"], f"组件合计    {result['modules']:,} 块"),
        (caption, "MWh", result["raw_kwh"] / 1000, loss),
        ("首年发电量", "MWh", result["first_year_mwh"], "按软件首年 12 个月累加"),
        (
            "最高月发电量",
            "MWh",
            best["first_year_mwh"],
            f"{best['month']:02d} 月    占首年 {100 * best['first_year_mwh'] / result['first_year_mwh']:.1f} %",
        ),
    ]
    for i, (name, unit, v, note) in enumerate(fields):
        x = 62 + i * 414
        if i:
            sheet.line([(x - 24, 184), (x - 24, 290)])
        t(x, 207, name + "   /   " + unit, 19, MUTED, True)
        t(x, 258, number(v) if v < 1e8 else f"{v:.4g}", 43, COOL if i >= 2 else INK, True)
        t(x, 290, note, 17, MUTED)
    sheet.line([(58, 318), (1680, 318)])
    top, base = 438, 628
    for left, right, key, caption, unit, color in [
        (124, 873, "first_year_mwh", "01   首年逐月发电量", "MWh", COOL),
        (978, 1679, "irradiation_kwh_m2", "02   逐月太阳能总辐照量", "kWh/m²", HEAT),
    ]:
        t(left - 66, 368, caption, 26, INK, True)
        t(right, 404, unit, 17, MUTED, False, "end")
        peak = max(m[key] for m in months)
        highest = scale(peak * 1.05)
        for j in range(5):
            y = base - j * (base - top) / 4
            sheet.line([(left, y), (right, y)])
            t(left - 12, y + 6, f"{j * highest / 4:.4g}", 15, MUTED, False, "end")
        step = (right - left) / 12
        pts = []
        for j, m in enumerate(months):
            x = left + (j + 0.5) * step
            t(x, 657, f"{j + 1:02d}", 16, MUTED, False, "middle")
            v = m[key]
            h = v * (base - top) / highest
            pts.append((x, base - h))
            if color == COOL:
                sheet.rect(x - 16, base - h, 32, h, color, f"{j + 1} 月  {number(v)} {unit}")
            if v == peak:
                t(x, base - h - 14, number(v) if v < 1000 else f"{v:.3g}", 16, color, True, "middle")
        if color == HEAT:
            sheet.line(pts, color, 3)
            for x, y in pts:
                sheet.dot(x, y, color)
    sheet.line([(58, 686), (1680, 686)])
    t(58, 736, "03   逐时发电量分布", 26, INK, True)
    t(1680, 734, "原始 CSV    /    横向按日分组，纵向从上到下为日内第 1 至 24 条", 17, MUTED, False, "end")
    x0, width = 161, 1518
    top, cell_h = 775, 12.5
    maximum = scale(max(values))
    for j in (0, 5, 11, 17, 23):
        t(144, top + (j + 0.5) * cell_h + 6, f"{j + 1:02d}", 15, MUTED, False, "end")
    t(58, top + 18, "kWh", 16, MUTED, True)
    t(58, top + 55, f"{maximum:.4g}", 15, MUTED)
    for j, color in enumerate(reversed(BLUE)):
        sheet.rect(60, top + 66 + 19 * j, 28, 19, color)
    t(60, top + 259, "0", 15, MUTED)
    for i, v in enumerate(values):
        k = 0 if not v else min(8, math.ceil(v * 8 / maximum))
        sheet.rect(
            x0 + (i // 24) * width / days,
            top + (i % 24) * cell_h,
            width / days + 0.06,
            cell_h + 0.05,
            BLUE[k],
            (f"第 {i + 1} 条    {v:g} kWh") if v else "",
        )
    start = 0
    for m in months:
        n = m["hours"] // 24
        left = x0 + width * start / days
        if start:
            sheet.line([(left, top), (left, top + 24 * cell_h)], BG)
        t(left + width * n / 2 / days, 1105, f"{m['month']} 月", 16, MUTED, False, "middle")
        start += n
    sheet.line([(58, 1138), (1680, 1138)], INK)
    formula = "原始月合计 × (1 − 首年衰减率)" if before else "原始月合计"
    t(58, 1171, f"{formula} 与原生首年月值逐月核对，最大差值 {result['max_delta_kwh']:.4g} kWh。", 17, MUTED)
    t(58, 1207, "CSV 没有时间戳，按文件原序每 24 条分日。图中发电量与辐照量分轴绘制。", 16, MUTED)
    t(
        1680,
        1207,
        "CSV   /   SHA-256    " + result["sources"]["electricity_hourly_generation.csv"][:16],
        16,
        MUTED,
        False,
        "end",
    )
    return sheet.save(folder, "pv")
