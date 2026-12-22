"""Residual histories from one to three VENT local recovery logs. No interpolation of missing iterations."""

from __future__ import annotations

import math

from load_board import INK, MUTED, RULE, Sheet

CURVES = {"Ux": "#275e9a", "Uy": "#b85724", "Uz": "#167674", "p": "#865594"}
TEAL = "#0e766f"
AMBER = "#a6481b"


def format_value(value):
    if value == 0:
        return "0"
    if value >= 0.001 and value < 1000:
        return f"{value:.5f}".rstrip("0").rstrip(".")
    return f"{value:.3e}"


def render(folder, charts):
    if not 1 <= len(charts) <= 3:
        raise ValueError("仅支持一至三个季节的复跑诊断")
    total = len(charts)
    caps = {info.get("iteration_cap", 0) for info, _ in charts}
    if len(caps) != 1:
        raise ValueError("请将原始复跑与迭代对照分别导出")
    cap = caps.pop()
    reported = sum(1 for info, _ in charts if info["solver_reported_convergence"])
    sheet = Sheet("室外风场复跑诊断 · 初始残差与场文件核对")
    t = sheet.text
    t(58, 53, "VENT     /     室外风场     ·     " + ("迭代上限对照" if cap else "复跑诊断"), 19, TEAL, True)
    t(1680, 53, "GBSLink     /     本地算例     ·     求解日志", 17, MUTED, False, "end")
    sheet.line([(58, 75), (1680, 75)], INK, 1.5)
    title = "室外风场的迭代残差"
    if cap:
        title += f"   /   对照上限 {cap} 步"
    t(58, 146, title, 47, INK, True)
    t(
        58,
        190,
        ("复用对应网格，仅改迭代上限，从第 1 步重算。" if cap else "采用同一次提交的原始输入。")
        + ("各图共用步数轴和对数刻度，" if total > 1 else "仅显示一个工况，纵轴为对数刻度，")
        + "彩线为每步首次线性求解的初始残差。",
        20,
        MUTED,
    )
    t(1680, 145, f"{reported}  /  {total}", 47, TEAL if reported == total else AMBER, True, "end")
    t(1680, 190, "有明确收敛声明的工况", 19, MUTED, False, "end")
    t(58, 250, "01    各工况的残差变化", 24, INK, True)
    for k, (name, color) in enumerate(CURVES.items()):
        x = 1074 + k * 159
        sheet.line([(x, 242), (x + 33, 242)], color, 3)
        sheet.dot(x + 16, 242, color)
        t(x + 47, 249, name if name != "p" else "p   压力", 19, INK, True)
    vals = [v for _, series in charts for name in CURVES for v in series[name]]
    logs = [math.log10(v) for v in vals if v > 0]
    low = math.floor(min(logs)) if logs else -1
    high = max(0, math.ceil(max(logs))) if logs else 0
    low = min(low, high - 2)
    stride = max(1, math.ceil((high - low) / 5))
    low = high - stride * math.ceil((high - low) / stride)
    includes_zero = 0 in vals
    limit = max(max(info["iteration"] for info, _ in charts), 2)
    width = (1622 - 44 * (total - 1)) / total
    for idx, (info, series) in enumerate(charts):
        origin = 58 + (width + 44) * idx
        edge = origin + width
        sheet.line([(origin, 276), (edge, 276)], RULE)
        t(origin, 321, info["season"], 29, INK, True)
        t(
            edge,
            319,
            f"{info['wind_speed_m_s']:g} m/s   ·   {info['direction_deg']:g}°",
            22,
            TEAL,
            True,
            "end",
        )
        t(origin, 354, f"工况   {info['case']}", 17, MUTED)
        converged = info["solver_reported_convergence"]
        t(
            edge,
            354,
            "日志声明收敛" if converged else "日志未声明收敛",
            17,
            TEAL if converged else AMBER,
            True,
            "end",
        )
        left = origin + 64
        right = edge - 16
        top, bottom = 397, 661

        def pos(i):
            return left + (right - left) * (i - 1) / (limit - 1)

        def level(e):
            return top + (bottom - top) * (high - e) / (high - low)

        for expo in range(high, low - 1, -stride):
            y = level(expo)
            sheet.line([(left, y), (right, y)], RULE)
            t(left - 12, y + 5, f"1e{expo}" if expo else "1", 15, MUTED, False, "end")
        if cap and info["baseline_iteration"] < limit:
            x = pos(info["baseline_iteration"])
            for y in range(top, bottom, 10):
                sheet.line([(x, y), (x, y + 4)], MUTED)
            t(
                min(right - 54, max(left + 54, x)),
                top - 12,
                f"原上限  {info['baseline_iteration']}",
                14,
                MUTED,
                False,
                "middle",
            )
        for n in sorted({1, limit, *(round(limit * i / 4) for i in range(1, 4))} - {0}):
            x = pos(n)
            sheet.line([(x, bottom), (x, bottom + 6)], MUTED)
            t(x, bottom + 29, n, 16, MUTED, False, "middle")
        for name, color in CURVES.items():
            points = []
            for i, v in enumerate(series[name], 1):
                x = pos(i)
                if v > 0:
                    points.append((x, level(math.log10(v))))
                else:
                    if len(points) > 1:
                        sheet.line(points, color, 2.3)
                    elif points:
                        sheet.dot(*points[0], color)
                    points = []
                    sheet.rect(x - 2, bottom + 5, 4, 4, color)
            if len(points) > 1:
                sheet.line(points, color, 2.3)
            if points:
                sheet.dot(*points[-1], color)
        t((left + right) / 2, 723, "迭代步", 16, MUTED, False, "middle")
    sheet.line([(58, 757), (1680, 757)], INK, 1.5)
    t(58, 803, "02    场文件与末步初始残差", 24, INK, True)
    t(1680, 802, "记录数取等长的速度场 U 与压力场 p", 17, MUTED, False, "end")
    header = [
        (58, "工况"),
        (326, "记录数"),
        (474, "末步"),
        (688, "Ux"),
        (900, "Uy"),
        (1112, "Uz"),
        (1324, "p"),
        (1680, "日志摘要  /  SHA-256"),
    ]
    for k, (x, label) in enumerate(header):
        t(x, 853, label, 17, CURVES.get(label, MUTED), True, "start" if not k else "end")
    for idx, (info, _) in enumerate(charts):
        y = 903 + idx * 55
        sheet.line([(58, y - 34), (1680, y - 34)], RULE)
        values = [info["season"], f"{info['cells']:,}", str(info["iteration"])]
        values.extend(format_value(info["final_step_initial_residuals"][key]) for key in CURVES)
        values.append(info["solver_files"]["solver.log"][:16])
        for k, ((x, _), label) in enumerate(zip(header, values)):
            t(x, y, label, 19 if k < 7 else 17, INK if k < 7 else MUTED, k == 0, "start" if k == 0 else "end")
    sheet.line([(58, 1040), (1680, 1040)], RULE)
    if reported < total:
        msg = "有工况缺少求解器的收敛声明。应先核对迭代上限、网格与边界条件，暂不用于风环境达标判断。"
    else:
        msg = "各工况日志均有收敛声明。仍需核对计算域、网格敏感性、边界条件及项目工况。"
    t(58, 1080, msg, 19, AMBER if reported < total else TEAL, True)
    extra = "   零值以底线下方短标记表示。" if includes_zero else ""
    t(58, 1117, "Ux、Uy、Uz 为三个速度分量的方程标识。曲线纵轴为残差，横轴为求解迭代步。" + extra, 17, MUTED)
    sheet.line([(58, 1151), (1680, 1151)], INK)
    t(58, 1185, "数据来自斯维尔 VENT 原生输入和随附求解器的隔离复跑。原队列结果保持原状。", 17, MUTED)
    note = (
        "历史工况日志在本次复核时记录摘要，详见摘要文件。"
        if any(not x["solver_files_bound_at_run"] for x, _ in charts)
        else "各工况日志、控制文件、网格与场文件均按复跑摘要核对。"
    )
    if cap:
        note = (
            "同网格复核通过，原始步数范围内逐步残差与线性迭代次数一致。"
            if all(i["baseline_residuals_match"] for i, _ in charts)
            else "原上限内的残差或迭代次数有差异，请查阅逐步记录。"
        )
    t(58, 1212, note, 15, MUTED)
    t(1680, 1198, "MCP   /   诊断图", 17, MUTED, True, "end")
    return sheet.save(folder, "wind_residuals" + (f"_limit_{cap}" if cap else ""))
