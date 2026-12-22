"""Post-process the VENT recovery folder for one verified original input run.

Diagnostics only. Never submit a new calculation or infer solver convergence from a file, a
residual threshold chosen by the client, a terminal state or the presence of an iteration.
"""

from __future__ import annotations

import csv
import hashlib
import math
import re
import uuid
from pathlib import Path
from tempfile import TemporaryDirectory

import bridge as b
import handoff as h
import vent_native as vent
import wind_audit
import wind_reference

SEASONS = {"S": ("1", "夏季"), "A": ("2", "过渡季"), "W": ("0", "冬季")}
VARIABLES = ("Ux", "Uy", "Uz", "p", "k", "omega", "epsilon")
REQUIRED = {"Ux", "Uy", "Uz", "p"}
LINE = re.compile(
    r"[\w]+:\s+Solving for (\w+),\s*Initial residual = ([^,\s]+),\s*"
    r"Final residual = ([^,\s]+),\s*No Iterations (\d+)"
)
CONVERGED = re.compile(r"SIMPLE solution converged in (\d+) iterations?\.?")
MAX_LOG = 32 * 1024**2
MAX_STEPS = 20000


def number(value):
    value = float(value)
    if not math.isfinite(value) or value < 0:
        raise ValueError("残差必须为非负有限值")
    return value


def history(raw, iteration):
    """One uninterrupted, integer-time SIMPLE run. Preserve every linear solve in the table."""
    if not 0 < len(raw) <= MAX_LOG or type(iteration) is not int or not 0 < iteration <= MAX_STEPS:
        raise ValueError("复跑日志或步数超出诊断范围")
    lines = raw.replace(b"\r", b"").decode("ascii", errors="replace").splitlines()
    current = 0
    by_step = []
    rows = []
    converged = None
    end = False
    for line in lines:
        line = line.strip()
        if "FOAM FATAL" in line or "Floating point exception" in line:
            raise ValueError("求解日志包含严重错误")
        if line.startswith("Time ="):
            tick = re.fullmatch(r"Time =\s*(\d+)", line)
            if (
                not tick
                or int(tick[1]) != current + 1
                or current >= iteration
                or end
                or converged is not None
            ):
                raise ValueError("复跑日志出现跳步、重复、重启或时间步不符")
            current += 1
            by_step.append({})
        elif current and "Solving for " in line:
            hit = LINE.fullmatch(line)
            if not hit or end or converged is not None:
                raise ValueError("残差行异常，拒绝推断缺失数据")
            var = hit[1]
            if var not in VARIABLES:
                raise ValueError("暂不支持该复跑求解变量")
            initial, final = number(hit[2]), number(hit[3])
            solves = by_step[-1].setdefault(var, [])
            solves.append(initial)
            rows.append(
                {
                    "step": current,
                    "variable": var,
                    "solve": len(solves),
                    "initial": initial,
                    "final": final,
                    "linear_iterations": int(hit[4]),
                }
            )
        elif "SIMPLE solution converged" in line:
            hit = CONVERGED.fullmatch(line)
            if not hit or converged is not None or int(hit[1]) != current or end or not current:
                raise ValueError("收敛声明与当前步数不符")
            converged = current
        elif line == "End" and current:
            end = True
    if not end or current != iteration or any(not REQUIRED.issubset(step) for step in by_step):
        raise ValueError("日志未正常结束、缺少分量或与最新场步数不符")
    names = set(by_step[0])
    if any(set(step) != names for step in by_step):
        raise ValueError("记录的残差变量不连续")
    series = {k: [step[k][0] for step in by_step] for k in VARIABLES if k in names}
    return (
        {
            "solver_reported_convergence": converged is not None,
            "convergence_step": converged,
            "log_complete": True,
            "linear_solves": len(rows),
            "final_step_initial_residuals": {k: v[-1] for k, v in series.items()},
        },
        rows,
        series,
    )


def checkpoint(work, step, original):
    """Compare the later run's optional intermediate fields at the baseline end step."""
    folder = work / str(step)
    if folder.resolve() != folder:
        raise ValueError("出图期间复跑证据发生变化")
    observed = {}
    for component in ("U", "p"):
        path = folder / component
        if path.resolve() != path:
            raise ValueError("出图期间复跑证据发生变化")
        if path.is_file() and 0 < path.stat().st_size <= 96 * 1024**2:
            observed[component] = h.digest(path)
    return {
        "step": step,
        "sha256": observed,
        "match": all(observed[k] == original[f"{step}/{k}"] for k in ("U", "p"))
        if len(observed) == 2
        else None,
    }


