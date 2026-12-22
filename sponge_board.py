"""Two SPON sheets. Use the original displayed quantities throughout."""

from __future__ import annotations

from collections import defaultdict

from load_board import BG, HEAT, INK, MUTED, Sheet

BLUE = "#265073"
FAINT = "#e9efec"
WARN = "#f8ede2"
AQUA = "#006f6b"


def fmt(x):
    if x is None:
        return "—"
    return f"{x:,.2f}" if abs(x) < 1e6 else f"{x:.3g}"


def title(data, text, page):
    s = Sheet(text)
    s.text(64, 62, "SPON    /    海绵城市设计专篇      ·      原生 Word 复核", 20, AQUA, True)
    s.text(1676, 62, f"{page:02d}    /    02", 21, MUTED, True, "end")
    s.line([(64, 88), (1676, 88)])
    s.text(64, 165, text, 46, INK, True)
    x = data["overview"]
    source = "含外部提供的工程概况" if x["provided"] else "沿用样图或原项目已有概况"
    color = HEAT if x["provided"] else MUTED
    s.text(1676, 142, source, 22, color, True, "end")
    s.text(
        1676,
        176,
        f"已核对 {len(x['confirmed'])} / 6 项概况     ·     字段一致性不代表资料真实",
        17,
        MUTED,
        False,
        "end",
    )
    s.line([(64, 1145), (1676, 1145)])
    s.text(
        64,
        1190,
        f"来源  /  SPON    ·    Word SHA-256   {data['word_sha256'][:16]}…    ·    表号按文档顺序从 1 起算",
        18,
        MUTED,
    )
    s.text(1676, 1190, "仅复核报告数据，未重新模拟或判定达标", 18, MUTED, True, "end")
    return s


def rates(data):
    s = title(data, "五项指标在原报告中的取值", 1)
    tabs = data["tables"]
    top = data["disagreements"]
    s.text(
        64,
        230,
        f"计算表与汇总表有 {top} 项差异。横条表示计算表，深色短线表示上位规划。",
        23,
        HEAT if top else MUTED,
        True,
    )
    s.text(1676, 230, "数值单位为 %    /    差值单位为百分点", 19, MUTED, False, "end")
    s.rect(64, 273, 1612, 56, INK)
    s.text(86, 310, "指标", 19, BG, True)
    for j, n in enumerate((0, 25, 50, 75, 100)):
        s.text(368 + j * 113, 310, str(n), 16, BG, False, "middle")
    for x, label in [(994, "上位规划"), (1150, "计算表"), (1310, "方案设计"), (1460, "差值"), (1640, "复算")]:
        s.text(x, 310, label, 19, BG, True, "end")
    for j, x in enumerate(data["indicators"]):
        y = 330 + j * 115
        if x["delta_pp"]:
            s.rect(64, y, 1612, 114, WARN)
        s.text(86, y + 52, x["name"], 22, INK, True)
        s.text(86, y + 84, f"计算表 {x['table']:02d}   /   汇总表 {tabs['summary']:02d}", 16, MUTED)
        s.rect(368, y + 46, 452, 19, "#dae3df")
        s.rect(368, y + 46, 4.52 * x["detail_pct"], 19, AQUA)
        u = 368 + 4.52 * x["summary_target_pct"]
        s.line([(u, y + 36), (u, y + 75)], INK, 4)
        for xx, k in zip(
            [994, 1150, 1310, 1460, 1640],
            ["summary_target_pct", "detail_pct", "summary_pct", "delta_pp", "check_pct"],
        ):
            c = HEAT if k == "delta_pp" and x[k] != 0 else INK
            v = f"{x[k]:+.2f}" if k == "delta_pp" and x[k] else fmt(x[k])
            s.text(xx, y + 65, v, 24, c, k in ("detail_pct", "delta_pp"), "end")
        s.line([(64, y + 114), (1676, y + 114)])
    s.text(64, 965, "如何读这张表", 25, INK, True)
    s.text(
        64,
        1008,
        "差值取计算表减方案设计。复算用分区面积、设施容积及去除率或相应面积比，依据原表显示精度。破折号表示没有独立复算值。",
        20,
        MUTED,
    )
    a, b = data["indicators"][:2]
    s.text(
        64,
        1051,
        f"正文列示的年径流总量与污染控制率分别为 {fmt(a['body_pct'])}%、{fmt(b['body_pct'])}%。自评表 {tabs['final']:02d} 列示 {fmt(a['self_pct'])}%、{fmt(b['self_pct'])}%。",
        20,
        MUTED,
    )
    period = data["period"]
    label = "原表留空" if period["design_y"] is None else fmt(period["design_y"]) + " 年"
    s.text(
        64,
        1094,
        "暴雨重现期方案值  /  " + label + "。存在不同取值时，请先核对原生计算依据和自评版本。",
        20,
        HEAT if top else MUTED,
        True,
    )
    return s


