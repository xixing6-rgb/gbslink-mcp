"""Two acoustic review sheets from native samples. No interpolation or generated contours."""

from __future__ import annotations

from bisect import bisect_right
from math import ceil, floor, hypot

from load_board import BG, COOL, HEAT, INK, MUTED, RULE, Sheet
from noise_data import FACE, LINE, PLAN, SECTION, check

EDGES = (40, 45, 50, 55, 60, 65, 70, 75)
RAMP = ("#235077", "#27799a", "#44a3a4", "#94c9ae", "#e0d99c", "#f1b067", "#df7546", "#b54333", "#76283b")
GREY = "#eef1ec"


def shade(v):
    return RAMP[bisect_right(EDGES, v)]


def tip(p, i):
    return f"X {p[0]:g} m   Y {p[1]:g} m   Z {p[2]:g} m    /    {p[i]:.1f} dB(A)"


def start(r, title, index, explain):
    s = Sheet(title)
    s.rect(0, 0, 1740, 10, INK)
    s.text(58, 56, "建筑声环境    /    SEDU 2025", 20, COOL, True)
    s.text(1682, 56, f"原生结果复核     /     {index:02d}", 19, MUTED, True, "end")
    s.text(55, 121, title, 46, INK, True)
    s.text(58, 163, explain, 20, MUTED)
    legend(s, 949, 98)
    s.line([(58, 190), (1682, 190)])
    return s


def section_view(s, series, n, column, row):
    # Use the actual direction of the slice, not an equally spaced column index.
    values = sorted({p[:2] for p in series})
    check(len(values) > 1, "垂向剖面点数不足")
    first, last = values[0], values[-1]
    distance = {p: hypot(p[0] - first[0], p[1] - first[1]) for p in values}
    width = distance[last]
    check(
        all(
            abs((p[0] - first[0]) * (last[1] - first[1]) - (p[1] - first[1]) * (last[0] - first[0]))
            < 0.05 * width
            for p in values
        ),
        "仅绘制直线垂向网格",
    )
    z = sorted({p[2] for p in series})
    check(len(z) > 1, "垂向网格缺少高度层")
    heights = z[-1] - z[0]
    ux = min(b - a for a, b in zip(sorted(distance.values()), sorted(distance.values())[1:]))
    uz = min(b - a for a, b in zip(z, z[1:]))
    check(ux > 0 and uz > 0 and len(set(p[:3] for p in series)) == len(series), "垂向剖面存在重复点")
    x0 = 110 + column * 826
    y0 = 301 + row * 272
    w, h = 710, 145
    i = column + 3
    caption = "昼间" if i == 3 else "夜间"
    sx, sy = w / (width + ux), h / (heights + uz)
    if first[1] == last[1]:
        axis = f"Y = {first[1]:g} m"
        start_label, end_label = f"X {first[0]:g} m", f"X {last[0]:g} m"
    elif first[0] == last[0]:
        axis = f"X = {first[0]:g} m"
        start_label, end_label = f"Y {first[1]:g} m", f"Y {last[1]:g} m"
    else:
        axis = "沿剖面距离"
        start_label, end_label = "0 m", f"{width:.2f} m"
    s.text(x0, y0 - 37, f"剖面 {n:02d}   ·   {caption}", 25, INK, True)
    s.text(x0 + 224, y0 - 37, axis, 18, MUTED)
    vmax = max(p[i] for p in series)
    s.text(x0 + w, y0 - 37, f"峰值  {vmax:.1f} dB(A)", 19, HEAT if i == 3 else COOL, True, "end")
    s.rect(x0, y0, w, h, GREY)
    for p in series:
        x = x0 + sx * distance[p[:2]]
        y = y0 + sy * (z[-1] - p[2])
        s.rect(x, y, max(0.5, sx * ux - 1.4), max(0.5, sy * uz - 1.4), shade(p[i]), tip(p, i))
    s.text(x0 - 13, y0 - 6, "Z / m", 15, MUTED, False, "end")
    for a in (z[0], z[-1]):
        s.text(x0 - 13, y0 + sy * (z[-1] - a + uz / 2) + 5, f"{a:g}", 16, MUTED, False, "end")
    s.text(x0, y0 + h + 25, start_label, 16, MUTED)
    s.text(x0 + w / 2, y0 + h + 25, f"{len(values)} 个位置   ×   {len(z)} 层", 16, MUTED, False, "middle")
    s.text(x0 + w, y0 + h + 25, end_label, 16, MUTED, False, "end")