def inspect_recovery(run, original, case, dwg, iteration_cap=0):
    ident = case["case"]
    if not re.fullmatch(r"[0-9]{10}[ASW]", ident) or not case["matched"]:
        raise ValueError("工况标识或原始参数不匹配")
    if str(case["season"]) != SEASONS[ident[-1]][0]:
        raise ValueError("文件名与工况季节不一致")
    name = SEASONS[ident[-1]][1]
    info = {
        "case": ident,
        "season": name,
        "wind_speed_m_s": number(case["speed"]),
        "direction_deg": number(case["direction"]),
        "queue_state": case["state"],
        "queue_cells": case.get("queue_cells"),
        "native_verified": False,
        "simulation_verified": False,
    }
    if info["direction_deg"] > 360:
        raise ValueError("请核对原生风向")
    work = vent.recovery_path(run, ident, iteration_cap)
    if not work.exists():
        return dict(info, state="not_started"), [], {}
    if work.resolve() != work:
        raise ValueError("工况目录异常")
    report = vent.recover(run, ident, iteration_cap=iteration_cap)
    if report["state"] != "fields_read":
        return dict(info, state=report["state"], reason=report.get("reason", "")), [], {}
    src = dwg.parent / "ov_cases" / dwg.stem / ident
    stamps = original["inputs"][ident]
    if src not in vent.folders(dwg) or vent.manifest(src) != stamps or not stamps:
        raise ValueError("风场输入文件与提交时记录不符")
    if iteration_cap:
        meta, control = vent.comparison(run, ident, iteration_cap)
        if meta != report.get("comparison") or (work / "system/controlDict").read_bytes() != control:
            raise ValueError("对照上限或基准发生变化")
        stamps = dict(stamps)
        stamps["system/controlDict"] = meta["control_sha256"]
        info.update(
            iteration_cap=iteration_cap,
            baseline_iteration=meta["baseline_iteration"],
            baseline_bound=meta["baseline_bound"],
            changed_field="endTime",
        )
    # The mesher regenerates the boundary file. Compare its result digest separately.
    for rel, sha in stamps.items():
        if rel == "constant/polyMesh/boundary":
            continue
        path = work / rel
        if (
            not path.is_relative_to(work)
            or path.resolve() != path
            or not path.is_file()
            or h.digest(path) != sha
        ):
            raise ValueError("复跑副本的输入文件已改变")
    field = vent.inspect(work)
    if any(field.get(k) != report[k] for k in ("state", "iteration", "velocity", "pressure")):
        raise ValueError("当前场文件与复跑记录不符")
    proofs = vent.evidence_hashes(work, report)
    if iteration_cap and any(
        digest != meta["baseline_files"][name]
        for name, digest in proofs.items()
        if name.startswith("constant/polyMesh/")
    ):
        raise ValueError("对照网格与原始网格不一致")
    bound = report.get("solver_files")
    if bound is not None and bound != proofs:
        raise ValueError("工况网格、控制文件或日志与首次回执不符")
    log = work / "solver.log"
    if not 0 < log.stat().st_size <= MAX_LOG:
        raise ValueError("求解日志为空或超过 32 MiB")
    raw = log.read_bytes()
    if hashlib.sha256(raw).hexdigest() != proofs["solver.log"]:
        raise ValueError("诊断期间日志发生变化")
    result, rows, series = history(raw, field["iteration"])
    reference = wind_reference.compare(work, proofs, series)
    if reference:
        info["residual_reference"] = reference
    mesh_log = raw
    if iteration_cap:
        if field["iteration"] > iteration_cap:
            raise ValueError("求解步数超出对照上限")
        first = vent.recovery_path(run, ident) / "solver.log"
        if first.resolve() != first or first.stat().st_size > MAX_LOG:
            raise ValueError("对照日志路径或大小异常")
        baseline = first.read_bytes()
        if hashlib.sha256(baseline).hexdigest() != meta["baseline_files"]["solver.log"]:
            raise ValueError("比较期间原始记录有变动")
        stop = meta["baseline_iteration"]
        earlier, samples, _ = history(baseline, stop)
        mesh_log = baseline
        info["baseline_log_sha256"] = meta["baseline_files"]["solver.log"]
        info["baseline_u_sha256"] = meta["baseline_files"][f"{stop}/U"]
        info["baseline_reported_convergence"] = earlier["solver_reported_convergence"]
        info["baseline_residuals_match"] = samples == [r for r in rows if r["step"] <= stop]
        info["checkpoint"] = checkpoint(work, stop, meta["baseline_files"])
    if (
        "solver_reported_convergence" in report
        and report["solver_reported_convergence"] != result["solver_reported_convergence"]
    ):
        raise ValueError("求解器收敛声明与复跑回执不符")
    mesh = wind_audit.inspect(mesh_log, work, field, src, case["ini_sha256"])
    if mesh is not None:
        info["mesh_audit"] = mesh
    if proofs != vent.evidence_hashes(work, report):
        raise ValueError("导出期间工况文件发生变化")
    info.update(
        result,
        state="diagnosed",
        iteration=field["iteration"],
        cells=field["velocity"]["count"],
        solver_files=proofs,
        solver_files_bound_at_run=bound is not None,
        ini_sha256=case["ini_sha256"],
        field_velocity=field["velocity"],
        field_pressure=field["pressure"],
    )
    return info, rows, series


