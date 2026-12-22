"""A static, two-source CEEB comparison. Retain both the vendor and unrounded reduction."""

from __future__ import annotations

from load_board import COOL, HEAT, INK, MUTED, RULE, Sheet, scale

REF = "#869995"
DES = "#007369"


def _fmt(v, precision=2):
    if abs(v) > 999_999:
        return f"{v:.3g}"
    return f"{v:,.{precision}f}"


def render(folder, result, pair):
    page = Sheet("建筑运行碳排放对比 · 原生报告与分项复核")
    text, bar, line = page.text, page.rect, page.line
    bar(58, 37, 8, 22, DES)
    bar(71, 37, 8, 22, HEAT)
    text(96, 56, "GBSLink     /     CEEB     +     建筑碳排放", 18, MUTED, True)
    text(
        1680,
        56,
        f"计算面积    {_fmt(result['area_m2'])} m²       /       建筑寿命    {result['life_years']} 年",
        19,
        MUTED,
        False,
        "end",
    )
    text(58, 134, "建筑运行碳排放对比", 52, INK, True)
    text(
        1680,
        113,
        "斯维尔报告结论    " + result["native_conclusion"],
        26,
        HEAT,
        True,
        "end",
    )
    text(
        1680,
        143,
        "公共建筑快速计算     /     报告目标与结果对照",
        17,
        MUTED,
        False,
        "end",
    )
    line([(58, 166), (1680, 166)], INK, 2)
    unit = "kgCO2/(m²·a)"
    annual = [
        _fmt(pair[k]["lifetime_tco2"] / result["life_years"], 3)
        for k in ("design", "reference")
    ]
    fields = [
        (
            "设计强度",
            result["word_design_kgco2_m2_a"],
            unit,
            "年排放量    " + annual[0] + " tCO2",
            DES,
        ),
        (
            "参照强度",
            result["word_reference_kgco2_m2_a"],
            unit,
            "年排放量    " + annual[1] + " tCO2",
            INK,
        ),
        (
            "降碳比例",
            result["word_percent"],
            "%",
            "报告目标    " + _fmt(result["target_percent"]) + " %",
            COOL,
        ),
        (
            "强度降低值",
            result["word_reduction_kgco2_m2_a"],
            unit,
            "报告目标    " + _fmt(result["target_reduction_kgco2_m2_a"]),
            COOL,
        ),
    ]
    for i, (title, value, label, caption, color) in enumerate(fields):
        x = 60 + i * 412
        if i:
            line([(x - 27, 189), (x - 27, 294)])
        text(x, 209, title + "   /   " + label, 19, MUTED, True)
        text(x, 268, _fmt(value), 52, color, True)
        text(x, 301, caption, 17, MUTED)
    line([(58, 330), (1680, 330)])
    text(58, 382, "01    年排放量分项", 26, INK, True)
    text(58, 416, "按原生报告列示的运行排放量，单位 tCO2/年", 17, MUTED)
    for x, color, name in [(680, DES, "设计"), (785, REF, "参照")]:
        bar(x, 372, 27, 12, color)
        text(x + 36, 385, name, 18, INK)
    line([(966, 365), (966, 745)])
    parts = result["parts"]
    limit = scale(1.09 * max(a["tonnes_per_year"] for a in parts))
    for i in range(5):
        x = 157 + 169 * i
        line([(x, 454), (x, 703)], RULE, 1)
        text(x, 734, f"{limit * i / 4:g}", 16, MUTED, False, "middle")
    for i in range(3):
        d, r = parts[i], parts[i + 3]
        y = 460 + i * 89
        text(60, y + 38, d["category"], 21, INK, True)
        for j, (color, row) in enumerate(((DES, d), (REF, r))):
            width = row["tonnes_per_year"] / limit * 676
            top = y + j * 30
            bar(157, top, width, 21, color)
            text(169 + width, top + 18, _fmt(row["tonnes_per_year"], 3), 18, INK, True)
    text(1012, 382, "02    排放强度及差额", 26, INK, True)
    text(1012, 416, "差额按参照减设计计算，单位 " + unit, 17, MUTED)
    for name, x in (("分项", 1012), ("设计", 1340), ("参照", 1503), ("差额", 1678)):
        text(x, 472, name, 18, MUTED, True, "start" if x == 1012 else "end")
    line([(1012, 486), (1680, 486)], INK, 2)
    for i in range(4):
        y = 526 + i * 57
        total = i == 3
        if total:
            label, d, r = (
                "报告合计",
                result["word_design_kgco2_m2_a"],
                result["word_reference_kgco2_m2_a"],
            )
        else:
            label = parts[i]["category"]
            d, r = parts[i]["kgco2_m2_a"], parts[i + 3]["kgco2_m2_a"]
        text(1012, y, label, 21, INK, total)
        for x, v, col in (
            (1340, d, DES),
            (1503, r, INK),
            (1678, r - d, COOL if r >= d else HEAT),
        ):
            text(x, y, _fmt(v), 22, col, total, "end")
        line([(1012, y + 16), (1680, y + 16)], INK if i == 2 else RULE)
    text(1012, 745, "供暖合并电力与燃料。分项与合计分别保留两位小数。", 16, MUTED)
    line([(58, 774), (1680, 774)])
    text(58, 826, "03    逐月照明用电", 26, INK, True)
    for x, color, name in [(680, DES, "设计"), (785, REF, "参照")]:
        bar(x, 812, 27, 12, color)
        text(x + 36, 825, name, 18, INK)
    text(
        1680,
        825,
        f"核对每组 {result['lighting_types_checked']} 类房间     /     MWh",
        18,
        MUTED,
        False,
        "end",
    )
    series = [
        [
            sum(
                q["area_m2"] * q["monthly_kwh_m2"][i]
                for q in pair[key]["rooms"].values()
            )
            / 1000
            for i in range(12)
        ]
        for key in ("design", "reference")
    ]
    limit = scale(max(map(max, series)) * 1.05)
    base = 1065
    for i in range(5):
        y = base - i * 49
        text(108, y + 6, f"{limit * i / 4:g}", 16, MUTED, False, "end")
        line([(125, y), (1680, y)], RULE)
    for i in range(12):
        x = 190 + i * 129.5
        text(x, 1100, f"{i + 1:02d} 月", 17, INK, False, "middle")
        for k, color in enumerate((DES, REF)):
            value = series[k][i]
            height = value * 196 / limit
            bar(x - 38 + k * 40, base - height, 36, height, color, f"{value:.3f} MWh")
    line([(58, 1135), (1680, 1135)], INK, 1.5)
    text(
        58,
        1170,
        f"原始数据按寿命与面积折算，降幅 {_fmt(result['reduction_percent'])}%。"
        f"原生 Word 记录 {_fmt(result['word_percent'])}%。表中目标取自该报告。",
        18,
        INK,
    )
    text(
        58,
        1206,
        "照明月值按各类房间面积和单位面积月耗量汇总。仅用于复核该算例。",
        16,
        MUTED,
    )
    text(
        1680,
        1206,
        "Word   /   SHA-256    " + result["word_sha256"][:16],
        16,
        MUTED,
        False,
        "end",
    )
    return page.save(folder, "carbon")