def traces(s, r, groups):
    buildings = r["buildings"]
    names = sorted(buildings, key=lambda k: (-buildings[k]["day"], k))[:3]
    s.text(58, 806, "建筑沿线点  /  昼夜变化", 25, INK, True)
    where = "仅列昼间峰值最高的 3 栋。 " if len(buildings) > 3 else ""
    s.text(440, 806, where + "横轴按各栋原生点序排列，起点与方向分别取自模型。", 17, MUTED)
    for j, (txt, color) in enumerate((("昼间", HEAT), ("夜间", COOL))):
        x = 1470 + j * 122
        s.rect(x, 794, 30, 5, color)
        s.text(x + 42, 804, txt, 17, INK, True)
    lines = groups[LINE]
    vals = [value for series in lines for p in series for value in p[3:]]
    a, b = floor(min(vals) / 5) * 5, ceil(max(vals) / 5) * 5
    b = max(a + 10, b)
    for i, name in enumerate(names):
        v = buildings[name]
        line = lines[v["group"] - 1]
        x0 = 109 + i * 556
        w, h = 443, 146
        y0 = 904
        s.text(x0, 865, name[:10] + ("…" if len(name) > 10 else ""), 21, INK, True)
        s.text(x0 + w, 865, f"峰值     {v['day']:.1f}  /  {v['night']:.1f} dB(A)", 17, MUTED, False, "end")
        for tick in (a, (a + b) / 2, b):
            y = y0 + h * (b - tick) / (b - a)
            s.text(x0 - 13, y + 5, f"{tick:g}", 16, MUTED, False, "end")
            s.line([(x0, y), (x0 + w, y)], RULE, 1)
        for k, color in ((3, HEAT), (4, COOL)):
            pts = [
                (x0 + w * j / max(1, len(line) - 1), y0 + h * (b - p[k]) / (b - a))
                for j, p in enumerate(line)
            ]
            if len(pts) > 1:
                s.line(pts, color, 2.5)
            s.dot(*min(pts, key=lambda p: p[1]), color)
        s.text(x0, y0 + h + 29, "1", 16, MUTED)
        s.text(x0 + w / 2, y0 + h + 29, "组内点序", 16, MUTED, False, "middle")
        s.text(x0 + w, y0 + h + 29, str(len(line)), 16, MUTED, False, "end")
    s.text(
        58,
        1126,
        "剖面按水平距离与标高分别缩放。方块为原生采样值，折线上的圆点标出每一时段的最高值。",
        17,
        MUTED,
    )


def profiles(r, groups):
    data = groups[SECTION]
    note = (
        "前两组" if len(data) > 2 else str(len(data)) + " 组"
    ) + f"垂向网格    /    {sum(len(x) for x in data[:2])} 个采样点"
    s = start(r, "垂向剖面   /   建筑沿线", 2, note)
    for index, series in enumerate(data[:2]):
        for i in range(2):
            section_view(s, series, index + 1, i, index)
    s.line([(58, 755), (1682, 755)])
    traces(s, r, groups)
    finish(s, r)
    return s


def facades(r, groups):
    entries = r["facades"]
    names = sorted(entries, key=lambda k: (-entries[k]["day"], k))[:3]
    note = f"原生立面点   {r['counts'][FACE]:,} 个     /     网格间距 3 m     /     单位 dB(A)"
    s = start(r, "建筑立面   /   高度分布", 3, note)
    s.text(100, 240, "昼间", 25, INK, True)
    s.text(922, 240, "夜间", 25, INK, True)
    s.text(810, 240, "沿墙采样顺序   →", 18, MUTED, False, "end")
    s.text(1632, 240, "沿墙采样顺序   →", 18, MUTED, False, "end")
    for row, name in enumerate(names):
        face = entries[name]
        b = r["buildings"][name]
        series = [p for j in face["groups"] for p in groups[FACE][j - 1]]
        index = {xy: k for k, xy in enumerate(dict.fromkeys(p[:2] for p in series))}
        levels = face["levels"]
        z_index = {z: k for k, z in enumerate(reversed(levels))}
        dx = 710 / len(index)
        dy = 158 / len(levels)
        y0 = 316 + 271 * row
        for col in (0, 1):
            x0 = 100 + col * 822
            k = 3 + col
            peak = max(series, key=lambda t: t[k])
            which = "night" if col else "day"
            colour = COOL if col else HEAT
            label = name if len(name) <= 8 else name[:7] + "…"
            s.text(x0, y0 - 20, f"{label}    /    楼高 {b['height_m']:g} m", 20, INK, True)
            s.text(
                x0 + 710,
                y0 - 20,
                f"立面最高 {peak[k]:.1f}    ·    所在高度 {peak[2]:g} m",
                18,
                colour,
                True,
                "end",
            )
            s.rect(x0, y0, 710, 158, GREY)
            for p in series:
                x = x0 + index[p[:2]] * dx
                y = y0 + z_index[p[2]] * dy
                s.rect(x, y, max(0.3, dx - 1.2), max(0.3, dy - 1.2), shade(p[k]), tip(p, k))
            s.dot(x0 + (index[peak[:2]] + 0.5) * dx, y0 + (z_index[peak[2]] + 0.5) * dy, INK)
            s.text(x0 - 12, y0 + dy * 0.5 + 5, f"{levels[-1]:g}", 16, MUTED, False, "end")
            if len(levels) > 1:
                s.text(x0 - 12, y0 + 158 - dy * 0.5 + 5, f"{levels[0]:g}", 16, MUTED, False, "end")
            s.text(x0 - 12, y0 + 82, "Z / m", 15, MUTED, False, "end")
            s.text(x0, y0 + 184, f"{len(index)} 个位置   ×   {len(levels)} 层", 16, MUTED)
            s.text(x0 + 710, y0 + 184, f"1.5 m 沿线最大值    {b[which]:.1f} dB(A)", 17, INK, False, "end")
    label = "仅列昼间立面峰值最高的三栋。" if len(entries) > 3 else ""
    s.text(
        58,
        1088,
        label + "各栋按原生墙段及点序展开。横轴为采样序号，纵轴为实际高度标注，各图独立排布。",
        17,
        MUTED,
    )
    s.dot(65, 1118, INK)
    s.text(
        82,
        1125,
        "圆点标明该栋立面最高声级所在位置。立面包含多个高度，与报告采用的 1.5 m 沿线评价点分别统计。",
        17,
        MUTED,
    )
    finish(s, r)
    return s


