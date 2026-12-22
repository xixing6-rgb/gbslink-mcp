"""One visual scale per metric. Show the sampled domain only, without interpolation."""

from __future__ import annotations

import math
import statistics
from html import escape

from light_radiance import SEASONS
from light_review import indoor_rows, outdoor_rows
from load_board import BG, HEAT, INK, MUTED, RULE, Sheet

PAPER = "#f1f2ed"
DARK = "#123e42"
TEAL = "#0a716d"
LIGHT = "#dfe9e4"
AMBER = "#ac5526"
SHADE = ["#963e2d", "#d5824a", "#ecc293", "#f8e5cc", "#c0e0d5", "#85c1b6", "#459b94", "#176e70", "#144750"]
SUN = ["#203e53", "#385970", "#637d8a", "#8f9f9b", "#d2c9ac", "#efd68a", "#efb455", "#de7832", "#ae411e"]


def heading(bundle, title, tag, sub):
    s = Sheet(title)
    t = s.text
    s.rect(58, 40, 8, 23, TEAL)
    s.rect(70, 40, 8, 23, HEAT)
    t(92, 59, "GBSLink     /     Radiance     +     光环境对照", 18, MUTED, True)
    t(1680, 59, tag + "     /     模型  " + bundle["info"]["input_sha256"][:12], 18, MUTED, False, "end")
    s.line([(58, 83), (1680, 83)])
    t(58, 153, title, 46, INK, True)
    t(60, 198, sub, 20, MUTED)
    return s


def foot(s, bundle, line):
    p = bundle["params"]
    s.line([(58, 1126), (1680, 1126)])
    s.text(58, 1161, line, 18, MUTED)
    s.text(
        58, 1197, "DALI 随附 Radiance 独立试算     /     采样域内比较     /     未作规范判定", 17, MUTED, True
    )
    s.text(
        1680,
        1197,
        f"{p['preset']}     ·     ad {p['ad']}     ·     ab {p['ab']}     /     任务 {bundle['job'][:10]}",
        17,
        MUTED,
        False,
        "end",
    )


def tag(i):
    return chr(65 + i)


def palette(s, bounds, colors, unit):
    # Render bin limits, not midpoints. The last colour is open-ended.
    x = 1034
    for i, c in enumerate(colors):
        s.rect(x + i * 69, 124, 69, 15, c)
        s.text(x + i * 69, 161, f"{bounds[i]:.3g}", 14, MUTED, False, "middle")
    s.text(1678, 104, unit, 15, MUTED, True, "end")


def paint(v, bounds, colors):
    return colors[sum(v >= b for b in bounds[1:])]


def pin(s, x, y, r, color, tip):
    s.items.append(
        f'<circle cx="{x:.2f}" cy="{y:.2f}" r="{r:.2f}" fill="{color}"><title>{escape(tip)}</title></circle>'
    )
    if s.image:
        s.canvas.ellipse(((x - r) * 2, (y - r) * 2, (x + r) * 2, (y + r) * 2), fill=color)


