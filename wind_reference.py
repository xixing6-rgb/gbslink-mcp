"""Read the VENT SIMPLE settings and show the last 50 first-solve initial residuals.

Reference lines do not implement SIMPLE's stopping rule. Only a matching solver
message can set solver_reported_convergence. Never evaluate dictionary code.
"""

from __future__ import annotations

import csv
import hashlib
import io
import math
import re
from statistics import median

from load_board import INK, MUTED, RULE, Sheet
from wind_audit import AMBER, TEAL

FIELDS = ("Ux", "Uy", "Uz", "p", "k", "omega", "epsilon")
GROUP = '"(k|epsilon|omega)"'
REFERENCE = {"Ux": "U", "Uy": "U", "Uz": "U", "p": "p", "k": GROUP, "omega": GROUP, "epsilon": GROUP}
SIMPLE = re.compile(r"\bSIMPLE\s*\{[^{}]*?\bresidualControl\s*\{([^{}]*)\}[^{}]*\}")
ENTRY = re.compile(
    r'([A-Za-z_][A-Za-z_0-9]*|"\(k\|epsilon\|omega\)")\s+([+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)\s*;'
)
WINDOW = 50
COLORS = ("#b7dcd3", "#48948a", "#f4c978", "#d2733e", "#953e29")


def references(raw, variables):
    if not 1 <= len(raw) <= 2 * 1024**2:
        return None
    text = re.sub(r"//[^\r\n]*|/\*.*?\*/", " ", raw.decode("ascii", "replace"), flags=re.S)
    if any(t in text for t in ("#", "$", "/*", "*/")) or len(re.findall(r"\bresidualControl\b", text)) != 1:
        return None
    if len(re.findall(r"\bSIMPLE\b", text)) != 1:
        return None
    hit = SIMPLE.search(text)
    if not hit or not variables or not set(variables) <= set(FIELDS):
        return None
    body = hit[1].strip()
    limits = {}
    while body:
        match = ENTRY.match(body)
        if (
            not match
            or match[1] in limits
            or match[1] not in {"p", "U", GROUP, "p_rgh", "h", "T", "G", "maa"}
        ):
            return None
        value = float(match[2])
        if not 0 < value < math.inf:
            return None
        limits[match[1]] = value
        body = body[match.end() :].strip()
    if not all(REFERENCE[v] in limits for v in variables):
        return None
    return {v: limits[REFERENCE[v]] for v in FIELDS if v in variables}


def compare(work, proofs, series):
    key = "system/fvSolution"
    file = work / key
    if file.resolve() != file or file.stat().st_size > 2 * 1024**2:
        return None
    data = file.read_bytes()
    if hashlib.sha256(data).hexdigest() != proofs[key]:
        raise ValueError("出图期间复跑证据发生变化")
    refs = references(data, series)
    if not refs:
        return None
    steps = len(series["Ux"])
    summary = {"start": max(1, steps - WINDOW + 1), "end": steps, "fields": {}}
    for var, reference in refs.items():
        values = series[var][-WINDOW:]
        if len(values) != min(steps, WINDOW) or not all(math.isfinite(v / reference) for v in values):
            return None
        summary["fields"][var] = {
            "reference": reference,
            "first_initial": values,
            "minimum": min(values),
            "median": median(values),
            "maximum": max(values),
            "last": values[-1],
            "at_or_above": sum(1 for v in values if v >= reference),
        }
    return summary


def csv_bytes(summaries):
    text = io.StringIO(newline="")
    writer = csv.writer(text)
    writer.writerow(
        [
            "case",
            "season",
            "iteration",
            "variable",
            "reference",
            "first_initial",
            "ratio",
            "at_or_above",
            "solver_reported_convergence",
            "fvSolution_sha256",
        ]
    )
    for info in summaries:
        tail = info["residual_reference"]
        for name, data in tail["fields"].items():
            ref = data["reference"]
            for step, value in enumerate(data["first_initial"], tail["start"]):
                writer.writerow(
                    [
                        info["case"],
                        info["season"],
                        step,
                        name,
                        ref,
                        value,
                        value / ref,
                        value >= ref,
                        info["solver_reported_convergence"],
                        info["solver_files"]["system/fvSolution"],
                    ]
                )
    return text.getvalue().encode("utf-8-sig")


def shade(ratio):
    return COLORS[sum(ratio >= cut for cut in (0.5, 1, 1.25, 1.5))]