def render(folder, r, groups):
    check(r["point_count"] <= 40000, "声环境展板点数过多，请先导出 CSV")
    files = plans(r, groups).save(folder, "noise")
    if groups[SECTION]:
        files.extend(profiles(r, groups).save(folder, "noise_sections"))
    if r.get("facades"):
        files.extend(facades(r, groups).save(folder, "noise_facades"))
    return files


def legend(s, x, y):
    s.text(x, y - 12, "声级分档    dB(A)", 16, MUTED, True)
    s.text(x + 729, y - 12, "昼夜同色标  ·  各档含下限，不含上限", 16, MUTED, False, "end")
    for j, c in enumerate(RAMP):
        s.rect(x + j * 81, y, 81, 18, c)
    for i, b in enumerate(EDGES, 1):
        s.text(x + i * 81, y + 41, str(b), 16, INK, False, "middle")
    s.text(x, y + 41, "< 40", 15, MUTED)
    s.text(x + 729, y + 41, "≥ 75", 15, MUTED, False, "end")


def finish(s, r):
    s.line([(58, 1152), (1682, 1152)])
    s.text(
        58,
        1184,
        "来源  /  斯维尔室外噪声精算  ·  colormap.xml 与原生 Word     |     GBSLink 按原始点位绘制，未插值。",
        17,
        INK,
    )
    s.text(58, 1212, "本图仅供模型与报告核对。工程评价以实际项目条件、原件和专业复核为准。", 16, MUTED)
    s.text(1682, 1184, f"原始点表    SHA-256    {r['sources']['points'][:16]}", 16, MUTED, False, "end")
    s.text(1682, 1212, f"原生报告    SHA-256    {r['word_sha256'][:16]}", 16, MUTED, False, "end")


def outline(s, x, y, w, h):
    s.line([(x, y), (x + w, y), (x + w, y + h), (x, y + h), (x, y)], RULE, 1)


