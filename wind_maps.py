"""VENT cell sections. Colours represent the original field values, without smooth interpolation."""

from __future__ import annotations

import bisect
import math
from collections import defaultdict

from load_board import INK, MUTED, RULE, Sheet
from wind_contour import rings

SPEED = [
    "#173754",
    "#20547b",
    "#29749a",
    "#34909e",
    "#4aa998",
    "#80b887",
    "#aed084",
    "#d9db85",
    "#f0ca67",
    "#eda352",
    "#df7540",
    "#b64830",
]
PRESSURE = [
    "#244a78",
    "#306497",
    "#4984ac",
    "#74a5bf",
    "#a0c3d3",
    "#cbdde2",
    "#f3e2c8",
    "#edc998",
    "#e9a76e",
    "#db804e",
    "#c25a35",
    "#9b3c28",
]
TEAL = "#0e766f"
AMBER = "#a6481b"


def spacing(upper, steps):
    if upper <= 0:
        return 1
    base = 10.0 ** math.floor(math.log10(upper / steps))
    return next(v * base for v in (1, 1.25, 1.5, 2, 2.5, 3, 4, 5, 6, 7.5, 8, 10) if v * base * steps >= upper)


def chart_scale(maps, pressure):
    key = "kinematic_pressure_m2_s2" if pressure else "speed_m_s"
    top = max(max(abs(i["section"][key]["maximum"]), abs(i["section"][key]["minimum"])) for i, _ in maps)
    step = spacing(top, 6 if pressure else 12)
    start = -6 if pressure else 0
    return [step * (start + x) for x in range(13)]


def colour_index(edges, value):
    return max(0, min(len(edges) - 2, bisect.bisect_right(edges, value) - 1))


def distribution(sheet, x, y, width, shares, bins, colors, unit):
    """Use the free space next to a single cut for the full distribution."""
    t = sheet.text
    t(x, y + 16, "截面面积分布    /    " + unit, 19, INK, True)
    t(x + width, y + 16, "面积占比", 17, MUTED, False, "end")
    for k, share in enumerate(shares):
        yy = y + 56 + k * 34
        a, b = bins[k : k + 2]
        name = f"{a:g} 至 {b:g}" if math.isfinite(a + b) else (f"< {b:g}" if a == -math.inf else f"≥ {a:g}")
        t(x, yy, name, 16, MUTED)
        sheet.rect(x + 146, yy - 13, width - 244, 14, "#e6ebe6")
        sheet.rect(x + 146, yy - 13, (width - 244) * share / 100, 14, colors[k])
        t(x + width, yy, f"{share:.2f}%", 16, INK, False, "end")


def draw_cells(sheet, plot, cells, scale, bins, palette, pressure):
    x, y, w, h, bounds = plot
    x0, y0, x1, y1 = bounds

    def project(p):
        return (x + w / 2 + (p[0] - (x0 + x1) / 2) * scale, y + h / 2 - (p[1] - (y0 + y1) / 2) * scale)

    bycolour = defaultdict(list)
    arrows = {}
    area = [0.0] * len(palette)
    for _, poly, a, ux, uy, _, mag, p in cells:
        value = p if pressure else mag
        idx = colour_index(bins, value)
        area[idx] += a
        for ring in reversed(rings(poly)):
            vertices = [project(v) for v in ring]
            bycolour[idx].append("M" + " L".join(f"{i:.3f} {j:.3f}" for i, j in vertices) + " Z")
            if sheet.image:
                sheet.canvas.polygon([(round(i * 2), round(j * 2)) for i, j in vertices], fill=palette[idx])
        if pressure or math.hypot(ux, uy) < 1e-6:
            continue
        cx = sum(t[0] for t in vertices) / len(vertices)
        cy = sum(t[1] for t in vertices) / len(vertices)
        col = int((cx - x) / 33)
        row = int((cy - y) / 33)
        dist = (cx - x - (col + 0.5) * 33) ** 2 + (cy - y - (row + 0.5) * 33) ** 2
        if dist > 13**2 or min(cx - x, cy - y, x + w - cx, y + h - cy) < 9:
            continue
        if dist < arrows.get((col, row), (math.inf,))[0]:
            arrows[col, row] = dist, cx, cy, math.atan2(-uy, ux), idx
    for i, paths in bycolour.items():
        # Consecutive cells share edges. A very fine stroke avoids renderer hairlines.
        colour = palette[i]
        for start in range(0, len(paths), 1500):
            d = " ".join(paths[start : start + 1500])
            sheet.items.append(
                f'<path d="{d}" fill="{colour}" stroke="{colour}" stroke-width=".12" stroke-linejoin="round"/>'
            )
    for _, xx, yy, theta, idx in arrows.values():
        colour = "#f7f7ee" if idx < 5 or idx > 10 else "#263f43"
        co, si = math.cos(theta), math.sin(theta)

        def at(a, b=0):
            return xx + co * a - si * b, yy + si * a + co * b

        sheet.line([at(-5.7), at(5.7)], colour, 1.2)
        sheet.line([at(2, -2.8), at(5.7), at(2, 2.8)], colour, 1.2)
    return [100 * v / sum(area) for v in area]


