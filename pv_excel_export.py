"""SaveCopyAs for one newly spawned, attributable BPV workbook. No active-document fallback."""

from __future__ import annotations

import json
import math
import re
import time
import uuid
from pathlib import Path
from tempfile import TemporaryDirectory

import psutil

import bridge as b
import light_model as lm
import native_pv as pv
import native_report as reports
import pv_excel as xls
from verify_package import ensure

RECEIPT = "GBSLink.bpv-xls/1"
SOURCE_ERROR = "光伏精算、报告或原图不属于同一次计算"
NO_BOOK = "未找到唯一匹配的新建光伏工作簿。请保留 WPS 原窗口，不要重复提交精算。"
CHANGED = "光伏 Excel 计划、来源或工作簿已变化"
PICTURE_LABELS = ("全周期发电量", "太阳能总辐照量", "收益平衡", "首年发电量")


def digest(obj):
    return lm.sha(json.dumps(obj, sort_keys=True, allow_nan=False, separators=(",", ":")).encode("utf8"))


def source(run, origin=""):
    """Bind the report, source files, and a tightly bounded workbook creation time."""
    r = reports.read(run)
    ensure(
        r.get("state") == "exported"
        and r.get("module") == "BPV"
        and r.get("format") == "word"
        and r.get("export_verified")
        and r.get("pv_sources")
        and r["command"] == "LJ_RZ_GFBG",
        SOURCE_ERROR,
    )
    path = pv.h.case_path("BPV", r["drawing"])
    calc = reports.read(origin) if origin else r
    root = b.BASE / "studies" / b.valid(calc["run"])
    files = [root / "report.json", b.BASE / "studies" / run / "report.json", Path(r["report"]["path"])]
    ensure(
        calc.get("module") == "BPV"
        and calc.get("calculate")
        and calc.get("pv_data_checked")
        and all(calc[key] == r[key] for key in ("drawing", "drawing_sha256", "host", "command")),
        SOURCE_ERROR,
    )
    marker = root / "pv_export.once"
    evidence = pv.verify_pictures(path, calc["born"])
    ensure(len(evidence) == 4, SOURCE_ERROR)
    photos = [pv.case_files(path)[0].parent / "ReportPics" / name for name in pv.PICTURES]
    latest = max(f.stat().st_mtime for f in photos)
    if origin:
        other = root / "pv_resume.json"
        recovery = lm.decode(lm.read_bytes(other, root, 100_000))
        ensure(
            calc["state"] in ("blocked", "worker_interrupted")
            and not r["calculate"]
            and recovery["run"] == origin
            and recovery["report_sha256"] == lm.digest(root / "report.json")
            and recovery["state"] == "xml_verified"
            and recovery["xml_verified"] is True
            and recovery["host"] == calc["host"]
            and recovery["verified_sources"] == r["pv_sources"]
            and recovery["images"] == evidence
            and recovery["ended"] <= r["ended"]
            and calc["born"] <= recovery["time"] <= recovery["ended"],
            SOURCE_ERROR,
        )
        files.append(other)
        stamp = recovery["time"]
        until = recovery["ended"] + 5
    else:
        ensure(
            calc.get("pv_pictures") == evidence
            and calc.get("economic_settings")
            and calc["steps"].count("经济分析 XML 与首年发电量相符") == 1,
            SOURCE_ERROR,
        )
        stamp = latest
        until = r["ended"]
    if calc.get("pv_export_guard") or origin:
        ensure(marker.resolve() == marker and marker.is_file() and marker.stat().st_size == 0, SOURCE_ERROR)
        stamp = marker.stat().st_mtime
        files.append(marker)
    ensure(latest - 2 <= stamp <= until and stamp >= calc["born"], SOURCE_ERROR)
    window = [stamp - 0.25, min(stamp + 20.0, until)]
    result = pv.yield_summary(str(path), run)
    ensure(
        result.get("word_tables_match")
        and result["sources"] == r["pv_sources"]
        and result["drawing_sha256"] == r["drawing_sha256"],
        SOURCE_ERROR,
    )
    native = [*pv.case_files(path), *photos]
    raw = {**result["sources"], **{e["name"]: e["sha256"] for e in evidence}}
    proof = dict(
        report_run=run,
        origin_run=origin,
        drawing_sha256=r["drawing_sha256"],
        word_sha256=result["word_sha256"],
        window=window,
        native=raw,
    )
    return proof, path, result, native, files


