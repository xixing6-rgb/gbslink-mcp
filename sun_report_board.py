"""Draw original-table counts and a directed occlusion matrix. No assumed sun factors."""

from __future__ import annotations

from load_board import BG, COOL, HEAT, INK, MUTED, Sheet
from sun_tables import BANDS, percentage, require

PALETTE = ("#166d77", "#ebae53", "#c95c38", "#773949")
TINT = "#edf2ef"
ALERT = "#f9ebe1"
LIMIT = "这张日照图只适合 1 至 14 栋、最多 21 个短名称遮挡物。可先导出 CSV 查看全部记录。"


def frame(r, title, no, subtitle):
    name = r["project"]
    sheet = Sheet(f"{name} · {title}")
    sheet.rect(58, 43, 7, 90, COOL)
    sheet.text(87, 61, "SUN    /    GBSLink       日照原表复核", 19, COOL, True)
    sheet.text(87, 124, title, 44, INK, True)
    sheet.text(1682, 61, f"{no:02d}    /    02", 20, MUTED, True, "end")
    if len(name) > 32:
        name = name[:30] + "…"
    sheet.text(1682, 119, name, 24, INK, True, "end")
    sheet.text(60, 176, subtitle, 21, MUTED)
    sheet.line([(58, 205), (1682, 205)], INK, 2)
    sheet.line([(58, 1148), (1682, 1148)])
    sheet.text(
        58,
        1180,
        "来源    斯维尔日照分析    /    图内既有三表及原生 Word      ·      GBSLink 重绘，未重新计算日照。",
        17,
    )
    note = (
        "此图用于核对样图统计。原报告存在待核对项，不能据此认定项目达标。"
        if r["warnings"]
        else "此图用于核对原表，工程评价需另行核实模型、分析标准与结论。"
    )
    sheet.text(58, 1211, note, 16, MUTED)
    sheet.text(1682, 1180, "三表快照    SHA-256    " + r["sources"]["snapshot"][:16], 16, MUTED, False, "end")
    sheet.text(1682, 1211, "原生报告    SHA-256    " + r["word_sha256"][:16], 16, MUTED, False, "end")
    return sheet


def hours(r):
    houses = r["buildings"]
    pairs = sorted(houses.items(), key=lambda p: (p[1]["passed"] / p[1]["units"], int(p[0][:-1])))
    s = frame(
        r,
        "日照时数与分栋户数",
        1,
        "每一行代表一栋楼，按原表达标户数占比从低到高排列。条带等长，右侧列出实际户数。",
    )
    for n, (caption, number, color) in enumerate(
        [
            ("纳入统计", f"{len(houses)} 栋    /    {r['units']:,} 户", INK),
            ("原表达标", f"{r['passed']:,} 户", COOL),
            ("原表未达标", f"{r['failed']:,} 户", HEAT),
            ("达标户数占比", f"{r['pass_percent']:.1f}%", INK),
        ]
    ):
        x = 60 + n * 413
        s.text(x, 249, caption, 18, MUTED, True)
        s.text(x, 308, number, 39, color, True)
        if n:
            s.line([(x - 35, 231), (x - 35, 315)])
    s.line([(58, 344), (1682, 344)])
    s.text(60, 391, "楼号", 18, MUTED, True)
    for i, color in enumerate(PALETTE):
        x = 182 + 205 * i
        s.rect(x, 373, 21, 20, color)
        s.text(x + 31, 391, BANDS[i], 18, INK)
    for x, label in [(1155, "总户数"), (1323, "达标户数"), (1494, "未达标户数"), (1680, "达标率")]:
        s.text(x, 391, label, 18, MUTED, True, "end")
    left, width = 182, 829
    step = min(76, 431 / len(pairs))
    for i, (key, row) in enumerate(pairs):
        y = 411 + i * step + step / 2
        if i % 2 == 0:
            s.rect(58, y - step / 2, 1624, step, TINT)
        s.text(65, y + 7, key, 20, INK, True)
        used = 0
        for j, n in enumerate(row["bins"][:4]):
            w = n * width / row["units"]
            s.rect(left + used, y - 10, w, 20, PALETTE[j], f"{key} · {BANDS[j]} · {n} 户")
            used += w
        rate = percentage(row["passed"], row["units"])
        for x, t in [
            (1155, row["units"]),
            (1323, row["passed"]),
            (1494, row["failed"]),
            (1680, f"{rate:.1f}%"),
        ]:
            s.text(x, y + 7, t, 20, HEAT if x == 1494 else INK, x == 1680, "end")
    s.line([(58, 856), (1682, 856)])
    s.text(60, 904, "全区分档", 24, INK, True)
    s.text(1678, 903, "下列四档合计为总户数，后三档之和为原表未达标户数。", 18, MUTED, False, "end")
    for i, d in enumerate(r["bands"][:4]):
        x = 60 + i * 413
        s.rect(x, 934, 384, 5, PALETTE[i])
        s.text(x, 977, d["label"], 21, INK, True)
        s.text(x + 382, 977, f"{d['units']:,} 户", 21, INK, True, "end")
        s.text(x, 1021, f"原表  {d['printed_percent']}%", 18, MUTED)
        s.text(
            x + 382,
            1021,
            f"复算  {d['percent']:.2f}%",
            18,
            HEAT if d["review_percent"] else MUTED,
            True,
            "end",
        )
    flags = r["review_percent"]
    note = (
        ("原表占比与复算取整不一致    /    " + "、".join(flags))
        if flags
        else "四个分档的整数比例与复算取整一致。"
    )
    s.rect(58, 1057, 1624, 64, ALERT if flags else TINT)
    s.text(77, 1098, note, 20, HEAT if flags else COOL, True)
    s.text(1663, 1098, "复算占比按各档户数除以总户数计算，单项四舍五入。", 18, INK, False, "end")
    return s


