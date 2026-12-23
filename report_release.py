"""Release an unchanged DOCX belonging to a dedicated WPS Writer instance of one report.

Never set Saved, dismiss prompts, quit an application or pass a discard/save option.
An unavailable, edited, foreground, shared or reopened document remains untouched.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import time
from pathlib import Path

import psutil

import bridge as b
import light_model as lm
import native_report as reports
from verify_package import ensure

RULE = "仅可关闭已核验、独占、未改动、非前台的 WPS 原生报告。请保留其他窗口。"
PREVIEW = "请先预览指定的报告任务并核对本次窗口摘要"
TIMEOUT = "未确认报告窗口状态。请先重新预览，勿重复执行原命令。"


def candidates(runs):
    ensure(
        type(runs) is list
        and 1 <= len(runs) <= 8
        and all(type(v) is str for v in runs)
        and len(set(runs)) == len(runs),
        "每次仅允许 1 至 8 个不同的 Word 报告任务号",
    )
    out = {}
    for rid in runs:
        r = reports.read(b.valid(rid))
        ensure(
            r.get("export_verified") is True
            and r.get("state") == "exported"
            and r.get("format") == "word"
            and r.get("module") in b.CAT,
            RULE,
        )
        p = b.BASE / "studies" / rid / (r["module"] + ".docx")
        ensure(str(p) == r["report"]["path"] and p.resolve() == p and p.is_file(), RULE)
        out[str(p)] = dict(
            run=rid, module=r["module"], sha256=r["report"]["sha256"], start=r["time"], end=r["ended"]
        )
    return out


def locate(wanted):
    import pythoncom as c
    import win32com.client as win

    rot = c.GetRunningObjectTable()
    ctx = c.CreateBindCtx(0)
    found = {}
    for obj in rot:
        try:
            name = obj.GetDisplayName(ctx, None)
        except c.com_error:
            continue
        if name in wanted:
            ensure(name not in found, RULE)
            found[name] = win.Dispatch(rot.GetObject(obj).QueryInterface(c.IID_IDispatch))
    return found


def process_info(hwnd):
    import win32gui
    import win32process

    pid = win32process.GetWindowThreadProcessId(hwnd)[1]
    front = win32gui.GetForegroundWindow()
    ensure(front and win32process.GetWindowThreadProcessId(front)[1] != pid, RULE)
    proc = psutil.Process(pid)
    ensure(
        proc.name().lower() == "wps.exe"
        and any(re.fullmatch(r"[-/]+(?:automation|embedding)", arg, re.I) for arg in proc.cmdline()[1:]),
        RULE,
    )
    return pid, proc.create_time()


def confirm(doc, name, row):
    path = Path(name)
    ensure(path.resolve() == path and path.is_file() and lm.digest(path) == row["sha256"], RULE)
    ensure(
        str(doc.FullName) == name
        and not doc.ReadOnly
        and int(doc.SaveFormat) == 12
        and int(doc.Application.Documents.Count) == 1
        and int(doc.Windows.Count) == 1,
        RULE,
    )
    hwnd = int(doc.ActiveWindow.Hwnd)
    pid, born = process_info(hwnd)
    ensure(
        row["start"] <= born <= row["end"]
        and int(doc.ActiveWindow.Hwnd) == hwnd
        and str(doc.FullName) == name
        and doc.Saved is True,
        RULE,
    )
    return dict(row, pid=pid, born=born, hwnd=hwnd)


def operate(runs, execute, expected):
    wanted = candidates(runs)
    docs = locate(wanted)
    plan = {}
    kept = []
    for name, row in wanted.items():
        try:
            plan[name] = confirm(docs[name], name, row)
        except Exception:
            kept.append(row["run"])
    key = lm.sha(json.dumps([runs, list(plan.values())], sort_keys=True).encode())
    result = dict(
        selected=list(plan.values()), kept=kept, plan_sha256=key, closed=[], unconfirmed=[], note=RULE
    )
    if not execute:
        return dict(state="preview", **result)
    ensure(expected == key and plan, PREVIEW)
    for name, pin in plan.items():
        rid = pin["run"]
        doc = docs[name]
        try:
            ensure(confirm(doc, name, wanted[name]) == pin, RULE)
        except Exception:
            kept.append(rid)
            continue
        try:
            doc.Close()
            for _ in range(10):
                if not locate({name}):
                    break
                time.sleep(0.1)
            else:
                raise ValueError(TIMEOUT)
            ensure(lm.digest(Path(name)) == pin["sha256"], RULE)
            result["closed"].append(rid)
        except Exception:
            result["unconfirmed"].append(rid)
    return dict(state="closed" if len(result["closed"]) == len(plan) else "partial", **result)


def request(runs, execute=False, expected=""):
    candidates(runs)
    ensure(
        type(execute) is bool
        and type(expected) is str
        and (not execute and not expected or execute and re.fullmatch("[a-f0-9]{64}", expected)),
        PREVIEW,
    )
    try:
        p = subprocess.run(
            [sys.executable, "-X", "utf8", str(Path(__file__).resolve())],
            cwd=b.BASE,
            input=json.dumps([runs, execute, expected]).encode(),
            timeout=70,
            capture_output=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        ensure(p.returncode == 0, TIMEOUT)
        rec = json.loads(p.stdout)
        ensure(rec.get("state") in ("preview", "closed", "partial"), PREVIEW)
        return rec
    except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError) as exc:
        raise ValueError(TIMEOUT) from exc


if __name__ == "__main__":
    import native_tasks as tasks

    try:
        selection, execute, plan = json.load(sys.stdin)
        if execute:
            with tasks.cad_lock(b.BASE / "studies"):
                response = operate(selection, execute, plan)
        else:
            response = operate(selection, execute, plan)
    except ValueError:
        response = dict(state="blocked")
    print(json.dumps(response))