def plan(s, r, groups, x0, i):
    label = "昼间" if i == 3 else "夜间"
    data = groups[PLAN][0]
    a, b, c, d = r["bounds"]
    scale = min(704 / (c - a), 498 / (d - b))
    pad = min(16, scale * 8)
    w, h = (c - a) * scale, (d - b) * scale
    x0 += 388 - w / 2
    y0 = 291 + (498 - h) / 2
    s.text(x0, 243, label, 31, INK, True)
    lo, hi = r["plan_day" if i == 3 else "plan_night"]
    s.text(x0 + w, 241, f"场地网格    {lo:.1f} – {hi:.1f} dB(A)", 21, INK, True, "end")

    def place(x, y):
        return x0 + (x - a) * scale, y0 + (d - y) * scale

    s.rect(x0 - pad, y0 - pad, w + 2 * pad, h + 2 * pad, GREY)
    outline(s, x0 - pad, y0 - pad, w + 2 * pad, h + 2 * pad)
    s.text(x0 - pad - 6, y0 + 3, "+Y", 15, MUTED, False, "end")
    for row in data:
        x, y = place(*row[:2])
        s.rect(x - pad, y - pad, 2 * pad, 2 * pad, shade(row[i]), tip(row, i))
    for series in groups[LINE]:
        xy = [place(p[0], p[1]) for p in series]
        if len(xy) < 3:
            continue
        s.line(xy + [xy[0]], BG, 6)
        s.line(xy + [xy[0]], INK, 2.2)
    occupied = []
    for name, v in sorted(r["buildings"].items()):
        x, y = place(v["x"], v["y"])
        if (
            len(name) > 5
            or any(abs(x - a) < 56 and abs(y - b) < 26 for a, b in occupied)
            or not x0 + 28 < x < x0 + w - 28
            or not y0 + 20 < y < y0 + h - 20
        ):
            continue
        occupied.append((x, y))
        width = max(35, len(name) * 11)
        s.rect(x - width / 2, y - 10, width, 20, INK)
        s.text(x, y + 5, name, 13, BG, True, "middle")
    top = max(data, key=lambda q: q[i])
    x, y = place(*top[:2])
    s.line(
        [
            (x - pad + 1, y - pad + 1),
            (x + pad - 1, y - pad + 1),
            (x + pad - 1, y + pad - 1),
            (x - pad + 1, y + pad - 1),
            (x - pad + 1, y - pad + 1),
        ],
        INK,
        3,
    )
    s.dot(x, y, INK)
    u = x0 - pad
    sy = 832
    dist = 50 if w > 150 * scale else max(1, floor((c - a) / 4))
    s.rect(u, sy - 9, dist * scale, 4, INK)
    s.rect(u, sy - 15, 2, 10, INK)
    s.rect(u + dist * scale - 2, sy - 15, 2, 10, INK)
    s.text(u + dist * scale + 12, sy, str(dist) + " m", 16, MUTED)
    s.text(x0 + w + pad, sy, f"峰值点   X {top[0]:g}    Y {top[1]:g} m", 17, MUTED, False, "end")


def building_key(s, r):
    b = r["buildings"]
    s.text(58, 911, "参评建筑  ·  沿线最大值", 25, INK, True)
    s.text(58, 951, "楼栋沿线点距地 1.5 m。原报告按整数列示。", 18, MUTED)
    s.text(58, 984, "表中分值照录软件结果，场地网格峰值另计。", 18, MUTED)
    s.text(58, 1036, f"{len(b)} 栋   /   {r['counts'][LINE]} 个沿线点", 22, INK, True)
    s.text(58, 1100, "图例", 17, INK, True)
    s.dot(137, 1093, INK)
    s.text(151, 1100, "场地峰值点", 17, MUTED)
    s.line([(280, 1093), (310, 1093)], INK, 3)
    s.text(324, 1100, "楼栋沿线", 17, MUTED)
    # Always show highest daytime level first. The CSV retains every named building.
    names = sorted(b, key=lambda k: (-b[k]["day"], k))[:4]
    x = 602
    cols = (x, x + 187, x + 350, x + 549, x + 718, x + 892, x + 1040)
    for c, title in zip(
        cols, ("建筑", "沿线点数", "昼间原值", "夜间原值", "报告昼间", "报告夜间", "报告得分")
    ):
        s.text(c, 917, title, 18, MUTED, True, "start" if c == x else "middle")
    for idx, name in enumerate(names):
        y = 966 + 45 * idx
        raw = b[name]
        word = r["reported_buildings"][name]
        s.line([(x, y - 32), (1682, y - 32)])
        label = name if len(name) <= 9 else name[:8] + "…"
        for j, (c, v) in enumerate(
            zip(
                cols,
                (
                    label,
                    raw["points"],
                    f"{raw['day']:.1f}",
                    f"{raw['night']:.1f}",
                    word["day"],
                    word["night"],
                    word["score"],
                ),
            )
        ):
            s.text(
                c,
                y,
                str(v),
                21,
                HEAT if j == 2 else COOL if j == 3 else INK,
                True,
                "start" if c == x else "middle",
            )
    s.text(
        1682,
        1132,
        ("仅列昼间最高的 4 栋。  " if len(b) > 4 else "")
        + "声级单位  dB(A)     /     全场原报告得分   "
        + r["reported_score"],
        17,
        MUTED,
        False,
        "end",
    )


def plans(r, groups):
    msg = f"离地 1.5 m    /    原生平面网格 {r['grid_m']} × {r['grid_m']} m    /    {r['counts'][PLAN]} 个点"
    s = start(r, "室外噪声   /   昼夜对照", 1, msg)
    plan(s, r, groups, 82, 3)
    plan(s, r, groups, 882, 4)
    s.line([(58, 866), (1682, 866)])
    building_key(s, r)
    finish(s, r)
    return s