def shading(r):
    houses = r["buildings"]
    rows = sorted(houses, key=lambda k: int(k[:-1]))
    all_names = {v for h in houses.values() for v in h["shaded_by"]}
    inside = [k for k in rows if k in all_names]
    outside = sorted(all_names - set(rows))
    columns = inside + outside
    require(0 < len(columns) <= 21 and all(len(n) <= 6 for n in columns), LIMIT)
    s = frame(
        r,
        "楼栋遮挡关系",
        2,
        "按行查看每栋楼受到哪些建筑遮挡，按列查看同一遮挡物涉及哪些楼栋。色块表示原表记录的关系。",
    )
    x0 = 244
    step = 1246 / len(columns)
    row_step = min(72, 532 / len(rows))
    first = 392
    last = first + len(rows) * row_step
    s.text(60, 259, f"{r['shade_links']} 条关系", 27, INK, True)
    s.text(
        1678, 258, f"{len(rows)} 栋被遮挡建筑     /     {len(columns)} 个遮挡物名称", 20, MUTED, False, "end"
    )
    for start, n, caption, c in [
        (0, len(inside), "统计楼栋", COOL),
        (len(inside), len(outside), "其他名称", HEAT),
    ]:
        if n:
            x = x0 + start * step
            s.rect(x, 282, n * step - 2, 5, c)
            if n * step >= 100:
                s.text(x + n * step / 2, 317, caption, 18, c, True, "middle")
    s.text(60, 372, "被遮挡建筑", 19, INK, True)
    s.text(1678, 372, "遮挡物数量", 19, INK, True, "end")
    for j, key in enumerate(columns):
        x = x0 + step * (j + 0.5)
        if len(key) > 3 and not key.endswith("#"):
            cut = 2 if len(key) <= 5 else 3
            s.text(x, 350, key[:cut], 16, INK, False, "middle")
            s.text(x, 373, key[cut:], 16, INK, False, "middle")
        else:
            s.text(x, 368, key, 16 if len(key) > 3 else 19, INK, True, "middle")
    totals = [0] * len(columns)
    for i, label in enumerate(rows):
        y = first + row_step * (i + 0.5)
        names = houses[label]["shaded_by"]
        s.text(60, y + 8, label, 21, INK, True)
        s.text(1678, y + 8, len(names), 22, INK, True, "end")
        for j, key in enumerate(columns):
            x = x0 + step * (j + 0.5)
            drawn = key in names
            color = (COOL if j < len(inside) else HEAT) if drawn else TINT
            tip = f"{label}   /   {key}    " + ("有记录" if drawn else "未列出")
            s.rect(x - step / 2 + 2, y - row_step / 2 + 2, step - 4, row_step - 4, color, tip)
            if drawn:
                totals[j] += 1
                s.dot(x, y, BG)
        s.line([(58, y + row_step / 2), (190, y + row_step / 2)])
    s.text(60, last + 39, "涉及楼栋数", 19, INK, True)
    for j, count in enumerate(totals):
        s.text(x0 + step * (j + 0.5), last + 39, count, 21, INK, True, "middle")
    s.line([(58, 991), (1682, 991)])
    for i, (cap, c) in enumerate(
        [("统计楼栋作为遮挡物", COOL), ("原表中的其他遮挡物", HEAT), ("原表未列出该关系", TINT)]
    ):
        x = 60 + i * 515
        s.rect(x, 1021, 33, 25, c)
        if i < 2:
            s.dot(x + 16.5, 1033.5, BG)
        s.text(x + 47, 1042, cap, 20, INK, True)
    s.text(
        60,
        1101,
        "各名称按原表归组。出现次数不能用来比较遮挡时长、遮挡面积或判定某栋楼不满足要求的具体原因。",
        20,
        MUTED,
    )
    return s


def render(folder, r):
    require(1 <= len(r["buildings"]) <= 14, LIMIT)
    first = hours(r)
    second = shading(r)
    return first.save(folder, "sun_hours") + second.save(folder, "sun_shading")