def cards(n):
    cols = min(n, 3)
    rows = (n + cols - 1) // cols
    dx = (1622 + 24) / cols
    dy = (868 + 20) / rows
    for i in range(n):
        yield (58 + (i % cols) * dx, 224 + (i // cols) * dy, dx - 24, dy - 20)


def maps(folder, bundle, j, key=None):
    d = bundle["model"]
    inside = key is None
    z = d["zones" if inside else "outdoor"][j]
    pts = z["points"]
    n = len(pts)
    p = bundle["params"]
    name = z["name"]
    if inside:
        step = z["spacing_m"]
        cut = p["target_pct"]
        s = heading(
            bundle,
            name + " · 工作面采光",
            f"{n} 个室内测点",
            f"标准阴天    /    模型 Z = {pts[0][2]:g} m    /    网格 {step:g} m    /    参考线 {cut:g}%    /    图上方为北",
        )
        colors = SHADE
        bounds = [cut * k for k in (0, 0.25, 0.5, 0.75, 1, 1.25, 1.5, 2, 3)]
        unit = "室内外比值  %     /     色块左端为下限"
        data = [row[-1] for row in indoor_rows(bundle, j)]
        stem = f"light_{j + 1}"
    else:
        step = 0
        season = "12 月至日" if key == "winter" else "6 月至日"
        s = heading(
            bundle,
            name + " · " + season + "直射",
            f"{n} 个室外测点",
            f"纬度 {p['latitude']:g}°    /    真太阳时 09–15 时    /    每 10 分钟在区间中点取样    /    图上方为北",
        )
        data = [row[1] for row in outdoor_rows(bundle, j, key)]
        colors = SUN
        bounds = [0, 0.5, 1, 2, 3, 4, 5, 5.5, 6]
        unit = "太阳可见时数  h     /     色块左端为下限"
        stem = f"light_{key}_{j + 1}"
    palette(s, bounds, colors, unit)
    xmin, xmax = min(pt[0] for pt in pts), max(pt[0] for pt in pts)
    ymin, ymax = min(pt[1] for pt in pts), max(pt[1] for pt in pts)
    for i, (x, y, w, h) in enumerate(cards(len(data))):
        vals = data[i]
        s.rect(x, y, w, h, PAPER)
        s.rect(x, y, 5, 48, TEAL if inside else AMBER)
        s.text(x + 20, y + 34, f"{tag(i)}   " + d["variants"][i]["name"], 22, INK, True)
        s.text(
            x + w - 17,
            y + 34,
            f"均值 {statistics.fmean(vals):.2f}" + ("%" if inside else " h"),
            20,
            INK,
            True,
            "end",
        )
        s.line([(x + 18, y + 52), (x + w - 18, y + 52)], RULE)
        cx = x + w / 2
        cy = y + (h + 5) / 2
        scale = min((w - 62) / max(xmax - xmin + step, 1e-5), (h - 138) / max(ymax - ymin + step, 1e-5))
        r = max(1.8, min(6, 0.44 * math.sqrt(max(1, (xmax - xmin) * scale * (ymax - ymin) * scale / n))))
        for u, ((a, b, c), value) in enumerate(zip(pts, vals)):
            xx = cx + (a - (xmin + xmax) * 0.5) * scale
            yy = cy - (b - (ymin + ymax) * 0.5) * scale
            tip = f"#{u + 1}   ({a:.3f}, {b:.3f}, {c:.3f}) m   {value:.4f}" + ("%" if inside else " h")
            color = paint(value, bounds, colors)
            if inside:
                size = scale * step
                gap = min(1, 0.045 * size)
                s.rect(xx - size / 2 + gap / 2, yy - size / 2 + gap / 2, size - gap, size - gap, color, tip)
            else:
                pin(s, xx, yy, r, color, tip)
        s.line([(x + 18, y + h - 48), (x + w - 18, y + h - 48)], RULE)
        if inside:
            hit = sum(v >= cut for v in vals)
            a = f"≥ {cut:g}%    {hit} / {n}"
            b = f"占比  {100 * hit / n:.1f}%"
        else:
            a = f"无直射   {vals.count(0)} / {n}"
            b = f"全时段可见   {vals.count(6)} / {n}"
        s.text(x + 18, y + h - 17, a, 18, MUTED)
        s.text(x + w - 18, y + h - 17, b, 18, TEAL if inside else AMBER, True, "end")
    text = (
        "每格对应一个等距测点。中性透光假设，室内水平响应除以两次室外无遮挡参照的均值。参考线仅供方案对照。"
        if inside
        else "仅统计直射路径可见性。模型中第一个交点为天空且太阳在地平线上方才计时。未计入气象、反射或玻璃透射。"
    )
    foot(s, bundle, text)
    return s.save(folder, stem)


def clock(folder, bundle, j):
    z = bundle["model"]["outdoor"][j]
    p = bundle["params"]
    s = heading(
        bundle,
        z["name"] + " · 一天中的直射变化",
        "逐时对照",
        f"每格显示同时可见太阳的测点比例    /    共 {len(z['points'])} 点    /    真太阳时    /    纬度 {p['latitude']:g}°",
    )
    bounds = [k / 8 for k in range(9)]
    palette(s, [100 * v for v in bounds], SUN, "直射测点占比  %     /     色块左端为下限")
    t = s.text
    for k, (season, dec) in enumerate(SEASONS):
        y = 265 + 433 * k
        t(58, y, ("12 月至日" if k == 0 else "6 月至日") + f"     /     赤纬 {dec:+.2f}°", 25, INK, True)
        x0 = 364
        for h in range(7):
            t(x0 + 186 * h, y, f"{9 + h:02d} 时", 16, MUTED, False, "middle")
        t(1680, y, "平均可见时长", 17, MUTED, True, "end")
        rows = list(outdoor_rows(bundle, j, season))
        dy = 342 / len(rows)
        for i, (_, hrs, values) in enumerate(rows):
            top = y + 19 + i * dy
            cy = top + dy / 2
            t(58, cy + 5, tag(i) + "    " + bundle["totals"][i]["variant"], 18, INK, True)
            for ix, share in enumerate(values):
                hour, minute = divmod(545 + 10 * ix, 60)
                s.rect(
                    x0 + ix * 31,
                    top + 1,
                    30,
                    dy - 3,
                    paint(share, bounds, SUN),
                    f"{hour:02d}:{minute:02d}   {100 * share:.2f}%",
                )
            t(1680, cy + 6, f"{statistics.fmean(hrs):.2f} h", 20, INK, True, "end")
    foot(s, bundle, "横轴每小时 6 格，色块对应时段中点，各点等权。单点受照时数和逐时明细见配套 CSV。")
    return s.save(folder, f"light_clock_{j + 1}")


def overview(folder, bundle, other=None, changes=None):
    p = bundle["params"]
    cut = p["target_pct"]
    precision = other is not None
    if precision:
        ctrl = other["params"]
        sub = (
            f"主结果 {p['ad']} 次采样设置 / {p['ab']} 次漫反射上限    ·    "
            f"对照 {ctrl['ad']} / {ctrl['ab']}    ·    同一份模型和天空    ·    逐点比较"
        )
        title = "采样与反射次数的影响"
        columns = ["均值差  pp", "平均绝对差  pp", "最大绝对差  pp", "跨线 ↑", "跨线 ↓"]
    else:
        sub = f"标准阴天    /    中性透光假设    /    参考线 {cut:g}%    /    点数占比按未取整读数统计"
        title = "各房间的采光对照"
        columns = ["均值  %", "中位数  %", "最小值  %", "达到参考线", "点数占比"]
    s = heading(bundle, title, "精度复核" if precision else "室内总览", sub)
    t = s.text
    xy = (820, 1032, 1245, 1468, 1662)
    s.rect(58, 233, 1622, 53, INK)
    for x, word in [(74, "区域"), (366, "方案")]:
        t(x, 268, word, 18, BG, True)
    for x, word in zip(xy, columns):
        t(x, 268, word, 17, BG, True, "end")
    rows = []
    for j, z in enumerate(bundle["model"]["zones"]):
        for i, q in enumerate(bundle["totals"]):
            rows.append((j, z, i, q))
    height = min(110, 808 / len(rows))
    for k, (j, z, i, q) in enumerate(rows):
        top = 286 + k * height
        center = top + height / 2
        fs = 16 if height < 40 else 19
        if i % 2 == 0:
            s.rect(58, top, 1622, height, PAPER)
        if i == 0:
            s.line([(58, top), (1680, top)], MUTED)
            t(74, center + 6, z["name"], fs, TEAL, True)
        t(365, center + 6, tag(i), fs, MUTED)
        t(400, center + 6, q["variant"], fs, INK, True)
        if precision:
            u = changes[k]
            cells = [
                f"{u['mean_shift']:+.3f}",
                f"{u['mae']:.3f}",
                f"{u['max_abs']:.3f}",
                f"{u['up']}",
                f"{u['down']}",
            ]
            accent = AMBER if u["up"] + u["down"] else TEAL
        else:
            u = q["zones"][j]
            cells = [
                f"{u['mean']:.2f}",
                f"{u['median']:.2f}",
                f"{u['minimum']:.2f}",
                f"{u['count']} / {u['n']}",
                f"{u['share_pct']:.1f}%",
            ]
            accent = TEAL
            s.rect(xy[-1] - 153, center + height * 0.32, 153, 3, RULE)
            s.rect(xy[-1] - 153, center + height * 0.32, 153 * u["share_pct"] / 100, 3, TEAL)
        for k2, (x, cell) in enumerate(zip(xy, cells)):
            t(x, center + 5, cell, fs, accent if k2 in (0, 4) else INK, k2 in (0, 4), "end")
    line = (
        f"均值差为主结果减对照，pp 表示百分点。↑ 和 ↓ 分别统计从对照到主结果跨过 {cut:g}% 参考线的上升和下降点数。"
        if precision
        else "同一区域采用相同测点。均值不能替代逐点分布，参考线由设计者设定，采样域外未推断。"
    )
    foot(s, bundle, line)
    return s.save(folder, "light_precision" if precision else "light_overview")


def render(folder, main, other, changes):
    outputs = overview(folder, main)
    if other:
        outputs += overview(folder, main, other, changes)
    for i, _ in enumerate(main["model"]["zones"]):
        outputs += maps(folder, main, i)
    for i, _ in enumerate(main["model"]["outdoor"]):
        for key, _ in SEASONS:
            outputs += maps(folder, main, i, key)
        outputs += clock(folder, main, i)
    return outputs