def identity(book):
    import win32process

    pid = win32process.GetWindowThreadProcessId(int(book.Application.Hwnd))[1]
    proc = psutil.Process(pid)
    ensure(proc.name().lower() in ("et.exe", "excel.exe"), NO_BOOK)
    return dict(pid=pid, born=proc.create_time())


def in_window(who, window):
    return (
        isinstance(who, dict)
        and type(who.get("pid")) is int
        and who["pid"] > 0
        and type(who.get("born")) in (float, int)
        and window[0] <= who["born"] <= window[1]
    )


def parse_book(book):
    ensure(
        not book.Path
        and not book.HasVBProject
        and int(book.FileFormat) == 56
        and book.Sheets.Count == book.Worksheets.Count == 6
        and book.Application.Workbooks.Count == 1
        and not book.LinkSources(1)
        and not book.LinkSources(2),
        NO_BOOK,
    )
    tables = []
    for ix, (nr, nc) in enumerate(xls.LIMITS, 1):
        sheet = book.Worksheets(ix)
        ensure(sheet.Name == xls.SHEETS[ix - 1] and sheet.Visible, NO_BOOK)
        used = sheet.UsedRange
        rows, cols = used.Row + used.Rows.Count - 1, used.Column + used.Columns.Count - 1
        ensure(1 <= rows <= nr and 1 <= cols <= nc, NO_BOOK)
        tables.append(sheet.Range(sheet.Cells(1, 1), sheet.Cells(rows, cols)).Value2)
    return xls.info_from_rows(tables)


def locate(window):
    """Ignore unrelated ROT entries without enumerating their ranges or worksheet contents."""
    import pythoncom as c
    import win32com.client as win

    rot = c.GetRunningObjectTable()
    ctx = c.CreateBindCtx(0)
    choices = []
    for obj in rot:
        try:
            key = obj.GetDisplayName(ctx, None)
            if not re.fullmatch(r"PV组件发电量报告书\d{1,8}", key):
                continue
            book = win.Dispatch(rot.GetObject(obj).QueryInterface(c.IID_IDispatch))
            who = identity(book)
            if in_window(who, window) and book.Name == key and not book.Path:
                choices.append((book, who))
        except (c.com_error, psutil.Error, OSError, ValueError, AttributeError):
            continue
    ensure(len(choices) == 1, NO_BOOK)
    return choices[0]


def plain_info(info):
    """Normalize floating point roundoff across the two readers only for preview binding."""

    def norm(a):
        if isinstance(a, float):
            ensure(math.isfinite(a), CHANGED)
            return float(f"{a:.12g}")
        if isinstance(a, list):
            return [norm(v) for v in a]
        if isinstance(a, dict):
            return {k: norm(v) for k, v in a.items()}
        return a

    return digest(norm(info))


def bound_key(proof, who, data_hash, include_native):
    ensure(type(include_native) is bool and in_window(who, proof["window"]), NO_BOOK)
    return digest([RECEIPT, proof, who, data_hash, include_native])


