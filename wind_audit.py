"""Checks for VENT's cartesianMesh + improveMeshQuality logs and the corresponding field files."""

from __future__ import annotations

import configparser
import csv
import hashlib
import math
import re

from load_board import INK, MUTED, RULE, Sheet

TEAL = "#0d736f"
AMBER = "#a44920"
BAD = "网格记录不一致，停止导出风场诊断"
GRID = re.compile(r"Mesh Information\s+cells:\s*(\d+)\s+faces:\s*(\d+)\s+points:\s*(\d+)")
FACES = re.compile(r"Iteration \d+\. Number of bad faces is (\d+)")
WARNING = "--> FOAM Warning"
CATEGORIES = ("connectivity", "surface_region", "orientation", "warpage", "tetrahedron", "other")


def group(message):
    if "unconnected regions" in message:
        return "connectivity"
    if "is not valid" in message and "Region" in message:
        return "surface_region"
    if "pointing the wrong way" in message or "inverted surface normals" in message:
        return "orientation"
    if "warpage" in message:
        return "warpage"
    if "part tetrahedra" in message:
        return "tetrahedron"
    return "other"


def header_count(folder, name):
    path = folder / "constant/polyMesh" / name
    if path.resolve() != path or not path.is_file():
        raise ValueError(BAD)
    with path.open("rb") as stream:
        head = stream.read(4096)
    found = re.search(rb"\bFoamFile\s*\{([^{}]*)\}\s*(?://[^\n]*\n\s*)*(\d+)\s*\(", head)
    if not found or not re.search(rb"\bobject\s+" + name.encode() + rb"\s*;", found[1]):
        raise ValueError(BAD)
    return int(found[2])


def inputs(src, sha):
    path = src / "paras.fcmn.ini"
    if path.resolve() != path or not 0 < path.stat().st_size <= 100000:
        raise ValueError(BAD)
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != sha:
        raise ValueError(BAD)
    ini = configparser.ConfigParser(interpolation=None)
    ini.read_string(raw.decode("gb18030"))
    low = ini.getfloat("网格划分", "最小网格尺寸")
    high = ini.getfloat("网格划分", "最大网格尺寸")
    exponent = ini.getfloat("风", "地面粗糙度")
    steps = ini.getint("求解", "迭代次数")
    if not (0 < low <= high < math.inf and 0 <= exponent < math.inf and steps > 0):
        raise ValueError(BAD)
    return {"min_m": low, "max_m": high, "roughness_exponent": exponent, "original_cap": steps}


def inspect(raw, folder, field, src, sha):
    # In a limit comparison the caller supplies the baseline mesh log and the *current*
    # mesh + fields. It separately checks that the mesh hashes agree across both directories.
    parts = raw.replace(b"\r", b"").split(b"\nTime =", 1)
    lines = [line.strip() for line in parts[0].decode("ascii", "replace").splitlines()]
    matches = [line for line in lines if line.startswith("Mesh Information")]
    if not matches:
        return None  # Older field-only records have no mesh diagnostics.
    entry = GRID.fullmatch(matches[0])
    if not entry or len(matches) != 1 or len(parts) != 2:
        raise ValueError(BAD)
    cells, faces, points = (int(x) for x in entry.groups())
    if (
        min(cells, faces, points) < 1
        or field["velocity"]["count"] != cells
        or field["pressure"]["count"] != cells
        or header_count(folder, "owner") != faces
        or header_count(folder, "faces") != faces
        or header_count(folder, "points") != points
    ):
        raise ValueError(BAD)
    at = lines.index(matches[0])
    writes = [n for n, line in enumerate(lines) if n > at and line == "Writing mesh"]
    checks = []
    counts = dict.fromkeys(CATEGORIES, 0)
    for n, line in enumerate(lines):
        if line.startswith(WARNING):
            message = line[len(WARNING) :].strip(" :")
            if not message and n + 3 < len(lines) and lines[n + 1].startswith("From function"):
                message = lines[n + 3]
            counts[group(message)] += 1
        if "Number of bad faces" in line:
            hit = FACES.fullmatch(line)
            if not hit:
                raise ValueError(BAD)
            checks.append((n, int(hit[1])))
    if len(writes) > 1:
        raise ValueError(BAD)
    last_bad = None
    if writes and checks and at < checks[-1][0] < writes[0]:
        last_bad = checks[-1][1]
    return dict(
        **inputs(src, sha),
        cells=cells,
        faces=faces,
        points=points,
        warnings=sum(counts.values()),
        warning_groups=counts,
        bad_face_checks=len(checks),
        last_bad_faces=last_bad,
        mesh_log_sha256=hashlib.sha256(raw).hexdigest(),
    )