def render(folder, summaries, stem):
    sheet = Sheet("VENT · 末段初始残差与原设参考值")
    t = sheet.text
    n = len(summaries)
    groups = [item["residual_reference"] for item in summaries]
    t(58, 53, "VENT    /    室外风场    ·    末段复核", 19, TEAL, True)
    t(1680, 53, "GBSLink    /    原始控制文件与求解日志", 17, MUTED, False, "end")
    sheet.line([(58, 75), (1680, 75)], INK, 1.5)
    t(58, 147, "哪些残差仍高于原设参考值", 46, INK, True)
    t(
        58,
        194,
        "每格代表一步，按初始残差与参考值之比着色。各季按自己的末步对齐，最多显示最后 50 步。",
        20,
        MUTED,
    )
    t(58, 251, "残差 / 参考值", 18, INK, True)
    for j, label in enumerate(("小于 0.5", "0.5 至 1", "1 至 1.25", "1.25 至 1.5", "1.5 及以上")):
        x = 325 + j * 248
        sheet.rect(x, 231, 45, 22, COLORS[j])
        t(x + 58, 250, label, 18, INK)
    for i, (item, group) in enumerate(zip(summaries, groups, strict=True)):
        y = 284 + i * 738 / n
        gap = (738 / n - 67) / len(group["fields"])
        size = min(24, max(16, int(gap * 0.66)))
        sheet.line([(58, y), (1680, y)], RULE)
        t(58, y + 37, item["season"], 23, INK, True)
        t(210, y + 36, "参考值", 17, MUTED, True, "end")
        t(270, y + 36, f"第 {group['start']} 步", 17, MUTED)
        ok = item["solver_reported_convergence"]
        t(
            683,
            y + 36,
            "求解器已声明收敛" if ok else "求解器未声明收敛",
            18,
            TEAL if ok else AMBER,
            True,
            "middle",
        )
        t(1096, y + 36, f"第 {group['end']} 步", 17, MUTED, False, "end")
        for x, label in ((1270, "中位数"), (1450, "末步初始值"), (1680, "达到或超过参考值")):
            t(x, y + 36, label, 17, MUTED, True, "end")
        for k, (var, d) in enumerate(group["fields"].items()):
            line = y + 53 + gap * k
            center = line + gap * 0.5
            text_y = center + size * 0.34
            t(58, text_y, var, size, INK, True)
            t(210, text_y, f"{d['reference']:.4g}", size, INK, False, "end")
            values = d["first_initial"]
            count = len(values)
            dx = 826 / count
            for j, value in enumerate(values):
                ratio = value / d["reference"]
                sheet.rect(
                    270 + dx * j,
                    line + 1,
                    dx - 1,
                    gap - 3,
                    shade(ratio),
                    f"第 {group['start'] + j} 步，{var} 初始残差 {value:g}，参考值 {d['reference']:g}",
                )
            t(1270, text_y, f"{d['median']:.5g}", size, INK, False, "end")
            t(1450, text_y, f"{d['last']:.5g}", size, INK, False, "end")
            total = d["at_or_above"]
            t(1680, text_y, f"{total} / {count} 步", size, AMBER if total else TEAL, True, "end")
    t(
        58,
        1065,
        "取每步首次线性求解的初始残差。速度三分量共用 U 参考值，湍流变量采用控制文件中对应的分组参考值。",
        18,
        MUTED,
    )
    t(58, 1110, "分量逐项对照仅用于排查。是否声明收敛以 SIMPLE 日志为准，最终工况仍需复核。", 20, AMBER, True)
    sheet.line([(58, 1151), (1680, 1151)], INK)
    t(
        58,
        1197,
        "参考值取自同一副本的 fvSolution 中 residualControl 设置。分档含下限，未改动停止条件。",
        16,
        MUTED,
    )
    t(1680, 1197, "MCP    /    迭代末段", 17, MUTED, True, "end")
    return sheet.save(folder, stem)


def export(folder, summaries, cap, write_csv, write_board):
    if not summaries or not all(item.get("residual_reference") for item in summaries):
        return []
    stem = "wind_reference" + (f"_limit_{cap}" if cap else "")
    files = []
    if write_csv:
        f = folder / (stem + ".csv")
        with f.open("xb") as out:
            out.write(csv_bytes(summaries))
        files.append(f)
    if write_board:
        files.extend(render(folder, summaries, stem))
    return files