def diagnose(
    run, export_csv=False, export_board=False, iteration_cap=0, section_z_m=None, *, selected_case=""
):
    """The caller requests these extra checks explicitly. Ordinary queue polling stays cheap."""
    run = b.valid(run)
    result = vent.status(run)
    record = b.BASE / "studies" / run / "parameters.json"
    stamp = h.digest(record)
    original = b.read(record)
    dwg = h.case_path("VENT", original["drawing"])
    if original.get("dwg_sha256") and h.digest(dwg) != original["dwg_sha256"]:
        raise ValueError("风场原生参数或工作图发生变化，请重新提交")
    cases = result["cases"]
    all_cases = cases
    if not 1 <= len(cases) <= 3 or len({q["case"][-1] for q in cases}) != len(cases):
        raise ValueError("仅支持本次任务的夏季、过渡季和冬季各一份")
    summaries = []
    charts = []
    all_rows = []
    if selected_case:
        cases = [entry for entry in all_cases if entry["case"] == selected_case]
        if len(cases) != 1:
            raise ValueError("case 必须是本次参数提交中唯一的工况编号")
    for case in sorted(cases, key=lambda q: list(SEASONS).index(q["case"][-1])):
        info, rows, series = inspect_recovery(run, original, case, dwg, iteration_cap)
        summaries.append(info)
        if series:
            charts.append((info, series))
            all_rows.extend(dict(case=info["case"], season=info["season"], **row) for row in rows)
    if h.digest(record) != stamp:
        raise ValueError("原始参数记录发生变化")
    full = len(charts) == len(cases)
    info = {
        "run": run,
        "parameter_record_sha256": stamp,
        "native_verified": False,
        "simulation_verified": False,
        "recoveries": summaries,
        "complete": full,
        "diagnosed": len(charts),
        "convergence_declarations": sum(1 for k, _ in charts if k["solver_reported_convergence"]),
        "note": "原队列状态和复跑目录分列。仅核对同一提交的副本、场文件和日志。"
        "曲线取每步每变量首次线性求解的初始残差，CSV 保留各次初始和最终残差。"
        "没有 SIMPLE 明确声明时不判定收敛，复跑不替代原生队列或合规报告。",
    }
    info["iteration_cap"] = iteration_cap
    if selected_case:
        info.update(selected_case=selected_case, source_cases=len(all_cases))
        info["note"] = f"只核对选定工况 {selected_case}，原任务共 {len(all_cases)} 个工况。" + info["note"]
    if iteration_cap:
        info["note"] = f"独立对照上限 {iteration_cap} 步，从零重算，复用相同网格。" + info["note"]
    result["recovery_diagnostics"] = info
    if not (export_board or export_csv) and section_z_m is None:
        return result
    if not full:
        info["export_blocked"] = "有工况尚未完成或证据异常，暂不绘制整组对比。"
        return result

    def validate_sources():
        if h.digest(record) != stamp:
            raise ValueError("出图期间原始任务记录发生变化")
        if (original.get("dwg_sha256") and h.digest(dwg) != original["dwg_sha256"]) or vent.status(run)[
            "cases"
        ] != all_cases:
            raise ValueError("风场原生参数或工作图发生变化，请重新提交")
        for item in summaries:
            src = dwg.parent / "ov_cases" / dwg.stem / item["case"]
            if vent.manifest(src) != original["inputs"][item["case"]]:
                raise ValueError("风场输入文件与提交时记录不符")
            if iteration_cap:
                first = vent.recovery_path(run, item["case"]) / "solver.log"
                if first.resolve() != first or h.digest(first) != item["baseline_log_sha256"]:
                    raise ValueError("出图期间复跑证据发生变化")
                u = first.parent / str(item["baseline_iteration"]) / "U"
                if u.resolve() != u or h.digest(u) != item["baseline_u_sha256"]:
                    raise ValueError("出图期间复跑证据发生变化")
                comparison_folder = vent.recovery_path(run, item["case"], iteration_cap)
                baseline = vent.recover(run, item["case"])
                if baseline["state"] != "fields_read" or baseline["iteration"] != item["baseline_iteration"]:
                    raise ValueError("出图期间复跑证据发生变化")
                current = checkpoint(
                    comparison_folder,
                    item["baseline_iteration"],
                    vent.evidence_hashes(first.parent, baseline),
                )
                if current != item["checkpoint"]:
                    raise ValueError("出图期间复跑证据发生变化")
            work = vent.recovery_path(run, item["case"], iteration_cap)
            fields = {
                "iteration": item["iteration"],
                "velocity": item["field_velocity"],
                "pressure": item["field_pressure"],
            }
            if vent.evidence_hashes(work, fields) != item["solver_files"]:
                raise ValueError("出图期间复跑证据发生变化")

    if section_z_m is not None:
        info["section_note"] = (
            "求解器绝对 Z 坐标。沿实际网格边截交，单元内取场值常数，统计基于全部截交面积。风速为三维速度模长，运动压力单位为 m²/s²。未进行地形跟随、坐标配准、插值或合规判定。"
        )
    root = b.BASE / "exports"

    def note_geometry():
        if any("contour" in r for r in summaries):
            info["section_note"] += (
                " 凸投影四交点面采用双线性曲面的交线近似，分离区域面积相加，同一单元仅计一次。"
            )

    if not (export_csv or export_board):
        from wind_sections import emit

        emit(root, run, summaries, section_z_m, False, False)
        note_geometry()
        validate_sources()
        return result
    if root.resolve() != root:
        raise ValueError("导出路径异常")
    root.mkdir(exist_ok=True)
    final = root / uuid.uuid4().hex
    # Keep a partial CSV or half-rendered map out of the set of published exports.
    with TemporaryDirectory(dir=root, prefix=".wind-") as scratch:
        out = Path(scratch) / "charts"
        out.mkdir()
        generated = write_outputs(
            out, run, summaries, section_z_m, iteration_cap, all_rows, charts, export_csv, export_board
        )
        validate_sources()
        note_geometry()
        info["outputs"] = [{"file": str(final / f.name), "sha256": h.digest(f)} for f in generated]
        info["summary"] = str(final / "summary.json")
        info["export_id"] = final.name
        b.save(out / "summary.json", info)
        if final.resolve() != final or final.exists() or out.resolve() != out:
            raise ValueError("导出路径已变动")
        out.rename(final)
    return result


def write_outputs(
    out, run, summaries, section_z_m, iteration_cap, all_rows, charts, export_csv, export_board
):
    generated = []
    if section_z_m is not None:
        from wind_sections import emit

        generated.extend(emit(out, run, summaries, section_z_m, export_csv, export_board))
    if export_csv:
        file = out / ("wind_residuals" + (f"_limit_{iteration_cap}" if iteration_cap else "") + ".csv")
        with file.open("x", encoding="utf-8-sig", newline="") as fp:
            writer = csv.DictWriter(fp, fieldnames=["iteration_cap", *all_rows[0]])
            writer.writeheader()
            writer.writerows(dict(iteration_cap=iteration_cap or "original", **row) for row in all_rows)
        generated.append(file)
    if export_board:
        from wind_quality_board import render

        generated.extend(render(out, charts))
    generated.extend(wind_audit.export(out, summaries, iteration_cap, export_csv, export_board))
    generated.extend(wind_reference.export(out, summaries, iteration_cap, export_csv, export_board))
    return generated
