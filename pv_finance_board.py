"""Two time scales from the BPV economic workbook. No predicted financial returns."""

from __future__ import annotations

import csv

from load_board import INK, MUTED, RULE, Sheet, scale

COLD = "#12677a"
WARM = "#b45227"
PALE = "#e6f0ea"
ACCENT = "#078477"


def render(folder, data):
    rows = data["years"]
    path = folder / "pv_annual.csv"
    with path.open("x", encoding="utf-8-sig", newline="") as stream:
        w = csv.writer(stream)
        w.writerow(["年份", "发电量 MWh", "衰减率 %", "利用小时数 h", "年收益 万元", "累计收益 万元"])
        for row in rows:
            w.writerow(
                [
                    row[k]
                    for k in (
                        "year",
                        "mwh",
                        "degradation_pct",
                        "utilization_h",
                        "revenue_wan",
                        "cumulative_wan",
                    )
                ]
            )
    s = Sheet("光伏发电与投资收益 · 25 年")
    t = s.text
    s.rect(56, 46, 12, 21, COLD)
    s.rect(71, 46, 12, 21, WARM)
    t(98, 65, "GBSLink    /    BPV     光伏发电", 20, INK, True)
    t(1680, 65, "斯维尔原生工作簿    /    逐年复核     02", 20, MUTED, False, "end")
    s.line([(56, 89), (1682, 89)])
    t(56, 165, "从首年发电到第 25 年", 56, INK, True)
    t(
        1680,
        161,
        f"{data['modules']:,} 块组件     ·     {data['capacity_kwp']:,.2f} kWp     ·     {len(data['components'])} 种规格",
        22,
        INK,
        False,
        "end",
    )
    summary = [
        ("累计发电   MWh", data["total_mwh"], COLD),
        ("总投资   万元", data["investment_wan"], INK),
        ("总收入   万元", data["revenue_wan"], ACCENT),
        ("利润总额   万元", data["net_wan"], WARM if data["net_wan"] < 0 else INK),
    ]
    for i, (key, val, col) in enumerate(summary):
        x = 57 + 416 * i
        s.line([(x, 209), (x + 375, 209)], RULE, 2)
        t(x, 249, key, 21, MUTED, True)
        t(x, 312, f"{val:,.2f}", 46, col, True)
    s.line([(56, 345), (1682, 345)])
    t(56, 398, "01    逐年发电量", 27, INK, True)
    t(1015, 398, "MWh", 18, MUTED, False, "end")
    t(56, 744, "02    累计收益", 27, INK, True)
    t(1015, 744, "万元", 18, MUTED, False, "end")
    left = 135
    width = 874

    def xx(i):
        return left + (i + 0.5) * width / 25

    def panel(key, top, bot, bars):
        values = [r[key] for r in rows]
        lo = -scale(-min(values)) if min(values) < 0 else 0
        hi = scale(max(values)) if max(values) > 0 else 0
        if lo == hi:
            hi = 1.0

        def yy(v):
            return bot - (bot - top) * (v - lo) / (hi - lo)

        for i in range(5):
            v = lo + i * (hi - lo) / 4
            y = yy(v)
            s.line([(left, y), (left + width, y)], RULE, 1.2)
            t(left - 12, y + 6, f"{v:.4g}", 17, MUTED, False, "end")
        if lo < 0 < hi:
            s.line([(left, yy(0)), (left + width, yy(0))], INK, 1.7)
        if bars:
            for i, v in enumerate(values):
                s.rect(
                    xx(i) - 12,
                    yy(v),
                    24,
                    max(0.0, yy(0) - yy(v)),
                    COLD if i % 5 != 4 else ACCENT,
                    f"第 {i + 1} 年   {v:,.3f} MWh",
                )
        else:
            line = [(xx(i), yy(v)) for i, v in enumerate(values)]
            s.line(line, WARM, 4)
            for x, y in line:
                s.dot(x, y, WARM)
            for i in (0, 24):
                y = yy(values[i])
                t(
                    xx(i),
                    y - 20 if y > top + 40 else y + 39,
                    f"{values[i]:,.2f}",
                    20,
                    WARM,
                    True,
                    "start" if not i else "end",
                )
        for y in (1, 5, 10, 15, 20, 25):
            t(xx(y - 1), bot + 34, str(y), 17, MUTED, False, "middle")
        t(1042, bot + 34, "年", 16, MUTED, False, "end")

    panel("mwh", 446, 629, True)
    panel("cumulative_wan", 795, 1023, False)
    s.line([(1077, 386), (1077, 1069)])
    x = 1126
    t(x, 398, "03    收益判读", 27, INK, True)
    pb = data["payback_raw"]
    pay = pb if isinstance(pb, str) else f"{pb:g} 年"
    t(x, 461, "静态投资回收期", 20, MUTED)
    t(1674, 465, pay, 28, WARM if isinstance(pb, str) else INK, True, "end")
    t(x, 527, "净现值   万元", 20, MUTED)
    t(1674, 528, f"{data['npv_wan']:,.2f}", 26, INK, True, "end")
    t(x, 592, "贷款利息   万元", 20, MUTED)
    t(1674, 593, f"{data['interest_wan']:,.2f}", 26, INK, True, "end")
    s.line([(x, 630), (1675, 630)])
    if pb == "未收回":
        t(x, 673, "原表标注“未收回”。", 20, INK, True)
        t(x, 706, "内部收益率与回收期均以原表表达为准。", 18, MUTED)
    else:
        t(x, 673, "静态回收期采用软件给出的年数。", 20, INK, True)
        t(x, 706, "累计收益与按贴现率计算的净现值分开列示。", 18, MUTED)
    s.rect(1110, 762, 572, 308, PALE)
    t(1140, 812, "04    25 年二氧化碳减排量", 25, INK, True)
    t(1140, 899, f"{data['co2_t']:,.2f}  吨", 43, ACCENT, True)
    t(1140, 951, f"累计发电量  ×  {data['co2_factor']:g} kg/kWh", 20, INK)
    t(1140, 997, "按表中电力排放因子复核。", 18, MUTED)
    t(1140, 1032, "这里的减排量未扣除组件制造、运输等排放。", 18, MUTED)
    s.line([(56, 1117), (1682, 1117)])
    t(
        57,
        1160,
        "数据来自原生 XLS 的逐年表、投资收益表和节能减排表。累计收益取软件原值，年度现金流与发电量不混用。",
        19,
        INK,
    )
    t(
        57,
        1198,
        "发电量已对照 XML 与 Word，收益和分时电价已对照 XML。使用原生文件中的经济假设，未作独立投资评估。",
        17,
        MUTED,
    )
    return [path, *s.save(folder, "pv_finance")]