def transfer(run, origin, execute, expected, include_native):
    proof, path, original, native, _ = source(run, origin)
    book, who = locate(proof["window"])
    info = parse_book(book)
    metrics = xls.compare(info, path, original)
    key = bound_key(proof, who, plain_info(info), include_native)
    rec = dict(
        format=RECEIPT,
        state="preview",
        module="BPV",
        source=proof,
        workbook_identity=who,
        report_run=run,
        origin_run=origin,
        include_native_data=include_native,
        metrics=metrics,
        plan_sha256=key,
        export_verified=False,
        simulation_verified=False,
        note=xls.NOTE,
    )
    if not execute:
        ensure(not expected, CHANGED)
        return rec
    ensure(expected == key and re.fullmatch(r"[0-9a-f]{64}", expected), CHANGED)
    folder = b.BASE / "exports" / uuid.uuid4().hex
    ensure(folder.resolve() == folder, CHANGED)
    folder.mkdir(parents=True)
    dest = folder / "BPV.xls"
    ensure(
        identity(book) == who
        and not book.Path
        and not dest.exists()
        and plain_info(parse_book(book)) == plain_info(info),
        CHANGED,
    )
    book.SaveCopyAs(str(dest))
    ensure(identity(book) == who and not book.Path and source(run, origin)[0] == proof, CHANGED)
    data = xls.read(dest)
    ensure(plain_info(data) == plain_info(info) and xls.compare(data, path, original) == metrics, CHANGED)
    rec.update(
        state="exported",
        export_id=folder.name,
        file=str(dest),
        sha256=lm.digest(dest),
        bytes=dest.stat().st_size,
        export_verified=True,
        epoch=time.time(),
    )
    rec["charts"] = products(folder, data)
    b.save(folder / "bpv_excel.json", rec)
    return rec


def export(run, origin="", execute=False, expected="", include_native=False):
    import pythoncom

    ensure(type(execute) is bool and type(include_native) is bool, CHANGED)
    pythoncom.CoInitialize()
    try:
        try:
            return transfer(run, origin, execute, expected, include_native)
        except (pythoncom.com_error, AttributeError, psutil.Error) as exc:
            raise ValueError(NO_BOOK) from exc
    finally:
        pythoncom.CoUninitialize()


def products(folder, data):
    from pv_finance_board import render

    return {p.name: lm.digest(p) for p in render(folder, data)}


def collect(owner, run, file):
    r = owner.read(file)
    ensure(
        r["format"] == RECEIPT
        and r["state"] == "exported"
        and r["export_id"] == run
        and r["module"] == "BPV"
        and r["export_verified"] is True
        and r["simulation_verified"] is False,
        CHANGED,
    )
    owner.original(r["report_run"], "BPV")
    proof, path, original, native, files = source(r["report_run"], r["origin_run"])
    for p in files:
        if p.name != "pv_export.once":
            owner.pin(p)
    for p in native:
        owner.pin(p, proof["native"][p.name])
    book = file.parent / "BPV.xls"
    ensure(r["source"] == proof and r["file"] == str(book) and book.stat().st_size == r["bytes"], CHANGED)
    owner.pin(book, r["sha256"])
    data = xls.read(book)
    ensure(
        bound_key(proof, r["workbook_identity"], plain_info(data), r["include_native_data"])
        == r["plan_sha256"]
        and xls.compare(data, path, original) == r["metrics"],
        CHANGED,
    )
    with TemporaryDirectory() as scratch:
        expected = products(Path(scratch), data)
    ensure(expected == r["charts"], CHANGED)
    owner.start(
        run,
        "BPV",
        "光伏发电与投资收益 · Excel",
        f"原生六张表，已核对 12 个月、25 年、两组 24 时电价与 {len(data['components'])} 种组件。"
        + f"静态投资回收期为{data['payback_raw']}。"
        + xls.NOTE,
        file,
    )
    owner.add(book, r["sha256"], "原生 Excel · 产能估算与投资收益", file.parent)
    for name, sha in expected.items():
        owner.add(
            file.parent / name,
            sha,
            "投资收益与减排复核" if not name.endswith(".csv") else "逐年发电与收益明细",
            file.parent,
            chart=True,
        )
    if r["include_native_data"]:
        for p, label in zip(
            native, ("项目与月度结果", "逐时发电", "经济分析 XML", *PICTURE_LABELS), strict=True
        ):
            owner.add(p, proof["native"][p.name], "原生 · " + label, p.parent)


WAIT_HINT = "未确认唯一的光伏原生工作簿。Word 保留。可用 native_history 查询 pv_excel，或在原工作簿还打开时预览 native_pv_excel。"


