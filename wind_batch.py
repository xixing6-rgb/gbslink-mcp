"""One supervised batch of already submitted VENT work copies. Leave the CAD queue untouched."""

from __future__ import annotations

import hashlib
import json
import math
import re
import sys
import time
from pathlib import Path

import bridge as b
import handoff as h
import native_tasks as tasks
import vent_native as vent
import vent_runtime
import wind_quality as qa

RECORD = "wind-batch.json"
BAD = "请提供一项已核对原始输入的 VENT 室外风场任务"
CHANGED = "通风工作图、参数、队列结果或求解输入已改变，停止批量复算"
ZERO_ONLY = "仅处理同一次提交、队列已结束、零网格且没有现成场的全部工况"
SCOPE = "使用 VENT 随附的稳态求解器，在副本逐季复算。原队列不回填。结果须另行核实，不能作为原生报告。"
ACTIVE = ("queued", "starting", "working")
CONFLICT = "选定工况已有中断或异常的复算记录，请保留现场并查询原任务"


def require(value, reason=BAD):
    if not value:
        raise ValueError(reason)


def key(obj):
    return hashlib.sha256(
        json.dumps(obj, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


def parameters(run):
    file = b.BASE / "studies" / b.valid(run) / "parameters.json"
    require(file.is_file() and file.resolve() == file and 0 < file.stat().st_size <= 4_000_000)
    stamp = h.digest(file)
    r = b.read(file)
    require(
        r.get("run") == run
        and r.get("module") == "VENT"
        and r.get("mode") == "submit"
        and r.get("command") == "LJ_V_SWFC"
        and r.get("state") == "inputs_verified"
        and r.get("inputs_verified") is True
        and r.get("inputs")
        and r.get("dwg_sha256")
    )
    path = h.case_path("VENT", r["drawing"])
    require(h.digest(path) == r["dwg_sha256"], CHANGED)
    rows = vent.status(run)["cases"]
    require(1 <= len(rows) <= 3 and len({item["case"][-1] for item in rows}) == len(rows))
    require({item["case"] for item in rows} == set(r["inputs"]), CHANGED)
    items = []
    for item in rows:
        name = item["case"]
        require(re.fullmatch("[0-9]{10}[ASW]", name) and str(item["season"]) == qa.SEASONS[name[-1]][0])
        require(
            item.get("matched") is True
            and item.get("queue_ended") is True
            and item.get("queue_cells") == 0
            and item["state"] == "no_mesh",
            ZERO_ONLY,
        )
        src = path.parent / "ov_cases" / path.stem / name
        require(src in vent.folders(path) and vent.manifest(src) == r["inputs"][name], CHANGED)
        sta = src / "log.txt.StaInfo"
        require(sta.resolve() == sta and sta.is_file(), CHANGED)
        speed, direction = qa.number(item["speed"]), qa.number(item["direction"])
        require(0 <= direction <= 360 and speed > 0)
        items.append(
            {
                "case": name,
                "season": qa.SEASONS[name[-1]][1],
                "speed_m_s": speed,
                "direction_deg": direction,
                "queue_cells": 0,
                "queue_ended": True,
                "queue_sha256": h.digest(sta),
                "inputs_sha256": key(r["inputs"][name]),
            }
        )
    require(h.digest(file) == stamp, CHANGED)
    items.sort(key=lambda item: list(qa.SEASONS).index(item["case"][-1]))
    return {
        "parameter_run": run,
        "parameter_sha256": stamp,
        "drawing": str(path),
        "drawing_sha256": r["dwg_sha256"],
        "cases": items,
    }


def plan(run, iteration_cap, section_z_m, export_csv, export_board):
    require(type(iteration_cap) is int and 0 <= iteration_cap <= 2000, "迭代对照上限必须是 0 至 2000 的整数")
    require(type(export_csv) is bool and type(export_board) is bool)
    if section_z_m is not None:
        require(
            type(section_z_m) in (int, float) and math.isfinite(section_z_m), "截面须为求解坐标系内的有限高度"
        )
        section_z_m = float(section_z_m)
    src = parameters(run)
    inventory = vent_runtime.catalog()
    actions = []
    for case in src["cases"]:
        name = case["case"]
        current = vent.recover(run, name, iteration_cap=iteration_cap)
        state = current["state"]
        require(state in ("preview", "fields_read", "queued", "running"), CONFLICT)
        actions.append(
            {"case": name, "state": state, "action": "solve" if state == "preview" else "check_existing"}
        )
    selection = {
        "source": src,
        "iteration_cap": iteration_cap,
        "section_z_m": section_z_m,
        "export_csv": export_csv,
        "export_board": export_board,
        "runtime_sha256": inventory[2],
    }
    return {
        "module": "VENT",
        "state": "preview",
        "options": selection,
        "plan_sha256": key(selection),
        "actions": actions,
        "drawing": src["drawing"],
        "drawing_sha256": src["drawing_sha256"],
        "parameter_run": run,
        "scope": SCOPE,
        "simulation_verified": False,
        "native_verified": False,
    }


def batch(
    run,
    execute=False,
    iteration_cap=0,
    section_z_m=None,
    export_csv=True,
    export_board=True,
    expected_plan_sha256="",
):
    rec = plan(run, iteration_cap, section_z_m, export_csv, export_board)
    require(
        not expected_plan_sha256 or expected_plan_sha256 == rec["plan_sha256"], "通风批量复算计划与预览不一致"
    )
    if not execute:
        return rec
    return submit(rec)


def submit(rec):
    batch_id = rec["plan_sha256"][:32]
    folder = b.BASE / "studies" / batch_id
    require(folder.resolve() == folder)
    try:
        folder.mkdir()
    except FileExistsError:
        file = folder / RECORD
        require(file.resolve() == file and file.is_file(), "本批次已保留，等待写入回执，未重复发起")
        existing = status(batch_id)
        require(existing["plan_sha256"] == rec["plan_sha256"], CHANGED)
        return existing
    rec.update(state="queued", time=time.time(), run=batch_id, steps=[])
    return tasks.spawn(folder / RECORD, rec, __file__)


def check(rec):
    expected = rec["plan_sha256"]
    opts = rec["options"]
    require(
        expected == key(opts)
        and rec["run"] == expected[:32]
        and rec["module"] == "VENT"
        and rec["parameter_run"] == opts["source"]["parameter_run"]
        and rec["drawing"] == opts["source"]["drawing"]
        and rec["drawing_sha256"] == opts["source"]["drawing_sha256"]
        and rec.get("simulation_verified") is False
        and rec.get("native_verified") is False,
        CHANGED,
    )
    return opts


def verify_step(rec, spec, step):
    opts = rec["options"]
    actual = vent.recover(rec["parameter_run"], spec["case"], iteration_cap=opts["iteration_cap"])
    require(
        actual["state"] == "fields_read"
        and key(actual) == step["evidence"]
        and step["season"] == spec["season"]
        and step["case"] == spec["case"] == actual["case"]
        and type(step.get("reused")) is bool
        and step["iteration"] == actual["iteration"]
        and step["cells"] == actual["velocity"]["count"] == actual["pressure"]["count"]
        and step["runtime_sha256"] == actual.get("runtime_sha256")
        and (step["reused"] or step["runtime_sha256"] == opts["runtime_sha256"])
        and step["convergence_declared"] is (actual.get("solver_reported_convergence") is True),
        CHANGED,
    )
    if opts["iteration_cap"]:
        base = vent.recover(rec["parameter_run"], spec["case"])
        require(base["state"] == "fields_read", CHANGED)
        original = vent.recovery_path(rec["parameter_run"], spec["case"])
        require(vent.evidence_hashes(original, base) == actual["comparison"]["baseline_files"], CHANGED)


def verify_interruption(rec, seen=frozenset()):
    opts = rec["options"]
    resume = opts.get("resume")
    if not resume:
        return
    require(len(seen) < 48 and resume["batch"] not in seen, CHANGED)
    path = b.BASE / "studies" / b.valid(resume["batch"]) / RECORD
    require(path.resolve() == path and h.digest(path) == resume["receipt_sha256"], CHANGED)
    old = b.read(path)
    prev = check(old)
    require(
        {k: v for k, v in prev.items() if k != "resume"} == {k: v for k, v in opts.items() if k != "resume"}
        and old["run"] == resume["batch"],
        CHANGED,
    )
    if "reuse" in resume:
        require(resume["reuse"] == {s["case"]: s["evidence"] for s in old["steps"]}, CHANGED)
    verify_interruption(old, seen | {resume["batch"]})
    require(set(resume["restart"]) <= {item["case"] for item in opts["source"]["cases"]}, CHANGED)
    for name, pin in resume["restart"].items():
        current = vent.recovery_path(rec["parameter_run"], name, opts["iteration_cap"])
        base = "retry-" + name + (f"-limit-{opts['iteration_cap']}" if opts["iteration_cap"] else "")
        require(re.fullmatch(re.escape(base) + r"(?:-resume-[1-9])?", pin["previous"]), CHANGED)
        attempt = int(pin["previous"].partition("-resume-")[2] or 0) + 1
        require(attempt <= 9 and pin["next"] == f"{base}-resume-{attempt}", CHANGED)
        work = current.parent / pin["next"]
        previous = work.parent / pin["previous"]
        require(
            work.resolve() == work
            and (seen or work == current)
            and previous != work
            and previous.resolve() == previous
            and b.read(work / "state.json").get("restarted_from") == pin,
            CHANGED,
        )
        for leaf, keyname in (("state.json", "receipt_sha256"), ("solver.log", "log_sha256")):
            file = previous / leaf
            require(file.resolve() == file and h.digest(file) == pin[keyname], CHANGED)


def verify_summary(rec):
    opts = rec["options"]
    folder = b.BASE / "exports" / b.valid(rec["export_id"])
    file = folder / "summary.json"
    require(file.resolve() == file and h.digest(file) == rec["summary_sha256"], CHANGED)
    doc = b.read(file)
    require(
        doc["run"] == rec["parameter_run"]
        and doc["export_id"] == rec["export_id"]
        and Path(doc["summary"]) == file
        and doc["parameter_record_sha256"] == opts["source"]["parameter_sha256"]
        and doc["iteration_cap"] == opts["iteration_cap"]
        and doc["complete"] is True
        and doc["diagnosed"] == len(doc["recoveries"]) == len(rec["steps"])
        and doc["convergence_declarations"] == rec["convergence_declarations"]
        and doc["simulation_verified"] is False
        and doc["native_verified"] is False
        and len(doc["outputs"]) == rec["outputs"] > 0,
        CHANGED,
    )
    for item, step in zip(doc["recoveries"], rec["steps"], strict=True):
        require(
            item["case"] == step["case"]
            and item["iteration"] == step["iteration"]
            and item["cells"] == step["cells"]
            and item["solver_reported_convergence"] is step["convergence_declared"]
            and item.get("section", {}).get("z_m") == opts["section_z_m"],
            CHANGED,
        )
    paths = set()
    for entry in doc["outputs"]:
        path = Path(entry["file"])
        require(
            path.parent == folder
            and path.resolve() == path
            and path not in paths
            and path.suffix in (".csv", ".png", ".svg")
            and h.digest(path) == entry["sha256"],
            CHANGED,
        )
        paths.add(path)
    require(
        any(p.suffix == ".csv" for p in paths) == opts["export_csv"]
        and any(p.suffix == ".svg" for p in paths) == opts["export_board"],
        CHANGED,
    )


def status(batch_id):
    rec = tasks.read_state(b.BASE / "studies", batch_id, RECORD)
    opts = check(rec)
    if rec["state"] in ("exported", "done"):
        try:
            src = opts["source"]
            require(
                parameters(rec["parameter_run"]) == src
                and rec["cases_checked"] == len(rec["steps"]) == len(src["cases"])
                and rec["convergence_declarations"] == sum(s["convergence_declared"] for s in rec["steps"])
                and (rec["state"] == "exported") == (opts["export_csv"] or opts["export_board"]),
                CHANGED,
            )
            for spec, step in zip(src["cases"], rec["steps"], strict=True):
                verify_step(rec, spec, step)
            verify_interruption(rec)
            if rec["state"] == "exported":
                verify_summary(rec)
            rec["sources_current"] = True
        except (OSError, KeyError, TypeError, ValueError, AttributeError):
            rec.update(state="evidence_changed", sources_current=False, reason=CHANGED)
    return rec


def process(rec, save):
    options = check(rec)
    run = rec["parameter_run"]
    cap = options["iteration_cap"]
    source = options["source"]
    require(source == parameters(run), CHANGED)
    save(state="working", phase="runtime")
    resume = options.get("resume")
    if resume:
        from wind_resume import preview

        reviewed = preview(resume["batch"])
        require(
            reviewed["plan_sha256"] == rec["plan_sha256"] and reviewed["actions"] == rec["actions"], CHANGED
        )
    if any(i["action"] in ("solve", "restart_in_new_folder") for i in rec["actions"]):
        # Recheck the isolated programs before processing a new group. This probe is a child of
        # the worker, never a change to the interactive app's environment.
        detail = vent_runtime.diagnostic(True)
        require(
            detail.get("isolated_ok") is True and detail["runtime_sha256"] == options["runtime_sha256"],
            vent_runtime.FAILED,
        )
        save(runtime=detail)
    for spec in source["cases"]:
        name = spec["case"]
        save(phase="checking", current_case=name, iteration=None)
        require(parameters(run) == source, CHANGED)
        require(vent_runtime.catalog()[2] == options["runtime_sha256"], CHANGED)
        case = vent.recover(run, name, iteration_cap=cap)
        restart = resume["restart"].get(name) if resume else None
        if resume and name in resume["reuse"]:
            require(
                not restart and case["state"] == "fields_read" and key(case) == resume["reuse"][name], CHANGED
            )
        if next(a["action"] for a in rec["actions"] if a["case"] == name) == "check_existing":
            require(not restart and case["state"] in ("queued", "running", "fields_read"), CHANGED)
        created = case["state"] == "preview" or restart is not None
        if created:
            save(phase="submitting")
            case = vent.recover(run, name, execute=True, iteration_cap=cap, restart=restart)
        deadline = time.monotonic() + 7800
        while case["state"] in ("queued", "running"):
            require(time.monotonic() < deadline, "工况等待过久，请查询原复算进程，未启动下一季")
            phase = case.get("step", "waiting")
            if phase != rec.get("phase") or case.get("iteration") != rec.get("iteration"):
                save(phase=phase, iteration=case.get("iteration"))
            time.sleep(3)
            case = vent.recover(run, name, iteration_cap=cap)
        require(case["state"] == "fields_read", CONFLICT)
        if created:
            require(case.get("runtime_sha256") == options["runtime_sha256"], CHANGED)
        rec["steps"].append(
            {
                "case": name,
                "season": spec["season"],
                "reused": not created,
                "iteration": case["iteration"],
                "cells": case["velocity"]["count"],
                "evidence": key(case),
                "runtime_sha256": case.get("runtime_sha256"),
                "convergence_declared": case.get("solver_reported_convergence") is True,
            }
        )
        save(phase="checked")
    save(phase="export", current_case=None, iteration=None)
    verify_interruption(rec)
    require(parameters(run) == source, CHANGED)
    result = qa.diagnose(run, options["export_csv"], options["export_board"], cap, options["section_z_m"])[
        "recovery_diagnostics"
    ]
    require(result["complete"] and result["diagnosed"] == len(rec["steps"]), CHANGED)
    require(parameters(run) == source, CHANGED)
    summary = {
        "phase": "complete",
        "state": "done",
        "cases_checked": result["diagnosed"],
        "convergence_declarations": result["convergence_declarations"],
        "note": result["note"],
    }
    if options["export_csv"] or options["export_board"]:
        folder = b.BASE / "exports" / b.valid(result["export_id"])
        doc = folder / "summary.json"
        require(doc.resolve() == doc and doc == Path(result["summary"]) and b.read(doc) == result, CHANGED)
        summary.update(
            state="exported",
            export_id=result["export_id"],
            summary_sha256=h.digest(doc),
            outputs=len(result["outputs"]),
        )
    save(**summary)


def main(batch_id):
    file = b.BASE / "studies" / b.valid(batch_id) / RECORD
    require(file.resolve() == file)
    rec = b.read(file)
    require(rec["state"] == "queued" and rec["run"] == batch_id)
    check(rec)
    tasks.begin(file, rec)

    def save(**fields):
        rec.update(**fields, updated=time.time())
        b.save(file, rec)

    try:
        process(rec, save)
    except Exception as exc:
        from tool_validation import public_message

        save(
            state="blocked",
            reason=public_message(exc) or "通风批量复算未完成。请查原工况记录。",
        )


if __name__ == "__main__" and len(sys.argv) == 3 and sys.argv[1] == "run":
    main(sys.argv[2])