def render_one(folder, maps, height, pressure):
    total = len(maps)
    bins = chart_scale(maps, pressure)
    colors = PRESSURE if pressure else SPEED
    title = "水平截面运动压力" if pressure else "水平截面风速与风向"
    unit = "m²/s²" if pressure else "m/s"
    field = "kinematic_pressure_m2_s2" if pressure else "speed_m_s"
    cap = maps[0][0].get("iteration_cap")
    scope = f"迭代上限对照   /   {cap} 步" if cap else "原设复跑"
    sheet = Sheet("VENT · " + title)
    t = sheet.text
    t(58, 50, "VENT     /     室外风场     ·     " + scope, 19, TEAL, True)
    t(1680, 50, "GBSLink     /     计算域全截面", 17, MUTED, False, "end")
    sheet.line([(58, 70), (1680, 70)], INK, 1.5)
    t(58, 137, title, 44, INK, True)
    t(1680, 136, f"Z = {height:g} m", 35, TEAL, True, "end")
    msg = "各季同尺度、同色标，" if total > 1 else "当前仅显示一个工况，"
    t(58, 181, "按求解坐标的固定标高截取。" + msg + "空白处无截交流体单元。", 19, MUTED)
    t(1680, 181, "X 向右    /    Y 向上", 18, MUTED, False, "end")
    t(58, 242, "运动压力  /  " + unit if pressure else "三维风速  /  " + unit, 19, INK, True)
    if not pressure:
        t(58, 272, "箭头仅示水平投影方向", 16, MUTED)
    else:
        t(58, 272, "按原始量纲保留 p 值", 16, MUTED)
    left, right = 336, 1658
    step = (right - left) / 12
    for n, color in enumerate(colors):
        sheet.rect(left + n * step, 217, step + 0.15, 24, color)
    for n, value in enumerate(bins):
        t(left + n * step, 268, f"{value:g}", 16, MUTED, False, "middle")
    width = (1622 - (total - 1) * 34) / total
    bnds = [i["section"]["xy_bounds_m"] for i, _ in maps]
    scale = min(min((width - 6) / (x1 - x0), 457 / (y1 - y0)) for x0, y0, x1, y1 in bnds)
    shares = []
    for pos, (info, cells) in enumerate(maps):
        x = 58 + pos * (width + 34)
        right = x + width
        sheet.line([(x, 305), (right, 305)], RULE)
        t(x, 345, info["season"], 28, INK, True)
        t(
            right,
            343,
            f"{info['wind_speed_m_s']:g} m/s    ·    {info['direction_deg']:g}°",
            21,
            INK,
            True,
            "end",
        )
        converged = info["solver_reported_convergence"]
        t(x, 377, f"{info['section']['section_cells']:,} 个截交单元", 16, MUTED)
        t(
            right,
            377,
            f"{info['iteration']} 步   /   " + ("日志声明收敛" if converged else "未声明收敛"),
            16,
            TEAL if converged else AMBER,
            True,
            "end",
        )
        plot = (x, 398, width * 0.55 if total == 1 else width, 457, bnds[pos])
        s = draw_cells(sheet, plot, cells, scale, bins, colors, pressure)
        if total == 1:
            distribution(sheet, x + width * 0.57, 405, width * 0.43, s, bins, colors, unit)
        shares.append(s)
        distance = 10 ** math.floor(math.log10(110 / scale))
        distance *= max(v for v in (1, 2, 5, 10) if v * distance * scale <= 110)
        end = x + distance * scale
        sheet.line([(x, 879), (x, 885), (end, 885), (end, 879)], INK, 1.6)
        t(end + 10, 889, f"{distance:g} m", 15, MUTED)
        t(right, 889, f"截面面积   {info['section']['area_m2']:,.0f} m²", 16, MUTED, False, "end")
        sheet.line([(x, 916), (right, 916)], RULE)
        values = info["section"][field]
        for n, (label, key) in enumerate(
            [("最低", "minimum"), ("面积加权均值", "area_mean"), ("最高", "maximum")]
        ):
            anchor = ["start", "middle", "end"][n]
            xx = x + width * n / 2
            t(xx, 948, label, 16, MUTED, False, anchor)
            t(xx, 988, f"{values[key]:.3f}", 26, INK, True, anchor)
        curr = x
        for share, c in zip(s, colors):
            length = width * share / 100
            if length > 0:
                sheet.rect(curr, 1014, length, 18, c, f"面积占比 {share:.2f}%")
            curr += length
    t(58, 1073, "横条表示各色阶占截面流体面积的比例。统计覆盖整个求解域，包含来流区与远场。", 18, MUTED)
    msg = (
        "各季求解坐标与建筑朝向可能不同，未做场地配准。请核对地面标高、网格与工况后使用。"
        if all(i["solver_reported_convergence"] for i, _ in maps)
        else "有工况未取得收敛声明。该图仅供排查，暂不用于方案评判。"
    )
    t(58, 1114, msg, 20, TEAL if all(i["solver_reported_convergence"] for i, _ in maps) else AMBER, True)
    sheet.line([(58, 1151), (1680, 1151)], INK)
    t(
        58,
        1183,
        "VENT 隔离复跑。四交点翘曲面采用双线性交线近似，同一单元分离的截面合并统计。流场按原值着色。"
        if any(info.get("contour") for info, _ in maps)
        else "原始输入来自 VENT，在独立副本中使用随附求解器计算。沿单元边线截交，按单元原值着色，未做空间插值。",
        16,
        MUTED,
    )
    t(
        58,
        1212,
        "运动压力单位取自原始场文件，未换算成 Pa。"
        if pressure
        else "风速为 Ux、Uy、Uz 的合成模长。箭头抽取自局部单元，长度不表示风速。",
        15,
        MUTED,
    )
    t(1680, 1199, "MCP    /    截面诊断图", 17, MUTED, False, "end")
    filename = "wind_pressure" if pressure else "wind_speed"
    if cap:
        filename += f"_limit_{cap}"
    return sheet.save(folder, filename), {
        "field": field,
        "unit": unit,
        "edges": bins,
        "colors": colors,
        "area_share_percent": {info["case"]: s for (info, _), s in zip(maps, shares)},
    }


def render(folder, maps, height):
    outputs = []
    for pressure in (False, True):
        files, legend = render_one(folder, maps, height, pressure)
        for info, _ in maps:
            info["section"][legend["field"]]["legend"] = {
                "edges": legend["edges"],
                "colors": legend["colors"],
                "unit": legend["unit"],
                "area_share_percent": legend["area_share_percent"][info["case"]],
            }
        outputs.extend(files)
    return outputs