def row(info):
    mesh = info["mesh_audit"]
    section = info.get("section", {})
    return dict(
        case=info["case"],
        season=info["season"],
        speed_m_s=info["wind_speed_m_s"],
        direction_deg=info["direction_deg"],
        min_m=mesh["min_m"],
        max_m=mesh["max_m"],
        roughness_exponent=mesh["roughness_exponent"],
        queue_cells=info["queue_cells"],
        cells=mesh["cells"],
        faces=mesh["faces"],
        points=mesh["points"],
        foam_warning_count=mesh["warnings"],
        **{"warning_" + k: mesh["warning_groups"][k] for k in CATEGORIES},
        face_check_count=mesh["bad_face_checks"],
        last_bad_faces=mesh["last_bad_faces"],
        original_cap=mesh["original_cap"],
        requested_cap=info.get("iteration_cap", mesh["original_cap"]),
        iteration=info["iteration"],
        convergence_declared=info["solver_reported_convergence"],
        z_m=section.get("z_m"),
        section_cells=section.get("section_cells"),
        area_m2=section.get("area_m2"),
        mean_speed_m_s=section.get("speed_m_s", {}).get("area_mean"),
        mean_kinematic_pressure_m2_s2=section.get("kinematic_pressure_m2_s2", {}).get("area_mean"),
        ini_sha256=info["ini_sha256"],
        mesh_log_sha256=mesh["mesh_log_sha256"],
        solver_log_sha256=info["solver_files"]["solver.log"],
        u_sha256=info["field_velocity"]["sha256"],
        p_sha256=info["field_pressure"]["sha256"],
    )


def table(summaries):
    rows = [row(i) for i in summaries]
    if any("checkpoint" in item for item in summaries):
        for r, item in zip(rows, summaries, strict=True):
            checkpoint = item["checkpoint"]
            r.update(
                baseline_iteration=checkpoint["step"],
                baseline_residuals_match=item["baseline_residuals_match"],
                baseline_fields_match=checkpoint["match"],
                checkpoint_u_sha256=checkpoint["sha256"].get("U"),
                checkpoint_p_sha256=checkpoint["sha256"].get("p"),
            )
    if any("contour" in i for i in summaries):
        for r, item in zip(rows, summaries, strict=True):
            stats = item.get("contour", {})
            r.update(
                four_cut_faces=stats.get("four_cut_faces", 0),
                multi_part_cells=stats.get("multi_part_cells", 0),
                chord_relative_tolerance=stats.get("chord_relative_tolerance"),
            )
    return rows


