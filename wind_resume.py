"""Explicit, reviewed recovery for a stopped local batch. Original receipts remain untouched."""

from __future__ import annotations

import re
import time
from pathlib import Path

import psutil

import bridge as b
import handoff as h
import native_tasks as tasks
import vent_native as vent
import vent_runtime
import wind_batch as batch

STOP = "只允许恢复进程已退出的中断批次或工况齐全的出图失败批次，保留已有记录"
CONFLICT = "中断现场已发生变化，不重复派发"
WAIT = "复算程序仍在运行、存在正迭代步或状态尚未稳定，请稍后核对原任务"
APPROVE = "恢复前请先预览，原样传回本次恢复的 expected_plan_sha256"
SCOPE = "保留旧批次和中断目录。仅对无正步场文件的中断工况从头复跑，继续未开始的工况。出图失败仅复核已有场文件并重新导出。"


def no_worker(pid):
    if type(pid) is not int or pid <= 0:
        return False
    return not psutil.pid_exists(pid)


def interrupted(run, case, cap):
    work = vent.recovery_path(run, case, cap)
    receipt = work / "state.json"
    log = work / "solver.log"
    current = vent.recover(run, case, iteration_cap=cap)
    batch.require(current["state"] == "interrupted" and no_worker(current.get("pid")), STOP)
    batch.require(
        log.resolve() == log
        and log.is_file()
        and log.stat().st_size <= 32 * 1024**2
        and time.time() - max(log.stat().st_mtime, receipt.stat().st_mtime) >= 30
        and not any(p.name != "0" and re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", p.name) for p in work.iterdir()),
        WAIT,
    )
    names = {n.casefold() + ".exe" for n in vent_runtime.PROGRAMS}
    for proc in psutil.process_iter(["name"]):
        if (proc.info.get("name") or "").casefold() in names:
            try:
                # Some unrelated applications use the same solver. Only this private
                # work directory and its per-attempt runtime folder belong to this job.
                active = Path(proc.cwd()).resolve() == work or Path(proc.exe()).resolve().is_relative_to(work)
            except psutil.NoSuchProcess:
                continue
            except (psutil.Error, OSError):
                active = True
            batch.require(not active, WAIT)
    base, sep, n = work.name.partition("-resume-")
    attempt = int(n) + 1 if sep else 1
    batch.require(attempt <= 9, STOP)
    candidate = work.with_name(f"{base}-resume-{attempt}")
    batch.require(candidate.resolve() == candidate and not candidate.exists(), CONFLICT)
    return {
        "previous": work.name,
        "next": candidate.name,
        "receipt_sha256": h.digest(receipt),
        "log_sha256": h.digest(log),
        "last_observed_iteration": current.get("iteration"),
    }


def previous(run):
    path = b.BASE / "studies" / b.valid(run) / batch.RECORD
    old = tasks.read_state(b.BASE / "studies", run, batch.RECORD)
    export_only = (
        old["state"] == "blocked" and old.get("phase") == "export" and old.get("current_case") is None
    )
    batch.require((old["state"] == "worker_interrupted" or export_only) and no_worker(old.get("pid")), STOP)
    options = batch.check(old)
    batch.require(
        batch.parameters(old["parameter_run"]) == options["source"]
        and vent_runtime.catalog()[2] == options["runtime_sha256"],
        batch.CHANGED,
    )
    specs = options["source"]["cases"]
    batch.require(len(old["steps"]) <= len(specs))
    if export_only:
        batch.require(len(old["steps"]) == len(specs) and not old.get("export_id"), STOP)
    batch.verify_interruption(old)
    for spec, step in zip(specs, old["steps"]):
        batch.verify_step(old, spec, step)
    return old, h.digest(path)


def preview(run):
    old, stamp = previous(run)
    source = old["options"]["source"]
    options = {k: v for k, v in old["options"].items() if k != "resume"}
    pins = {}
    actions = []
    finished = {r["case"] for r in old["steps"]}
    for spec in source["cases"]:
        name = spec["case"]
        item = vent.recover(old["parameter_run"], name, iteration_cap=options["iteration_cap"])
        state = item["state"]
        if name in finished:
            batch.require(state == "fields_read", CONFLICT)
        if state == "interrupted":
            pins[name] = interrupted(old["parameter_run"], name, options["iteration_cap"])
            action = "restart_in_new_folder"
        elif state == "fields_read":
            action = "check_existing"
        elif state == "preview":
            action = "solve"
        else:
            raise ValueError(WAIT)
        actions.append({"case": name, "state": state, "action": action})
    options["resume"] = {
        "batch": run,
        "receipt_sha256": stamp,
        "restart": pins,
        "reuse": {a["case"]: step["evidence"] for a, step in zip(actions, old["steps"])},
    }
    return {
        "module": "VENT",
        "state": "preview",
        "options": options,
        "plan_sha256": batch.key(options),
        "actions": actions,
        "drawing": source["drawing"],
        "drawing_sha256": source["drawing_sha256"],
        "parameter_run": old["parameter_run"],
        "scope": SCOPE,
        "simulation_verified": False,
        "native_verified": False,
    }


def resume(run, execute=False, expected_plan_sha256=""):
    b.valid(run)
    if execute:
        batch.require(re.fullmatch("[0-9a-f]{64}", expected_plan_sha256), APPROVE)
        bid = expected_plan_sha256[:32]
        if (b.BASE / "studies" / bid / batch.RECORD).is_file():
            rec = batch.status(bid)
            batch.require(
                rec["plan_sha256"] == expected_plan_sha256
                and rec["options"].get("resume", {}).get("batch") == run,
                CONFLICT,
            )
            return rec
    proposal = preview(run)
    batch.require(not expected_plan_sha256 or proposal["plan_sha256"] == expected_plan_sha256, CONFLICT)
    if not execute:
        return proposal
    return batch.submit(proposal)