def bounded(run, origin="", execute=False, expected="", include_native=False, *, attached=False):
    """Keep an unresponsive desktop spreadsheet out of the long-lived MCP server."""
    import subprocess
    import sys

    b.valid(run)
    if origin:
        b.valid(origin)
    ensure(
        type(execute) is bool
        and type(include_native) is bool
        and isinstance(expected, str)
        and (not expected or re.fullmatch(r"[0-9a-f]{64}", expected)),
        CHANGED,
    )
    payload = [run, origin, execute, expected, include_native, attached]
    try:
        result = subprocess.run(
            [sys.executable, "-X", "utf8", str(Path(__file__).resolve())],
            cwd=b.BASE,
            input=json.dumps(payload).encode(),
            capture_output=True,
            timeout=45,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        ensure(result.returncode == 0, WAIT_HINT)
        reply = json.loads(result.stdout)
        if "error" in reply:
            raise ValueError(
                reply["error"]
                if reply["error"] in (NO_BOOK, CHANGED, SOURCE_ERROR, xls.MISMATCH, xls.SHAPE)
                else WAIT_HINT
            )
        ensure(reply["state"] == ("exported" if execute else "preview"), WAIT_HINT)
        return reply
    except (subprocess.TimeoutExpired, OSError, KeyError, TypeError, json.JSONDecodeError) as exc:
        raise ValueError(WAIT_HINT) from exc


def automatic(out, run):
    """One opt-in at BPV full calculation. Word has already been verified and written."""
    try:
        result = bounded(run, execute=True, attached=True)
        link = dict(state="exported", run=run, export_id=result["export_id"], sha256=result["sha256"])
    except Exception:
        link = dict(state="unconfirmed", run=run)
    try:
        b.save(out / "pv_workbook.json", link)
    except OSError:
        # A valid Word must never be downgraded by an optional workbook capture.
        pass


def linked(record):
    run = b.valid(record["run"])
    folder = b.BASE / "studies" / run
    file = folder / "pv_workbook.json"
    unclear = dict(state="unconfirmed", export_verified=False, reason=WAIT_HINT)
    if not file.exists():
        if 0 <= time.time() - record["ended"] < 55:
            return dict(state="working", export_verified=False)
        return unclear
    try:
        link = lm.decode(lm.read_bytes(file, folder, 3000))
        if link.get("run") != run or link.get("state") != "exported":
            return unclear
        rid = b.valid(link["export_id"])
        out = b.BASE / "exports" / rid
        rec = lm.decode(lm.read_bytes(out / "bpv_excel.json", out, 100_000))
        book = lm.plain(out / "BPV.xls", out)
        if (
            rec["format"] != RECEIPT
            or rec["export_id"] != rid
            or rec["report_run"] != run
            or rec["source"]["word_sha256"] != record["report"]["sha256"]
            or rec["source"]["native"].get("project.xml") != record["pv_sources"]["project.xml"]
            or rec["export_verified"] is not True
            or book.stat().st_size != rec["bytes"]
            or not 0 < rec["bytes"] <= xls.MAX_BYTES
            or rec["sha256"] != link["sha256"]
            or lm.digest(book) != rec["sha256"]
        ):
            return unclear
        return dict(
            state="exported",
            export_id=rid,
            export_verified=True,
            file=str(book),
            sha256=rec["sha256"],
            metrics=rec["metrics"],
        )
    except (KeyError, TypeError, OSError, ValueError, AttributeError):
        return unclear


def main():
    import sys

    try:
        run, origin, execute, expected, include_native, attached = json.load(sys.stdin)
        if attached:
            r = reports.read(run)
            ensure(
                execute is True
                and not origin
                and not expected
                and not include_native
                and r.get("pv_excel_requested") is True
                and r.get("state") == "exported"
                and 0 <= time.time() - r["ended"] < 45,
                CHANGED,
            )
            out = b.BASE / "studies" / b.valid(run)
            (out / "pv_book.once").touch(exist_ok=False)
            expected = export(run)["plan_sha256"]
        result = export(run, origin, execute, expected, include_native)
    except ValueError as error:
        result = {"error": str(error)}
    print(json.dumps(result, allow_nan=False))


if __name__ == "__main__":
    main()
