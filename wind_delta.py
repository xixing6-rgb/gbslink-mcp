"""A matched-cell speed difference for a single VENT input and unchanged mesh."""

from __future__ import annotations

import bisect
import math

import vent_native as vent
from load_board import INK, MUTED, RULE, Sheet
from wind_maps import AMBER, TEAL, draw_cells

THRESHOLDS = [-0.5, -0.2, -0.1, -0.05, -0.02, 0.02, 0.05, 0.1, 0.2, 0.5]
COLORS = [
    "#173f70",
    "#306798",
    "#538bad",
    "#7db5ca",
    "#b1d3dd",
    "#e7e7df",
    "#f4d3ae",
    "#f4ac7a",
    "#e77e43",
    "#c8542d",
    "#953627",
]
BINS = [-math.inf, *THRESHOLDS, math.inf]
HEAD = ["baseline_iteration", "baseline_speed_m_s", "delta_speed_m_s"]
ERROR = "对照缺少同网格的原始场，不能计算逐单元风速差"


def original_velocity(run, info):
    from wind_sections import load

    folder = vent.recovery_path(run, info["case"])
    base = vent.recover(run, info["case"])
    if base["state"] != "fields_read" or base["iteration"] != info["baseline_iteration"]:
        raise ValueError(ERROR)
    files = vent.evidence_hashes(folder, base)
    rel = f"{base['iteration']}/U"
    if files[rel] != info["baseline_u_sha256"] or any(
        files[k] != v for k, v in info["solver_files"].items() if k.startswith("constant/polyMesh/")
    ):
        raise ValueError(ERROR)
    field = load(folder / rel, files[rel])
    if len(field) != info["cells"]:
        raise ValueError(ERROR)
    return field


def summarise(data):
    # Inputs are (cut area, baseline magnitude, comparison magnitude), aligned by cell id.
    total = math.fsum(a for a, _, _ in data)
    if not data or not 0 < total < math.inf:
        raise ValueError(ERROR)
    areas = [0.0] * len(COLORS)
    for weight, before, after in data:
        if not (0 < weight < math.inf and 0 <= before < math.inf and 0 <= after < math.inf):
            raise ValueError(ERROR)
        areas[bisect.bisect_right(THRESHOLDS, after - before)] += weight
    return {
        "baseline_mean_m_s": math.fsum(a * u for a, u, _ in data) / total,
        "current_mean_m_s": math.fsum(a * u for a, _, u in data) / total,
        "signed_mean_m_s": math.fsum(a * (b - u) for a, u, b in data) / total,
        "mean_absolute_m_s": math.fsum(a * abs(b - u) for a, u, b in data) / total,
        "max_absolute_m_s": max(abs(b - u) for a, u, b in data),
        "bins_m_s": THRESHOLDS,
        "area_share_percent": [v * 100 / total for v in areas],
    }


def compare(info, items, field):
    data = []
    values = {}
    diff = []
    for cell, poly, area, _, _, _, speed, _ in items:
        if not 0 <= cell < len(field) or cell in values:
            raise ValueError(ERROR)
        before = math.hypot(*field[cell])
        change = speed - before
        data.append((area, before, speed))
        values[cell] = [info["baseline_iteration"], before, change]
        diff.append((cell, poly, area, 0, 0, 0, 0, change))
    info["section"]["speed_change"] = summarise(data)
    return values, diff


