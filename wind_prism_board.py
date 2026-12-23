"""Deterministic, cell-resolved SVG and PNG wind-study sheets. No interpolated isolines."""

from __future__ import annotations

import math

import numpy as np

from load_board import BG, INK, MUTED, RULE, Sheet

COLD = "#026782"
TEAL = "#087771"
WARM = "#bd502d"
PAPER = "#eef1ea"
DARK = "#223b42"
WALL = "#171f23"
WHITE = "#ffffff"
GRAD = [
    "#19334d",
    "#234f70",
    "#266e86",
    "#299399",
    "#60b4a7",
    "#acccad",
    "#e1dcaa",
    "#fad58c",
    "#ef9958",
    "#d2633d",
    "#ad3733",
]
SHIFT = ["#155479", "#3684a1", "#83b8c4", "#c9dfe0", "#f0efe8", "#f5d9bb", "#e9ac75", "#d37342", "#a93730"]
DIRECTIONS = {"W": "西", "E": "东", "N": "北", "S": "南"}
VARIABLES = [
    ("Ux", "#547ba1"),
    ("Uy", "#aa6db1"),
    ("Uz", "#97a633"),
    ("k", "#147978"),
    ("epsilon", "#d59a31"),
    ("p", "#c44829"),
]


def tag(i):
    return chr(65 + i)


def heading(main, title, number, sub):
    p = main["info"]["parameters"]
    s = Sheet(title)
    t = s.text
    s.rect(58, 40, 8, 23, TEAL)
    s.rect(70, 40, 8, 23, WARM)
    t(92, 59, "GBSLink     /     VENT     +     工程风场", 18, MUTED, True)
    t(
        1680,
        59,
        f"{number}     /     {DIRECTIONS[p['wind_from']]}风   {p['speed_m_s']:g} m/s     ·     {p['preset']}     /     模型  "
        + main["info"]["input_sha256"][:12],
        18,
        MUTED,
        False,
        "end",
    )
    s.line([(58, 83), (1680, 83)])
    t(58, 153, title, 44, INK, True)
    t(60, 198, sub, 20, MUTED)
    return s


def foot(s, main, line):
    s.line([(58, 1126), (1680, 1126)])
    s.text(58, 1161, line, 18, MUTED)
    s.text(
        58,
        1197,
        "VENT 随附求解器独立试算     /     均匀来流，定常 k-ε，挡片不透风     /     无 CAD 原生报告或规范判定",
        17,
        MUTED,
        True,
    )
    s.text(1680, 1197, "任务  " + main["info"]["job"][:12], 17, MUTED, False, "end")


