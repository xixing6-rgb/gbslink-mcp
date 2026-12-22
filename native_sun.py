"""Run the specific ZWCAD/SUN report prompts using CAD entities, never screen coordinates."""

from __future__ import annotations

import glob
import re
import time
from pathlib import Path

import psutil

import bridge as b
import cad_binding
import handoff as h
import native_params as n
import native_tasks as tasks
import report_progress as progress
import sun_profile
import sun_tables as tables
from sun_tables import require

COMMAND = "LJ_RZ_RZBG"
READ = "GBSSUNTABLES"
PLUGIN = "未确认本版日照读表组件，请运行 01-setup 并使用新测试宿主"
WRONG = "日照当前命令、图纸或选表提示与本次报告不符，未发送下一步"
MISSING = "未核实本次新生成的三张日照表格快照"
FRESH = "请使用单独目录内的日照工作副本，保留既有任务及其表格快照"


def snapshots(path):
    return list(path.parent.glob(glob.escape(path.stem) + ".sun-tables-*"))


def fresh(path):
    require(not snapshots(path), FRESH)


def verify_drawing(doc, rec, path):
    app = doc.Application
    host = rec["host"]
    require(
        rec["module"] == "SUN"
        and not rec["calculate"]
        and rec["command"] == COMMAND
        and not doc.ReadOnly
        and str(doc.GetVariable("CPROFILE")).upper() == "SUN2025"
        and int(app.HWND) == host["hwnd"]
        and Path(app.ActiveDocument.FullName) == path
        and Path(doc.FullName) == path
        and int(doc.HWND) == int(app.ActiveDocument.HWND) == rec["sun_mdi"]
        and cad_binding.matches("SUN", path, host["pid"], host["hwnd"])
        and h.digest(path) == rec["drawing_sha256"],
        WRONG,
    )


def world(doc, units):
    require(
        all(
            tuple(doc.GetVariable(var)) == xyz
            for var, xyz in [
                ("UCSORG", (0.0, 0.0, 0.0)),
                ("UCSXDIR", (1.0, 0.0, 0.0)),
                ("UCSYDIR", (0.0, 1.0, 0.0)),
            ]
        )
        and int(doc.GetVariable("INSUNITS")) == units
        and units in (0, 4)
        and int(doc.GetVariable("TILEMODE")) == 1,
        WRONG,
    )


def prepare(out, rec, path, save):
    progress.mark(rec, "sun_read", save)
    fresh(path)
    doc = tasks.idle_document(rec["host"], "SUN", path)
    rec["sun_mdi"] = int(doc.HWND)
    verify_drawing(doc, rec, path)
    rec["sun_insunits"] = int(doc.GetVariable("INSUNITS"))
    world(doc, rec["sun_insunits"])
    require(doc.GetVariable("DBMOD") == 0, "日照报告需要干净的已保存图纸副本")
    dll = b.BASE / "native" / "GBSSunTables.dll"
    code = dll.with_name("SunTables.cs")
    require(
        dll.resolve() == dll
        and dll.is_file()
        and code.is_file()
        and code.stat().st_mtime_ns <= dll.stat().st_mtime_ns
        and '"' not in str(dll),
        PLUGIN,
    )
    proc = psutil.Process(rec["host"]["pid"])

    def loaded():
        mods = [Path(o.path) for o in proc.memory_maps() if Path(o.path).name.lower() == dll.name.lower()]
        require(not mods or mods == [dll], PLUGIN)
        return bool(mods)

    if not loaded():
        tasks.same_host(rec["host"], "SUN")
        verify_drawing(doc, rec, path)
        require(not doc.GetVariable("CMDACTIVE"), WRONG)
        doc.SendCommand('(command "_NETLOAD" "' + dll.as_posix() + '")\n')
        time.sleep(0.5)
        require(loaded(), PLUGIN)
    verify_drawing(doc, rec, path)
    require(not doc.GetVariable("CMDACTIVE") and doc.GetVariable("DBMOD") == 0, WRONG)
    (out / "sun-read.once").touch(exist_ok=False)
    started = time.time()
    doc.SendCommand(READ + "\n")
    verify_drawing(doc, rec, path)
    require(not doc.GetVariable("CMDACTIVE") and doc.GetVariable("DBMOD") == 0, WRONG)
    files = [p for p in snapshots(path) if p.suffix == ".txt"]
    require(len(files) == 1 and files[0].stat().st_mtime >= started - 2, MISSING)
    source = files[0]
    rec["sun_snapshot"] = source.name
    require(tables.table_path(path, rec) == source and not source.with_suffix(".evt").exists(), MISSING)
    summary = tables.read_file(source)
    details = rec["sun_overview"].copy()
    require(details.get("project", summary["project"]) == summary["project"], sun_profile.MISMATCH)
    rec["sun_name_from_table"] = "project" not in details
    details["project"] = summary["project"]
    rec["sun_overview"] = sun_profile.validate("SUN", details)
    rec["sun_summary"] = summary
    rec["sun_plugin_sha256"] = h.digest(dll)
    for role in tables.ORDER:
        sheet_point(doc, summary["sheets"][role], role)
    progress.mark(rec, "sun_ready", save, force=True)