def render(folder, maps):
    sheet = Sheet("VENT · 同网格风速变化")
    t = sheet.text
    cap = maps[0][0]["iteration_cap"]
    height = maps[0][0]["section"]["z_m"]
    n = len(maps)
    t(58, 50, f"VENT     /     室外风场     ·     迭代上限对照    /    {cap} 步", 19, TEAL, True)
    t(1680, 50, "GBSLink     /     同一工况逐单元比较", 17, MUTED, False, "end")
    sheet.line([(58, 70), (1680, 70)], INK, 1.5)
    t(58, 137, "提高迭代上限后的风速变化", 44, INK, True)
    t(1680, 136, f"Z = {height:g} m", 35, TEAL, True, "end")
    t(
        58,
        181,
        "每个单元取对照末步的三维风速减去原末步风速。蓝色表示减速，橙色表示增速，空白处无截交流体单元。",
        19,
        MUTED,
    )
    t(58, 242, "风速差   /   m/s", 20, INK, True)
    t(58, 272, "两端色阶向外延伸", 16, MUTED)
    left = 336
    step = (1658 - left) / len(COLORS)
    for i, c in enumerate(COLORS):
        sheet.rect(left + i * step, 217, step + 0.15, 24, c)
    for i, v in enumerate(THRESHOLDS, 1):
        t(left + i * step, 268, f"{v:+g}", 16, MUTED, False, "middle")
    width = (1622 - 34 * (n - 1)) / n
    bnds = [item["section"]["xy_bounds_m"] for item, _ in maps]
    scale = min(min((width - 6) / (x1 - x0), 457 / (y1 - y0)) for x0, y0, x1, y1 in bnds)
    for i, (info, items) in enumerate(maps):
        x = 58 + i * (width + 34)
        end = x + width
        section = info["section"]
        data = section["speed_change"]
        sheet.line([(x, 305), (end, 305)], RULE)
        t(x, 345, info["season"], 28, INK, True)
        t(
            end,
            343,
            f"第 {info['baseline_iteration']} 步   →   第 {info['iteration']} 步",
            20,
            INK,
            True,
            "end",
        )
        t(x, 377, f"{section['section_cells']:,} 个同网格单元", 16, MUTED)
        t(
            end,
            377,
            "对照已声明收敛" if info["solver_reported_convergence"] else "对照未声明收敛",
            16,
            TEAL if info["solver_reported_convergence"] else AMBER,
            True,
            "end",
        )
        plot = (x, 398, width * 0.58 if n == 1 else width, 457, bnds[i])
        draw_cells(sheet, plot, items, scale, BINS, COLORS, True)
        if n == 1:
            from wind_maps import distribution

            distribution(
                sheet, x + width * 0.57, 405, width * 0.43, data["area_share_percent"], BINS, COLORS, "m/s"
            )
        distance = 10 ** math.floor(math.log10(110 / scale))
        distance *= max(v for v in (1, 2, 5, 10) if v * distance * scale <= 110)
        xx = x + distance * scale
        sheet.line([(x, 879), (x, 885), (xx, 885), (xx, 879)], INK, 1.6)
        t(xx + 10, 889, f"{distance:g} m", 15, MUTED)
        t(
            end,
            889,
            f"均速    {data['baseline_mean_m_s']:.3f}   →   {data['current_mean_m_s']:.3f} m/s",
            16,
            MUTED,
            False,
            "end",
        )
        sheet.line([(x, 916), (end, 916)], RULE)
        for k, (label, field) in enumerate(
            (
                ("平均差", "signed_mean_m_s"),
                ("平均绝对差", "mean_absolute_m_s"),
                ("最大绝对差", "max_absolute_m_s"),
            )
        ):
            anchor = ("start", "middle", "end")[k]
            xx = x + width * k / 2
            t(xx, 948, label, 16, MUTED, False, anchor)
            value = data[field]
            t(
                xx,
                988,
                f"{value:+.4f}" if k == 0 else f"{value:.4f}",
                26,
                TEAL if k == 1 else INK,
                True,
                anchor,
            )
        xx = x
        for pct, color in zip(data["area_share_percent"], COLORS, strict=True):
            sheet.rect(xx, 1014, width * pct / 100, 18, color, f"面积占比 {pct:.2f}%")
            xx += width * pct / 100
    t(
        58,
        1072,
        "均值按完整截面面积加权。横条表示各色阶的面积占比。平均差会抵消局部增减，平均绝对差保留变化幅度。",
        18,
        MUTED,
    )
    same = all(i["baseline_residuals_match"] for i, _ in maps)
    matches = [i.get("checkpoint", {}).get("match") for i, _ in maps]
    if not same:
        note = "原步数内的残差记录已有差异。请先核对求解器和输入，暂不据此判断。"
    elif False in matches:
        note = "原步数内残差记录相同，原末步的速度场或压力场文件存在差异。请先核对原文件。"
    elif None in matches:
        note = "原步数内残差记录相同，缺少完整的同一步场文件。差值不代表设计优劣或网格无关性。"
    else:
        note = "原步数内残差相同，原末步的速度场和压力场文件逐字节一致。差值不代表设计优劣或网格无关性。"
    t(
        58,
        1114,
        note,
        20,
        TEAL if same and all(matches) else AMBER,
        True,
    )
    sheet.line([(58, 1151), (1680, 1151)], INK)
    t(
        58,
        1183,
        "同一工况的两次隔离复跑共用网格，单元编号一一对应。每次从零开始求解，仅调整迭代上限。",
        16,
        MUTED,
    )
    t(58, 1212, "色阶左闭右开，分档用于比较变化幅度。统计包括来流区和远场，未作达标判定。", 15, MUTED)
    t(1680, 1199, "MCP    /    迭代对照图", 17, MUTED, True, "end")
    return sheet.save(folder, f"wind_delta_limit_{cap}")