def quality(main):
    accepted = main["result"]["accepted"]
    label = "全部通过计算质量检查" if accepted else "存在未通过的工况，暂不比较风速"
    s = heading(
        main,
        "求解收敛与通量核对",
        "01   /   计算质量",
        label + "。曲线为每一步的初始残差，横轴为迭代步，对数纵轴下限 10⁻⁸。",
    )
    t = s.text
    for j, (name, c) in enumerate(VARIABLES):
        x = 1010 + j * 110
        s.line([(x, 139), (x + 23, 139)], c, 3)
        t(x + 30, 145, "ε" if name == "epsilon" else name, 18, INK, True)
    maximum = max(max(max(v) for v in x["residuals"].values()) for x in main["data"])
    top = max(0, math.ceil(math.log10(max(maximum, 1))))
    for i, (case, d) in enumerate(zip(main["cases"], main["data"], strict=True)):
        x = 58 + i % 2 * 825
        y = 240 + i // 2 * 437
        q = case["quality"]
        passed = q["accepted"]
        last = q["step"]
        t(x, y + 24, f"{tag(i)}    {case['variant']}", 24, INK, True)
        t(x + 780, y + 24, "通过" if passed else "停止对比", 19, TEAL if passed else WARM, True, "end")
        a = x + 68
        w = 700
        b = y + 63
        h = 185

        def yy(v):
            return b + h * (top - v) / (top + 8)

        for exponent in sorted({-8, -6, -4, -2, 0, top}):
            ty = yy(exponent)
            s.line([(a, ty), (a + w, ty)], DARK if exponent == -4 else RULE, 1)
            t(a - 12, ty + 5, "1" if exponent == 0 else f"1e{exponent}", 14, MUTED, exponent == -4, "end")
        for key, col in VARIABLES:
            line = [
                (a + w * k / max(1, last - 1), yy(math.log10(max(1e-8, v))))
                for k, v in enumerate(d["residuals"][key])
            ]
            s.line(line, col, 1.6 if key != "p" else 2.4)
        for step in sorted({1, last, *([last // 2] if last >= 20 else [])}):
            t(a + w * (step - 1) / max(1, last - 1), b + h + 23, str(step), 15, MUTED, False, "middle")
        t(
            x,
            y + 314,
            ("求解器声明收敛" if q["solver_reported_convergence"] else "未声明收敛")
            + f"    ·    {last} 步    /    末步最大初残差   {max(q['final_step_initial_residuals'].values()):.3g}",
            18,
            INK,
            True,
        )
        t(
            x,
            y + 348,
            f"进、出流量    {q['inlet_m3_s']:,.4f}    /    {q['outlet_m3_s']:,.4f} m³/s",
            17,
            MUTED,
        )
        t(
            x,
            y + 380,
            f"相对通量差    {q['relative_imbalance']:.3g}       局部误差    {q['local_error']:.3g}       空气格    {case['mesh']['cells']:,}",
            17,
            MUTED,
        )
        s.line([(x, y + 407), (x + 780, y + 407)])
    if len(main["cases"]) <= 2:
        t(60, 711, "末步初残差明细", 26, INK, True)
        t(1670, 711, "六项分别判定，超过 1e-4 的项目用橙色标出", 17, MUTED, False, "end")
        for j, (name, col) in enumerate(VARIABLES):
            t(480 + 228 * j, 766, "ε" if name == "epsilon" else name, 20, INK, True, "end")
        s.line([(60, 783), (1675, 783)])
        for i, c in enumerate(main["cases"]):
            y = 829 + i * 61
            t(62, y, f"{tag(i)}    " + c["variant"], 18, INK, True)
            for j, (name, _) in enumerate(VARIABLES):
                val = c["quality"]["final_step_initial_residuals"][name]
                t(480 + 228 * j, y, f"{val:.5g}", 20, WARM if val > 1e-4 else TEAL, True, "end")
            s.line([(60, y + 21), (1675, y + 21)])
        t(60, 984, "读图说明", 22, INK, True)
        t(
            60,
            1026,
            "入口和出口流量均以正值显示，取自实际写出的面通量。相对通量差为两者差值的绝对值除以入口流量。",
            18,
            MUTED,
        )
        t(
            60,
            1067,
            "初残差取每一步求解前的数值。一次线性求解结束的残差很小，仍需检查外层 SIMPLE 迭代的收敛声明。",
            18,
            MUTED,
        )
    foot(
        s,
        main,
        "须同时满足求解器收敛声明、六项末步初残差 ≤ 1e-4、末步局部误差及相对通量差 ≤ 1e-5。原始值见逐步表。",
    )
    return s


def legend(s, edges, palette, caption):
    x = 1035
    width = 625 / len(palette)
    for i, color in enumerate(palette):
        s.rect(x + width * i, 127, width, 15, color)
        if i:
            s.text(x + width * i, 167, f"{edges[i - 1]:.3g}", 14, MUTED, False, "middle")
    s.text(1660, 114, caption, 15, MUTED, True, "end")


def arrow(s, x, y, dx, dy, length, ink, width=1.15):
    v = math.hypot(dx, dy)
    if v < 1e-10:
        return
    a, b = length * dx / v, -length * dy / v
    x0, y0 = x - 0.5 * a, y - 0.5 * b
    x1, y1 = x + 0.5 * a, y + 0.5 * b
    s.line([(x0, y0), (x1, y1)], ink, width)
    s.line(
        [
            (x1 - 0.34 * a + 0.22 * b, y1 - 0.34 * b - 0.22 * a),
            (x1, y1),
            (x1 - 0.34 * a - 0.22 * b, y1 - 0.34 * b + 0.22 * a),
        ],
        ink,
        width,
    )


def surface(s, plane, x, y, width, limits, colors, *, section=False, delta=None, vectors=True):
    a, b = plane["ae"], plane["be"]
    f = width / (a[-1] - a[0])
    height = (b[-1] - b[0]) * f

    def project(u, v):
        return x + f * (u - a[0]), y + f * (b[-1] - v)

    pixels = np.linalg.norm(plane["U"], axis=-1)
    mask = plane["cell"] < 0
    if delta is not None:
        pixels -= np.linalg.norm(delta["U"], axis=-1)
        mask = mask | (delta["cell"] < 0)
    choice = np.searchsorted(limits, pixels, side="right")
    choice[mask] = -1
    # Adjacent cells in a single display class share one rectangle. Never smooth the values.
    for j, row in enumerate(choice):
        seams = np.r_[0, np.flatnonzero(row[1:] != row[:-1]) + 1, len(row)]
        for start, end in zip(seams[:-1], seams[1:]):
            k = row[start]
            left, top = project(a[start], b[j + 1])
            s.rect(left, top, (a[end] - a[start]) * f, (b[j + 1] - b[j]) * f, colors[k] if k >= 0 else WALL)
    if vectors:
        step = 24 if not section else 27
        for Y in np.arange(y + step * 0.65, y + height - 8, step):
            j = int(np.searchsorted(b, b[-1] - (Y - y) / f)) - 1
            for X in np.arange(x + step * 0.65, x + width - 8, step):
                i = int(np.searchsorted(a, a[0] + (X - x) / f)) - 1
                if mask[j, i]:
                    continue
                u, v, w = plane["U"][j, i]
                v = w if section else v
                if math.hypot(u, v) < 0.04:
                    continue
                ink = WHITE if choice[j, i] in (0, 1, 2, 3, 10) else INK
                arrow(s, X, Y, u, v, 10, ink)
    for ax, ay, bx, by in plane["walls"]:
        line = [project(ax, ay), project(bx, by)]
        s.line(line, WHITE, 3.7)
        s.line(line, WALL, 1.8)
    return project


def plan_tick(s, project):
    for p in (-60, -30, 0, 30, 60):
        x, y = project(p, -62.4)
        s.text(x, y + 21, str(p), 14, MUTED, False, "middle")
        x, y = project(-62.4, p)
        s.text(x - 9, y + 5, str(p), 14, MUTED, False, "end")


def metric_case(main, i):
    c = main["cases"][i]
    d = main["data"][i]
    p = main["info"]["parameters"]
    cut = d["section"]["fixed"]
    s = heading(
        main,
        tag(i) + "    " + c["variant"] + "   /   行人高度风速",
        f"03.{i + 1}   /   空间分布",
        f"平面取绝对标高 Z = {d['plan']['fixed']:.2f} m。剖面请求 Y = {p['section_y_m']:.2f} m，实际取格心 Y = {cut:.2f} m。箭头只表示面内风向。",
    )
    t = s.text
    bounds = np.asarray([0.05, 0.10, 0.2, 0.3, 0.4, 0.55, 0.70, 0.85, 1.0, 1.2]) * p["speed_m_s"]
    legend(s, bounds, GRAD, "风速   m/s     ·     首尾颜色包含超出刻度的值")
    trans = surface(s, d["plan"], 97, 234, 587, bounds, GRAD)
    plan_tick(s, trans)
    for j in range(33):
        xx = -62.4 + 124.8 * j / 33
        s.line([trans(xx, cut), trans(xx + 2.1, cut)], WHITE, 1.8)
    t(715, trans(0, cut)[1] + 6, "剖", 15, MUTED, True)
    t(715, 263, "北", 16, INK, True)
    arrow(s, 723, 295, 0, 1, 30, INK, 1.7)
    for j, z in enumerate(d["probes"]):
        # Numbered centroid markers only. The actual list, indices and snapped positions are in the CSV.
        a, b = np.mean(z["points"], axis=0)[:2]
        x, y = trans(a, b)
        s.rect(x - 9, y - 10, 18, 20, BG)
        t(x, y + 5, str(j + 1), 14, INK, True, "middle")
    t(775, 258, "分区实取值", 24, INK, True)
    t(1675, 258, "测点等权    /    单位 m/s", 17, MUTED, False, "end")
    for x, name in [
        (779, "区域"),
        (1122, "点 / 格"),
        (1240, "均速"),
        (1350, "峰值"),
        (1490, "均速比"),
        (1663, "均速较 A"),
    ]:
        t(x, 310, name, 17, MUTED, True, "start" if x == 779 else "end")
    s.line([(775, 326), (1675, 326)])
    for j, zone in enumerate(c["zones"]):
        y = 362 + 47 * j
        if j % 2:
            s.rect(775, y - 32, 900, 45, PAPER)
        t(779, y, f"{j + 1}    " + zone["name"], 17, INK, True)
        ref = main["cases"][0]["zones"][j]["mean_m_s"]
        values = [
            f"{zone['n']} / {zone['distinct_cells']}",
            f"{zone['mean_m_s']:.3f}",
            f"{zone['peak_m_s']:.3f}",
            f"{zone['mean_ratio']:.3f}",
            f"{zone['mean_m_s'] - ref:+.3f}" if i else "基准",
        ]
        for x, v in zip([1122, 1240, 1350, 1490, 1663], values):
            t(x, y, v, 18, INK if x != 1663 else TEAL, x == 1240, "end")
    s.line([(775, 728), (1675, 728)])
    meta = c["mesh"]
    t(
        779,
        760,
        f"近区标称 {meta['pitch_m']:.3g} m    /    空气格 {meta['cells']:,}    /    挡片离散面积 {meta['screen_interface_area_m2']:.2f} m²",
        17,
        MUTED,
    )
    t(779, 795, "序号为分区点集的平面重心。独立格数与测点高度见逐点表。", 17, MUTED)
    t(779, 830, "黑色为非流体格，白边黑线为墙片或薄檐。平面坐标单位为米。", 17, MUTED)
    project = surface(s, d["section"], 97, 866, 1565, bounds, GRAD, section=True)
    for z in [0, 5, 10, 15]:
        t(83, project(0, z)[1] + 5, str(z), 14, MUTED, False, "end")
    for x in range(-60, 61, 20):
        t(project(x, 0)[0], 1107, str(x), 14, MUTED, False, "middle")
    foot(
        s,
        main,
        "下图为从西向东的 X–Z 剖面，纵横同尺度。色带为三维速度大小。分区统计按各自测点高度取样，局部地坪与绝对标高须分开。",
    )
    return s


def comparison(main):
    cases = main["cases"]
    s = heading(
        main,
        "分区风速与方案差值",
        "02   /   定点比较",
        "条带长度表示各分区测点的平均风速，圆点为该区测点峰值。各方案使用相同位置和同一比例尺。",
    )
    t = s.text
    peak = max(0.01, max(z["peak_m_s"] for case in cases for z in case["zones"]))
    for i, case in enumerate(cases):
        x = 58 + i % 2 * 830
        y = 236 + i // 2 * 439
        t(x, y + 27, f"{tag(i)}   {case['variant']}", 25, INK, True)
        t(
            x + 770,
            y + 27,
            f"挡片 {case['mesh']['screen_interface_area_m2']:.2f} m²",
            17,
            MUTED,
            False,
            "end",
        )
        s.line([(x, y + 47), (x + 780, y + 47)])
        for u, name in [(0, "区域"), (525, "均速"), (637, "峰值"), (770, "均速较 A")]:
            t(x + u, y + 76, name, 16, MUTED, False, "end" if u else "start")
        t(x + 290, y + 76, f"0  —  {peak:.3f} m/s", 15, MUTED, False, "middle")
        for j, z in enumerate(case["zones"]):
            yy = y + 115 + j * 39
            name = z["name"]
            t(x, yy, name, 15 if len(name) > 10 else 17, INK, True)
            left = x + 195
            s.rect(left, yy - 12, 217, 9, PAPER)
            s.rect(left, yy - 12, 217 * z["mean_m_s"] / peak, 9, TEAL)
            s.dot(left + 217 * z["peak_m_s"] / peak, yy - 7.5, WARM)
            t(x + 525, yy, f"{z['mean_m_s']:.3f}", 18, INK, True, "end")
            t(x + 637, yy, f"{z['peak_m_s']:.3f}", 18, INK, False, "end")
            base = cases[0]["zones"][j]["mean_m_s"]
            t(x + 770, yy, f"{z['mean_m_s'] - base:+.3f}" if i else "基准", 18, MUTED, False, "end")
    foot(
        s,
        main,
        "单位 m/s。测点等权，多个点可对应同一空气格。数值为定常格心速度，峰值不代表阵风。正负号只表示相对 A 的增减。",
    )
    return s


def difference(main):
    cases = main["cases"]
    first = main["data"][0]["plan"]
    s = heading(
        main,
        "挡片调整后，风速在哪里变化",
        "04   /   水平差值",
        "取绝对标高 Z = 1.50 m 的同位置速度大小，逐格减去首案。蓝色表示减速，橙色表示增速。",
    )
    t = s.text
    edges = [-0.5, -0.25, -0.1, -0.025, 0.025, 0.1, 0.25, 0.5]
    legend(s, edges, SHIFT, "相对方案 A 的风速差    m/s")
    mult = len(cases) - 1
    w = 495 if mult == 3 else 610
    gap = 55
    for j, c in enumerate(cases[1:]):
        d = main["data"][j + 1]["plan"]
        left = (1740 - (mult * w + (mult - 1) * gap)) * 0.5 + j * (w + gap)
        t(left, 279, f"{tag(j + 1)} − A    {c['variant']}", 24, INK, True)
        t(left, 316, f"对照 {cases[0]['variant']}   /   北向上", 16, MUTED)
        surface(s, d, left, 341, w, edges, SHIFT, delta=first, vectors=False)
        valid = (first["cell"] >= 0) & (d["cell"] >= 0)
        dv = np.linalg.norm(d["U"], axis=-1) - np.linalg.norm(first["U"], axis=-1)
        t(
            left,
            389 + w,
            f"格心差值范围    {dv[valid].min():+.3f}  至  {dv[valid].max():+.3f}  m/s",
            19,
            INK,
            True,
        )
        t(left, 426 + w, f"同为空气的格数    {int(valid.sum()):,}", 17, MUTED)
        t(left, 463 + w, "平面边长 124.8 m    /    仅比较共同空气区域", 16, MUTED)
    foot(
        s,
        main,
        "黑色为非共同空气格，细线为墙片。中间色带表示 −0.025 至 +0.025 m/s 附近的变化，只用于绘图分级。",
    )
    return s


def grids(main, other, delta):
    a = main["info"]["parameters"]["preset"]
    b = other["info"]["parameters"]["preset"]
    s = heading(
        main,
        "换一档网格，判断是否改变",
        "05   /   同点复核",
        f"主网格 {a}，对照网格 {b}。格内数字为主网格减去对照网格的区域均速差，单位 m/s。",
    )
    t = s.text
    cases = main["cases"]
    zones = cases[0]["zones"]
    n = len(zones)
    w = min(336, 1288 / len(cases))
    h = min(115, 652 / n)
    t(62, 283, "测点区域", 20, MUTED, True)
    for i, c in enumerate(cases):
        x = 355 + i * w
        t(x, 283, tag(i) + "   " + c["variant"], 20, INK, True)
    for j, z in enumerate(zones):
        y = 316 + j * h
        t(62, y + h * 0.43, z["name"], 20, INK, True)
        t(62, y + h * 0.43 + 27, f"{z['n']} 个测点", 16, MUTED)
        for i, c in enumerate(cases):
            x = 345 + i * w
            row = delta[i * n + j]
            s.rect(x, y, w - 10, h - 7, "#f8e4d1" if row["effect_reversed"] else PAPER)
            t(x + 15, y + h * 0.43, f"{row['mean_delta_m_s']:+.4f}", 24, INK, True)
            t(x + 15, y + h * 0.43 + 26, "逐点平均绝对差  " + f"{row['point_mae_m_s']:.4f}", 15, MUTED)
            if row["effect_reversed"]:
                t(x + w - 28, y + h * 0.43, "反向", 16, WARM, True, "end")
    count = sum(row["effect_reversed"] for row in delta)
    t(62, 1026, f"相对首案 A 的均速增减方向有 {count} 处相反", 27, WARM if count else INK, True)
    t(
        62,
        1071,
        "较小差异可能随网格改变。对照表保留峰值差、逐点绝对差，以及两档网格分别相对 A 的变化。",
        19,
        MUTED,
    )
    foot(
        s,
        main,
        "两档网格提供敏感性线索，不能证明网格无关性，也不能消除材料、近地来流或现场数据缺失造成的误差。",
    )
    return s


def render(folder, main, other, delta):
    paths = quality(main).save(folder, "wind_quality")
    if main["result"]["accepted"]:
        paths.extend(comparison(main).save(folder, "wind_comparison"))
        for i in range(len(main["cases"])):
            paths.extend(metric_case(main, i).save(folder, "flow_" + tag(i)))
        if len(main["cases"]) > 1:
            paths.extend(difference(main).save(folder, "wind_difference"))
        if other:
            paths.extend(grids(main, other, delta).save(folder, "wind_grids"))
    return paths