def render(folder, rows, stem):
    sheet = Sheet("VENT · 室外风场网格、截面与求解过程核对")
    t = sheet.text
    section = all(r["z_m"] is not None for r in rows)
    t(58, 53, "VENT     /     室外风场     ·     计算复核", 19, TEAL, True)
    t(1680, 53, "GBSLink     /     原生输入     ·     隔离复跑", 17, MUTED, False, "end")
    sheet.line([(58, 75), (1680, 75)], INK, 1.5)
    t(58, 146, "从划分网格到风场截面" if section else "从划分网格到场文件", 46, INK, True)
    t(58, 192, "逐季核对网格日志、点面列表头及速度场和压力场的记录数。原队列与复跑结果分开记录。", 20, MUTED)
    t(
        1680,
        145,
        " / ".join(str(v) for v in (sum(r["convergence_declared"] for r in rows), len(rows))),
        44,
        TEAL,
        True,
        "end",
    )
    t(1680, 189, "求解器声明收敛的工况", 18, MUTED, False, "end")
    t(58, 262, "01    来流与网格规模", 25, INK, True)
    t(1680, 260, "横条按复跑单元数等比例绘制，起点为零", 17, MUTED, False, "end")
    cols = [
        (58, "工况"),
        (365, "风速  m/s"),
        (512, "风向"),
        (708, "网格设置  m"),
        (860, "粗糙度"),
        (1030, "队列单元"),
        (1680, "复跑单元"),
    ]

    def table(cols, top, data):
        for n, (x, name) in enumerate(cols):
            t(x, top, name, 17, MUTED, True, "end" if n else "start")
        for k, r in enumerate(rows):
            y = top + 59 + k * 68
            sheet.line([(58, y - 40), (1680, y - 40)], RULE)
            for n, ((x, _), value) in enumerate(zip(cols, data(r), strict=True)):
                txt, color = value if isinstance(value, tuple) else (value, INK)
                t(x, y, txt, 21, color, n == 0 or color != INK, "end" if n else "start")

    table(
        cols,
        313,
        lambda r: [
            r["season"],
            f"{r['speed_m_s']:g}",
            f"{r['direction_deg']:g}°",
            f"{r['min_m']:g} – {r['max_m']:g}",
            f"{r['roughness_exponent']:g}",
            ("—" if r["queue_cells"] is None else str(r["queue_cells"]), AMBER),
            (f"{r['cells']:,}", TEAL),
        ],
    )
    mx = max(r["cells"] for r in rows)
    for i, r in enumerate(rows):
        y = 372 + i * 68
        t(144, y - 1, r["case"], 15, MUTED)
        sheet.rect(1081, y - 16, 443, 16, "#e0eae6")
        sheet.rect(1081, y - 16, 443 * r["cells"] / mx, 16, TEAL)
    sheet.line([(58, 551), (1680, 551)], INK, 1.5)
    t(58, 606, "02    网格修整与求解", 25, INK, True)
    if section:
        t(
            1680,
            604,
            f"截面取求解坐标 Z = {rows[0]['z_m']:g} m，平均值按截交面积加权",
            17,
            MUTED,
            False,
            "end",
        )
    else:
        t(1680, 604, "当前未选截面。面数和点数取网格文件头。", 17, MUTED, False, "end")
    cols = [(58, "工况"), (286, "警告次数"), (466, "末次坏面数"), (687, "末步 / 上限"), (912, "收敛声明")]
    cols += (
        [(1141, "截面单元数"), (1400, "平均风速  m/s"), (1680, "平均运动压力  m²/s²")]
        if section
        else [(1141, "点数"), (1400, "面数"), (1680, "坏面检查次数")]
    )

    def detail(r):
        last = r["last_bad_faces"]
        vals = [
            r["season"],
            (r["foam_warning_count"], AMBER if r["foam_warning_count"] else INK),
            ("未记录" if last is None else last, AMBER if last != 0 else INK),
            f"{r['iteration']} / {r['requested_cap']}",
            ("有", TEAL) if r["convergence_declared"] else ("无", AMBER),
        ]
        if section:
            return vals + [
                f"{r['section_cells']:,}",
                f"{r['mean_speed_m_s']:.3f}",
                f"{r['mean_kinematic_pressure_m2_s2']:.3f}",
            ]
        return vals + [f"{r['points']:,}", f"{r['faces']:,}", r["face_check_count"]]

    table(cols, 660, detail)
    sheet.line([(58, 897), (1680, 897)], RULE)
    t(58, 950, "03    如何解读这些数值", 24, INK, True)
    t(
        58,
        1001,
        "警告次数统计首次求解前的 FOAM Warning 记录，同一问题可能反复出现。末次坏面数取网格改进后、写出前的最后一条计数。",
        19,
        MUTED,
    )
    t(
        58,
        1048,
        "末次坏面数为零也不能排除其他网格问题。收敛声明只对应求解器停止条件，仍需检查计算域、边界条件和网格敏感性。",
        19,
        AMBER,
        True,
    )
    t(
        58,
        1095,
        "截面统计涵盖完整截交范围，不代表室外人行区域的达标率。运动压力未经密度换算，不能直接读作 Pa。"
        if section
        else "此组仅核对网格与场文件。可另选截面高度查看对应的分布图。",
        19,
        MUTED,
    )
    if "four_cut_faces" in rows[0]:
        t(
            58,
            1131,
            "四交点面按双线性曲面近似。分离区域按单元合并计数，面积按各片累加。详见复核表。",
            17,
            MUTED,
        )
    sheet.line([(58, 1151), (1680, 1151)], INK)
    t(58, 1197, "数据来自 VENT 原生算例和随附求解器。复跑未写回厂商队列，图表仅供分析。", 17, MUTED)
    t(1680, 1197, "MCP   /   网格与场文件", 17, MUTED, True, "end")
    return sheet.save(folder, stem)


def export(folder, summaries, cap, write_csv, write_board):
    if not summaries or any(not r.get("mesh_audit") for r in summaries):
        return []
    stem = "wind_checks" + (f"_limit_{cap}" if cap else "")
    rows = table(summaries)
    generated = []
    if write_csv:
        path = folder / (stem + ".csv")
        with path.open("x", encoding="utf-8-sig", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        generated.append(path)
    if write_board:
        generated.extend(render(folder, rows, stem))
    return generated
