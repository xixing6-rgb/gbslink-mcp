"""SUN layer evidence. Fixed comparison scale, no invented time values, no interpolation."""

from __future__ import annotations

import math
from collections import defaultdict
from load_board import Sheet, INK, MUTED
from sun_records import tag_key

COLOURS = [
    "#283956",
    "#334f75",
    "#2d668b",
    "#2b819a",
    "#24969c",
    "#42a5a0",
    "#70b59d",
    "#99c6a1",
    "#bdd19d",
    "#dfd999",
    "#f6db93",
    "#faca78",
    "#faaf5b",
    "#f28d46",
    "#de6837",
    "#bd4531",
    "#8f2a2e",
]
TEAL = "#006e70"
RUST = "#ae462c"


def palette(n):
    if n == 1:
        return [COLOURS[5]]

    def colour(x):
        i = min(int(x), len(COLOURS) - 2)
        first, second = COLOURS[i : i + 2]
        values = [[int(hexval[k : k + 2], 16) for k in [1, 3, 5]] for hexval in (first, second)]
        return "#" + "".join(f"{round(a + (x - i) * (b - a)):02x}" for a, b in zip(*values))

    return [colour(16 * r / (n - 1)) for r in range(n)]


def frame(block):
    xs = sorted({v.x for v in block})
    ys = sorted({v.y for v in block})
    gaps = [z - a for axis in (xs, ys) for a, z in zip(axis, axis[1:])]
    pitch = min(gaps, default=10_000_000)
    aligned = all(step % pitch == 0 for step in gaps)
    return xs[0], ys[0], xs[-1], ys[-1], pitch, aligned


def plan(sheet, block, geometry, colors, x, y, w, h):
    # Use label centres in their original orientation. Leave gaps where no labels were found.
    xmin, ymin, xmax, ymax, step, aligned = geometry
    s = min((w - 18) / (xmax - xmin + step), (h - 18) / (ymax - ymin + step))
    mark = min(24, step * s) if aligned else min(3, step * s)
    mark = max(0.5, mark)
    dx = x + (w - (xmax - xmin) * s - mark) * 0.5
    dy = y + (h - (ymax - ymin) * s - mark) * 0.5
    sheet.rect(x, y, w, h, "#edeee8")
    paths = defaultdict(list)
    crowded = step * s < 0.5
    if crowded:
        raise ValueError("文字中心间距相对图幅过小，请缩小范围后分区导出")
    for v in block:
        u = dx + (v.x - xmin) * s
        t = dy + (ymax - v.y) * s
        paths[v.tag].append(f"M{u:.3f} {t:.3f}h{mark:.3f}v{mark:.3f}h-{mark:.3f}Z")
        if sheet.image:
            x0 = round(u * 2)
            y0 = round(t * 2)
            sheet.canvas.rectangle(
                (x0, y0, max(x0, round((u + mark) * 2) - 1), max(y0, round((t + mark) * 2) - 1)),
                fill=colors[v.tag],
            )
    for tag, paths_for_tag in paths.items():
        sheet.items.append(
            f'<path shape-rendering="crispEdges" fill="{colors[tag]}" d="{"".join(paths_for_tag)}"><title>标记 {tag}</title></path>'
        )


def grid_table(sh, groups, labels, colours):
    # Keep each label in its own row. One shared scale for the within-row count bars.
    columns = 3 if len(labels) > 16 else 2
    rows = math.ceil(len(labels) / columns)
    line = min(34, 251 / rows)
    span = 1620 / columns
    width = span - 32
    slot = (width - 127) / len(groups)
    top = max(max(g["counts"].values()) for g in groups)
    for c in range(columns):
        part = labels[c * rows : (c + 1) * rows]
        if not part:
            continue
        x = 62 + c * span
        sh.text(x, 846, "原标记", 15, MUTED)
        for j, g in enumerate(groups):
            sh.text(x + 127 + slot * (j + 1), 846, f"组 {g['group']:02d}", 15, MUTED, True, "end")
        sh.line([(x, 855), (x + width, 855)])
        for k, tag in enumerate(part):
            y = 858 + line * (k + 0.72)
            sh.rect(x, y - 12, 14, 14, colours[tag])
            sh.text(x + 25, y, tag, 16, INK, True)
            for j, g in enumerate(groups):
                count = g["counts"].get(tag, 0)
                right = x + 127 + slot * (j + 1)
                sh.rect(right - slot + 7, y - 13, (slot - 9) * count / top, 16, "#e2eae7")
                sh.text(right, y, f"{count:,}", 15, INK if count else MUTED, align="end")


def comparison(sh, src, template, groups, names, colors):
    xmin, ymin, xmax, ymax, *_ = template
    repeated = src.total > 1
    width = (1620 - 32 * (len(groups) - 1)) / len(groups)
    for i, item in enumerate(groups):
        no = item["group"]
        x = 60 + i * (width + 32)
        first = item["first_handle"]
        last = item["last_handle"]
        sh.text(x, 238, f"组 {no:02d}", 25, INK, True)
        sh.text(x + width, 236, f"{first}  —  {last}", 16, MUTED, False, "end")
        plan(sh, src.group(no), template, colors, x, 255, width, 424)
        if no == 1:
            descriptor = "对照基准仅取导出顺序第一组" if repeated else "单组标注"
        elif item["same_labels_as"]:
            descriptor = f"与组 {item['same_labels_as']:02d} 的标记逐点相同"
        else:
            descriptor = f"与组 01 有 {item['different_from_first']:,} 个标记不同"
        sh.text(x, 713, descriptor, 17, RUST if item["different_from_first"] else TEAL, True)
        sh.text(x + width, 713, f"{len(item['counts'])} 类", 17, MUTED, False, "end")
    sh.text(
        60,
        751,
        f"文字中心范围（m）    X   {xmin / 1e7:g}  至  {xmax / 1e7:g}          Y   {ymin / 1e7:g}  至  {ymax / 1e7:g}",
        16,
        MUTED,
    )
    sh.text(1680, 751, "图上方为 +Y     ·     灰底为未标注区     ·     不补点", 16, MUTED, False, "end")
    sh.line([(60, 770), (1680, 770)])
    sh.text(60, 813, "标记频数", 24, INK, True)
    sh.text(1680, 812, "单位为条，底纹长度按同页最大频数缩放。每组单独计数。", 16, MUTED, False, "end")
    grid_table(sh, groups, names, colors)