def before_dispatch(out, rec, path, doc):
    verify_drawing(doc, rec, path)
    world(doc, rec["sun_insunits"])
    source = tables.table_path(path, rec)
    require(
        (out / "sun-read.once").is_file()
        and not source.with_suffix(".evt").exists()
        and tables.read_file(source) == rec["sun_summary"]
        and int(doc.HWND) == rec["sun_mdi"]
        and not doc.GetVariable("DBMOD"),
        MISSING,
    )


def sheet_point(doc, rec, role):
    obj = doc.HandleToObject(rec["handle"])
    low, high = obj.GetBoundingBox()
    box = [*low[:2], *high[:2]]
    require(
        obj.Handle == rec["handle"]
        and obj.ObjectName == "TDbSheet"
        and obj.Visible
        and obj.Layer == "建筑-文字"
        and obj.CellTextCont == tables.HEADS[role]
        and obj.CellCol == obj.CellRow == 1
        and low[2] == high[2] == 0
        and len(rec["box"]) == 4
        and all(abs(x - y) < 0.0002 for x, y in zip(box, rec["box"])),
        WRONG,
    )
    return f"{low[0]:.6f},{high[1]:.6f}"


def previous(index, prompt):
    if index == 0:
        return bool(re.fullmatch(r"命令[:：]\s*LJ_RZ_RZBG", prompt))
    if index not in (1, 2):
        return False
    return prompt == "请选择" + tables.NAMES[index - 1] + "<退出>:"


def select(out, rec, path, save):
    import cad_runtime

    require(rec.get("cover_accepted") is True and (out / "report-send.once").is_file(), WRONG)
    source = tables.table_path(path, rec)
    trace = source.with_suffix(".evt")
    sheets = rec["sun_summary"]["sheets"]

    def wait_for(count):
        until = time.monotonic() + 10
        while time.monotonic() < until:
            if trace.exists():
                nlines, digest = tables.trace(trace, sheets)
                require(nlines <= count, tables.TRACE)
                if nlines == count:
                    return digest
            time.sleep(0.1)
        raise ValueError(tables.TRACE)

    def active(index, confirmation):
        tasks.same_host(rec["host"], "SUN")
        info = cad_runtime.window_state(rec["host"]["pid"], path)
        require(
            info["main_hwnd"] == rec["host"]["hwnd"]
            and not any(
                info.get(k)
                for k in ("modal", "login", "protected", "license_disconnected", "license_missing")
            ),
            WRONG,
        )
        doc = n.document("SUN", path)
        verify_drawing(doc, rec, path)
        require(h.digest(source) == rec["sun_summary"]["snapshot_sha256"], tables.SOURCE)
        world(doc, rec["sun_insunits"])
        expected = 2 + index * 3 + int(confirmation)
        require(tables.trace(trace, sheets)[0] == expected, tables.TRACE)
        prompt = str(doc.GetVariable("LASTPROMPT")).strip()
        require(doc.GetVariable("CMDNAMES") == COMMAND and doc.GetVariable("CMDACTIVE") == 1, WRONG)
        require(re.fullmatch(r"找到\s*1\s*个", prompt) if confirmation else previous(index, prompt), WRONG)
        return doc

    for i, key in enumerate(tables.ORDER):
        progress.mark(rec, "sun_" + key, save, force=True)
        wait_for(2 + i * 3)
        time.sleep(0.25)
        doc = active(i, False)
        pos = sheet_point(doc, sheets[key], key)
        verify_drawing(doc, rec, path)
        require(tables.trace(trace, sheets)[0] == 2 + i * 3, tables.TRACE)
        (out / ("sun-" + key + ".once")).touch(exist_ok=False)
        doc.SendCommand(pos + "\n")
        wait_for(3 + i * 3)
        time.sleep(0.3)
        doc = active(i, True)
        (out / ("sun-" + key + "-accept.once")).touch(exist_ok=False)
        doc.SendCommand("\n")
        wait_for(5 + i * 3)
        rec["steps"].append("核对并选中" + tables.NAMES[i])
        progress.mark(rec, "sun_" + key, save, force=True)
    rec["sun_trace_sha256"] = tables.trace(trace, sheets, complete=True)[1]
    progress.mark(rec, "document", save, force=True)