def storage(data):
    s = title(data, "调蓄需求与设施容积", 2)
    a = data["overall"]
    p = data["tables"]
    s.text(
        64,
        225,
        f"报告列示汇水面积 {fmt(a['area_m2'])} m²    /    设计降雨量 {fmt(a['rain_mm'])} mm    /    控制率目标 {fmt(a['target_pct'])}%",
        22,
        MUTED,
    )
    for idx, (k, label, col) in enumerate(
        [
            ("required_m3", "所需调蓄容积", BLUE),
            ("storage_m3", "设施调蓄容积", AQUA),
            ("difference_m3", "设施减所需", HEAT if a["difference_m3"] < 0 else INK),
        ]
    ):
        x = 64 + idx * 545
        s.rect(x, 262, 521, 147, FAINT)
        s.text(x + 26, 307, label + "    /    m³", 20, MUTED, True)
        s.text(x + 26, 378, ("+" if idx == 2 and a[k] > 0 else "") + fmt(a[k]), 47, col, True)
    zones = data["areas"]
    s.text(64, 473, "汇水分区", 26, INK, True)
    s.text(874, 473, "所需   /   设施    ·    m³", 18, MUTED, False, "end")
    s.text(964, 473, "设施构成", 26, INK, True)
    s.text(1676, 473, "合计容积    ·    m³", 18, MUTED, False, "end")
    s.line([(918, 448), (918, 939)])
    for x1, x2 in [(64, 874), (964, 1676)]:
        s.line([(x1, 495), (x2, 495)])
    zmax = max([0.001] + [max(z["required_m3"], z["storage_m3"]) for z in zones])
    for i, z in enumerate(zones[:5]):
        y = 512 + i * 78
        s.text(64, y + 33, f"分区 {i + 1:02d}", 19, INK, True)
        s.rect(170, y + 9, 395, 12, FAINT)
        s.rect(170, y + 28, 395, 12, FAINT)
        s.rect(170, y + 9, 395 * z["required_m3"] / zmax, 12, BLUE)
        s.rect(170, y + 28, 395 * z["storage_m3"] / zmax, 12, AQUA)
        s.text(724, y + 33, fmt(z["required_m3"]), 22, BLUE, True, "end")
        s.text(874, y + 33, fmt(z["storage_m3"]), 22, AQUA, True, "end")
    if len(zones) > 5:
        s.text(64, 932, f"列出前 5 个分区。共 {len(zones)} 个，详见 CSV。", 18, MUTED)
    categories = defaultdict(float)
    for e in data["facilities"]:
        categories[e["type"]] += e["storage_m3"]
    sums = sorted(categories.items(), key=lambda v: -v[1])
    if len(sums) > 5:
        sums = sums[:4] + [("其余设施", sum(n for _, n in sums[4:]))]
    for i, (name, value) in enumerate(sums):
        y = 512 + i * 78
        s.text(964, y + 32, name if len(name) <= 9 else name[:8] + "…", 20, INK, True)
        s.rect(1190, y + 14, 298, 16, FAINT)
        s.rect(1190, y + 14, 298 * value / max(0.001, a["storage_m3"]), 16, AQUA)
        s.text(1676, y + 32, fmt(value), 22, INK, True, "end")
    if len(zones) <= 3 and len(sums) <= 3:
        s.rect(64, 770, 810, 154, FAINT)
        s.rect(964, 770, 712, 154, FAINT)
        s.text(89, 813, "分区面积与控制率", 21, INK, True)
        for i, z in enumerate(zones):
            s.text(
                89,
                848 + 30 * i,
                f"{i + 1:02d}    /    {fmt(z['area_m2'])} m²     ·     {fmt(z['rate_pct'])}%",
                18,
                MUTED,
            )
        s.text(989, 813, "单位硬化面积调蓄容积", 21, INK, True)
        unit = data["unit_storage"]
        s.text(
            989,
            859,
            f"列示 {fmt(unit['printed'])}    /    复算 {fmt(unit['recomputed'])}   m³ / 1000 m²",
            21,
            AQUA,
            True,
        )
        s.text(
            989, 895, f"分母取表 {unit['table']:02d} 的硬化面积 {fmt(unit['impervious_m2'])} m²。", 17, MUTED
        )
    s.line([(64, 960), (1676, 960)])
    s.text(
        64,
        1002,
        f"上条取表 {p['required']:02d} 的所需容积，下条取表 {p['facilities']:02d} 的设施容积。分区按原报告顺序编号，分区内可用容积需要分别核对。",
        20,
        MUTED,
    )
    unit = data["unit_storage"]
    s.text(
        64,
        1047,
        f"单位硬化表 {unit['table']:02d} 的设施容积列合计 {fmt(unit['subtotal_m3'])} m³，设施表列示 {fmt(a['storage_m3'])} m³。",
        20,
        HEAT if unit["subtotal_m3"] != a["storage_m3"] else MUTED,
        True,
    )
    limits = data["region_limits"]
    region = f"窗体分区给出的控制率范围 {fmt(limits[0])}% 至 {fmt(limits[1])}%。" if limits else ""
    s.text(64, 1092, region + "所需容积沿用原表，未用仅保留两位小数的综合系数替换原值。", 20, MUTED)
    return s


def render(folder, result):
    return rates(result).save(folder, "sponge_rates") + storage(result).save(folder, "sponge_storage")