def one_grid(sh, src, template, group, names, colors):
    no = group["group"]
    xmin, ymin, xmax, ymax, *_ = template
    sh.text(60, 242, f"组 {no:02d}　/　标注分布", 25, INK, True)
    sh.text(955, 240, f"句柄　{group['first_handle']}  —  {group['last_handle']}", 16, MUTED, False, "end")
    plan(sh, src.group(no), template, colors, 60, 263, 895, 770)
    sh.text(
        60,
        1068,
        f"文字中心范围（m）   X  {xmin / 1e7:g} 至 {xmax / 1e7:g}       Y  {ymin / 1e7:g} 至 {ymax / 1e7:g}",
        17,
        MUTED,
    )
    sh.text(60, 1100, "图上方为 +Y。灰底为未标注区，未对缺失处补点。", 16, MUTED)
    sh.line([(986, 224), (986, 1100)])
    sh.text(1020, 242, "标记频数", 25, INK, True)
    sh.text(1680, 240, f"{src.size:,} 条    /    {len(group['counts'])} 类", 18, TEAL, True, "end")
    for x, label in [(1020, "原标记"), (1150, "频数分布"), (1568, "条数"), (1680, "占比")]:
        sh.text(x, 283, label, 16, MUTED, False, "end" if x >= 1568 else "start")
    sh.line([(1020, 295), (1680, 295)])
    step = min(59, 730 / len(names))
    peak = max(group["counts"].values())
    for i, key in enumerate(names):
        n = group["counts"].get(key, 0)
        y = 305 + step * (i + 0.74)
        sh.rect(1020, y - 13, 14, 14, colors[key])
        sh.text(1046, y, key, 17, INK, True)
        sh.rect(1150, y - 13, 306, 13, "#e9ede9")
        sh.rect(1150, y - 13, 306 * n / peak, 13, colors[key])
        sh.text(1568, y, f"{n:,}", 17, INK if n else MUTED, False, "end")
        sh.text(1680, y, f"{100 * n / src.size:.2f}%", 17, MUTED, False, "end")
    sh.line([(1020, 1050), (1680, 1050)])
    sh.text(1020, 1087, f"分母为本组的 {src.size:,} 条标记，色标与整组对照图一致。", 17, MUTED)


def render(folder, src, choice, info):
    template = frame(src.group(1))
    names = sorted({v.tag for v in src.rows}, key=tag_key)
    if len(names) > 36:
        raise ValueError("标记超过 36 类，请分区核对")
    colors = dict(zip(names, palette(len(names))))
    info["legend"] = colors
    info["xy_bounds_mm"] = [q / 10000 for q in template[:4]]
    ids = [choice] if choice else list(range(1, src.total + 1))
    pages = []
    while ids:
        count = 2 if len(ids) == 4 else 3
        pages.append(ids[:count])
        ids = ids[count:]
    files = []
    for page, numbers in enumerate(pages, 1):
        groups = [info["groups"][i - 1] for i in numbers]
        repeated = src.total > 1
        title = (
            "日照标注　/　重复网格对照"
            if repeated and not choice
            else "日照标注　/　指定组分布"
            if repeated
            else "日照标注　/　分布与频数"
        )
        sh = Sheet(title)
        sh.text(60, 54, "GBSLINK    /    SUN     ·     日照分析", 18, TEAL, True)
        sh.text(
            1680, 54, f"工作图图层回读      /      {page:02d}   —   {len(pages):02d}", 17, MUTED, False, "end"
        )
        sh.line([(60, 76), (1680, 76)], INK, 1.5)
        sh.text(58, 137, title, 43, INK, True)
        sh.text(
            1680,
            131,
            f"{len(src.rows):,} 条标注     /     {src.size:,} 个平面位置     /     {src.total} 组",
            24,
            INK,
            True,
            "end",
        )
        subtitle = (
            f"各组之间有 {src.multiple_labels:,} 个位置的标记不同。组号按导出次序排列，工况与时段待核对。"
            if repeated
            else "日-结果图层的文字标记按原文分档。图上方为模型 +Y，未推定地理北向。"
        )
        sh.text(60, 175, subtitle, 19, RUST if repeated else MUTED)
        sh.text(1680, 175, "日-结果    /    原标记分类", 17, MUTED, False, "end")
        sh.line([(60, 196), (1680, 196)])
        if choice:
            one_grid(sh, src, template, groups[0], names, colors)
        else:
            comparison(sh, src, template, groups, names, colors)
        sh.line([(60, 1130), (1680, 1130)])
        sh.text(
            60,
            1166,
            "图例保留原始数字和加号。标注中心与测点位置可能不同，须核对图纸单位、分析高度和工况。",
            17,
            MUTED,
        )
        sh.text(60, 1199, f"GBSSUNCSV    /    SHA-256    {src.sha[:24]}…", 15, MUTED)
        sh.text(1680, 1199, "MCP 数据重绘    /    未判定达标率", 16, TEAL, True, "end")
        stem = "sun_labels" if len(pages) == 1 else f"sun_labels_{page:02d}"
        files.extend(sh.save(folder, stem))
    return files
