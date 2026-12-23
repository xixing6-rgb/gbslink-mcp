"""Local, read-only task discovery. A listing is not proof that a file is deliverable."""

from __future__ import annotations

import json
import re
import time
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path

import bridge as b
import handoff as h
from native_tasks import worker_state

_LAYOUT = {
    "jobs": {"state.json":"daylight","wind.json":"project_wind"},
    "studies": {
        "report.json": "report",
        "parameters.json": "parameters",
        "wind-batch.json": "wind_batch",
        "artifacts.json": "artifact",
        "run.json": "workflow",
    },
    "exports": {
        "pdf.json": "pdf",
        "images.json": "images",
        "tables.json": "tables",
        "summary.json": "chart",
        "result.json": "chart",
        "delivery.json": "delivery",
        "daylight.json": "chart",
        "prism.json": "chart",
        "dxf.json": "dxf",
        "bpv_excel.json": "pv_excel",
    },
}
_KINDS = {"all", "cad"} | {kind for mapping in _LAYOUT.values() for kind in mapping.values()}
_VIEWS = {"all", "attention", "active", "candidate"}
_ACTIVE = {
    "queued",
    "working",
    "dispatching",
    "starting",
    "dispatched",
    "started",
    "waiting_files",
    "waiting_document",
    "running",
    "waiting_command",
    "connecting",
    "waiting_session",
    "waiting_export",
    "rendering",
    "converting",
    "calculating",
}
_DONE = {
    "rendered",
    "read",
    "restored",
    "reopened_match",
    "inputs_verified",
    "verified",
    "exported",
    "rechecked",
    "hourly_checked",
    "carbon_checked",
    "noise_checked",
    "sun_checked",
    "sponge_checked",
    "files_captured",
    "pong",
    "command_ended",
    "created",
    "done",
    "group_selected",
    "repeated_grids",
    "recorded",
    "cancelled",
    "stopped",
    "tested",
    "no_change",
    "connected",
    "single_grid",
    "figures_ready",
}
_STATES = (
    _ACTIVE
    | _DONE
    | {
        "blocked",
        "error",
        "worker_unconfirmed",
        "timeout_unconfirmed",
        "busy",
        "worker_interrupted",
        "solver_unconfirmed",
        "diagnostic",
        "failed",
        "missing",
        "expired",
        "export_failed",
        "unconfirmed",
        "timeout_unconfirmed",
        "unknown_command",
        "invalid_receipt",
        "rejected",
        "disconnected",
        "submitted_unverified",
        "changed",
        "partial",
        "warning",
        "error",
        "command_blocked",
        "reopened_mismatch",
        "pending_change",
        "accepted_pending_reopen",
        "restore_conflict",
        "verification_failed",
        "no_new_artifact",
        "no_report",
        "cad_in_use",
        "connection_blocked",
        "waiting_login",
        "license_missing",
        "license_review",
        "license_disconnected",
        "license_unavailable",
        "pending",
        "timeout",
        "stale",
        "unknown",
        "incomplete",
    }
)
_LOOKUP = {
    "daylight": ("project_daylight_status","job_id"),
    "project_wind": ("project_wind_status","job_id"),
    "dxf": ("native_dxf_status","run"),
    "wind_batch": ("native_wind_batch_status", "run"),
    "report": ("native_report_status", "run"),
    "artifact": ("native_artifact_status", "run"),
    "workflow": ("workflow_status", "run"),
    "cad": ("job_status", "job_id"),
    "delivery": ("native_delivery_check", "run"),
}
_ID = re.compile("[0-9a-f]{32}")
_HASH = re.compile("[0-9a-f]{64}")
_MAX_RECORDS = 4096
_MAX_FILE = 2_000_000
_MAX_BYTES = 64_000_000
_ERRORS = (
    TypeError,
    ValueError,
    KeyError,
    OSError,
    OverflowError,
    RecursionError,
    RuntimeError,
    AttributeError,
)


def _guard(condition):
    if not condition:
        raise ValueError("任务记录不一致")


class _BudgetExceeded(Exception):
    pass


class _Reader:
    def __init__(self):
        self.remaining = _MAX_BYTES

    def read(self, path, text=False):
        _guard(path.is_relative_to(b.BASE) and path.resolve() == path and path.is_file())
        maximum = 2048 if text else _MAX_FILE
        _guard(0 < path.stat().st_size <= maximum)
        with path.open("rb") as stream:
            data = stream.read(maximum + 1)
        self.remaining -= len(data)
        if self.remaining < 0:
            raise _BudgetExceeded
        _guard(0 < len(data) <= maximum)
        if text:
            return data.decode("utf-8-sig")
        rec = json.loads(data.decode("utf-8-sig"))
        _guard(isinstance(rec, dict))
        return rec


def _files():
    for base in (*_LAYOUT, "exchange"):
        root = b.BASE / base
        if not root.exists():
            continue
        if root.resolve() != root or not root.is_dir():
            raise ValueError("本机任务目录异常")
        for folder in root.iterdir():
            if base == "exchange":
                if folder.suffix == ".json" and _ID.fullmatch(folder.stem):
                    yield folder.stem, "cad", folder
            elif _ID.fullmatch(folder.name) and folder.resolve() == folder and folder.is_dir():
                for filename, kind in _LAYOUT[base].items():
                    path = folder / filename
                    if path.is_file():
                        yield folder.name, kind, path


def _state_cad(reader, path, rec):
    ack = path.with_suffix(".ack")
    age = time.time() - rec["submitted"]
    if not ack.is_file():
        return "queued" if age < 45 else "expired"
    parts = reader.read(ack, text=True).rstrip("\r\n").split("\t")
    if not b.receipt_valid(parts, rec):
        return "invalid_receipt"
    if parts[0] in _ACTIVE and age > 600:
        return "timeout_unconfirmed"
    return parts[0]


def _chart(rec, path):
    if path.name=="prism.json":
        _guard(rec.get("module")=="VENT" and rec["mode"]=="offline_project_wind"
               and rec["native_verified"] is False and type(rec["accepted"]) is bool
               and rec["state"]=="rendered" and 1 <= len(rec["sources"]) <= 2)
        return "VENT","project_wind_board",rec["sources"][0]["job"]
    if path.name=="daylight.json":
        _guard(rec.get("module")=="DALI" and rec["mode"]=="offline_daylight" and rec["native_verified"] is False
               and rec["state"]=="rendered" and 1 <= len(rec["sources"]) <= 2)
        return "DALI","daylight_board",rec["sources"][0]["job"]
    if rec.get("module") == "SUN" and rec.get("state") == "sun_checked":
        return "SUN", "sun_tables", rec["report_run"]
    if rec.get("module") == "SPON" and rec.get("state") == "sponge_checked":
        return "SPON", "sponge_tables", rec["report_run"]
    if rec.get("module") == "SEDU" and rec.get("state") == "noise_checked":
        return "SEDU", "noise", rec["report_run"]
    if rec.get("module") == "CEEB" and rec.get("state") == "carbon_checked":
        return "CEEB", "carbon", rec["report_run"]
    if path.name == "result.json" and "total_labels" in rec:
        return "SUN", "sun_labels", ""
    if rec.get("module") == "BECH" and rec.get("hourly_verified") is True:
        return "BECH", "annual_load", rec.get("report_run", "")
    if "capacity_kwp" in rec and rec.get("hourly_verified") is True:
        return "BPV", "pv_yield", rec.get("report_run", "")
    if "recoveries" in rec and "convergence_declarations" in rec:
        return "VENT", "wind", rec["run"]
    raise ValueError("未知图表类型")


def _candidate(kind, rec, state, subtype):
    if kind == "pv_excel":
        return state == "exported" and rec.get("export_verified") is True
    if kind=="dxf":
        return state=="reopened_match" and rec.get("export_verified") is True and rec.get("cad_reopened") is True
    if kind in ("report", "pdf"):
        return rec.get("export_verified") is True and (
            state == "exported" or (state == "rechecked" and kind == "pdf")
        )
    if kind == "images":
        return state == "exported" and bool(rec.get("images"))
    if kind == "tables":
        return state == "exported" and bool(rec.get("files")) and bool(rec.get("tables"))
    if kind == "artifact":
        return state == "files_captured" and bool(rec.get("changed"))
    if kind == "cad":
        return subtype in b.CAD_EXPORTS and state == "command_ended"
    if kind == "chart":
        if subtype in ("daylight_board","project_wind_board"):
            return state=="rendered" and bool(rec.get("files"))
        if subtype == "wind" and rec.get("complete") is not True:
            return False
        return state in _DONE and any(rec.get(k) for k in ("outputs", "board", "exports"))
    return False


def _incomplete(kind, subtype, rec, path):
    if kind == "report" and rec.get("module") == "CEEB":
        if rec.get("report", {}).get("carbon_totals", {}).get("review_reference"):
            return "carbon_reference_not_positive"
    if kind == "chart":
        if subtype=="project_wind_board":
            return "" if "wind_audit.csv" in rec["files"] else "wind_audit_missing"
        if subtype=="daylight_board":
            return "" if "light_sensors.csv" in rec["files"] else "light_sensors_missing"
        if Path(rec.get("summary", "")) != path:
            return "chart_path_missing"
        if subtype == "wind" and type(rec.get("iteration_cap")) is not int:
            return "iteration_cap_missing"
    if kind == "pdf":
        pages = rec.get("report", {}).get("pages")
        if type(pages) is not int or pages < 1:
            return "pdf_pages_missing"
        if rec.get("module") == "SEDU" and (
            not isinstance(rec.get("layout_adjustment"), dict)
            or (rec["layout_adjustment"] and not rec.get("figure_check"))
        ):
            return "verify_sedu_layout"
    return ""


def _load(reader, rid, kind, path):
    rec = reader.read(path)
    m = rec.get("module", "")
    state = rec.get("state", "unknown")
    source = ""
    stamp = path.stat().st_mtime_ns
    subtype = ""
    if kind in ("report", "parameters", "artifact", "pdf", "delivery", "workflow"):
        legacy = kind == "parameters" and "run" not in rec and Path(rec.get("record", "")) == path
        _guard(legacy or rec.get("run") == rid)
    if kind=="dxf":
        _guard(rec["run"]==rid and rec["kind"]=="dxf_compat" and rec["to_version"]=="AC1024")
        if state == "dispatching" and time.time() - rec.get("epoch", stamp / 1e9) > 90:
            state = "unconfirmed"
        source=rec["job_id"]
        subtype="dxf_compat"
    elif kind == "project_wind":
        from wind_prism_job import status as wind_status
        _guard(m=="VENT" and rec.get("job")==rid and rec.get("native_verified") is False)
        state=wind_status(rid,verify=False)["state"]
        subtype="offline_project_wind"
    elif kind == "daylight":
        from light_study import ROLE,status
        if rec.get("kind")!=ROLE:
            return None
        _guard(m=="DALI" and rec.get("job")==rid and rec.get("native_verified") is False)
        state=status(rid,verify=False)["state"]
        subtype="offline_daylight"
    elif kind == "wind_batch":
        from wind_batch import check

        _guard(rec.get("run") == rid and m == "VENT")
        check(rec)
        state = worker_state(rec)["state"]
        source = rec["parameter_run"]
        subtype = "wind_recovery"
    elif kind in ("report", "artifact"):
        state = worker_state(rec)["state"]
        if kind == "report":
            subtype = rec.get("format", "word")
            _guard(subtype in ("word", "excel"))
    elif kind == "workflow":
        if rec.get("mode") != "cad":
            return None
        state = worker_state(rec, active=state in _ACTIVE or state == "waiting_login")["state"]
        plan = reader.read(path.with_name("plan.json"))
        _guard(plan.get("mode") == "cad")
        rec = plan
        m = rec["module"]
    elif kind == "parameters":
        subtype = rec.get("mode")
        _guard(subtype in ("read", "test", "apply", "roundtrip", "submit"))
    elif kind == "cad":
        code = rec["code"]
        subtype = code if code in (*b.CAD_EXPORTS, "PING", "GBSSUNCSV") else "menu"
        state = _state_cad(reader, path, rec)
        if path.with_suffix(".ack").exists():
            stamp = max(stamp, path.with_suffix(".ack").stat().st_mtime_ns)
    elif kind == "chart":
        m, subtype, source = _chart(rec, path)
        _guard(rec.get("export_id", rid) == rid)
        if "state" not in rec:
            state = "recorded" if rec.get("complete", True) is True else "incomplete"
        if subtype == "sun_labels" and not rec.get("outputs"):
            state = "incomplete"
    elif kind == "pv_excel":
        _guard(m == "BPV" and rec["export_id"] == rid and rec["format"] == "GBSLink.bpv-xls/1")
        _guard(_HASH.fullmatch(rec["sha256"]) and rec["report_run"])
        source = rec["report_run"]
        subtype = "bpv_xls"
    elif kind == "images":
        _guard(rec["export_id"] == rid)
        source = rec["source_run"]
        subtype = "word_media"
    elif kind == "tables":
        _guard(rec["export_id"] == rid and rec["format"] == "GBSLink.word-table/1")
        _guard(rec["layout"] in ("cells", "grid") and _HASH.fullmatch(rec["word_sha256"]))
        source = rec["source_run"]
        _guard(bool(source))
        subtype = "word_" + rec["layout"]
    elif kind == "pdf":
        late = path.with_name("pdf-recheck.json")
        if late.exists():
            checked = reader.read(late)
            _guard(
                checked.get("state") == "rechecked"
                and all(
                    rec[k] == checked[k]
                    for k in ("module", "drawing", "source", "source_sha256", "report_run", "run", "origin")
                )
            )
            stamp = max(stamp, late.stat().st_mtime_ns)
            rec = checked
            state = rec["state"]
        _guard(rec.get("origin") == "wps_conversion")
        source = rec["report_run"]
        subtype = "wps_report" if source else "wps_existing"
    elif kind == "delivery":
        _guard(rec.get("format") == "GBSLink.local-delivery/1")
        m = ""
    if kind != "delivery":
        _guard(isinstance(m, str) and m in b.CAT)
    _guard(isinstance(source, str) and (not source or (_ID.fullmatch(source) and source != rid)))
    _guard(isinstance(state, str))
    state = state if state in _STATES else "unknown"
    candidate = _candidate(kind, rec, state, subtype)
    issue = _incomplete(kind, subtype, rec, path) if candidate else ""
    row = {
        "id": rid,
        "kind": kind,
        "module": m,
        "subtype": subtype,
        "state": state,
        "delivery_candidate": candidate and not issue,
        "updated_utc": datetime.fromtimestamp(stamp / 1e9, UTC).isoformat(timespec="seconds"),
    }
    if source:
        row["source_id"] = source
    if subtype in ("daylight_board","offline_daylight","project_wind_board","offline_project_wind"):
        row["native_verified"]=False
        if subtype=="project_wind_board":
            row["accepted"]=rec["accepted"]
        if subtype in ("daylight_board","project_wind_board") and len(rec["sources"])==2:
            other=rec["sources"][1]["job"]
            _guard(_ID.fullmatch(other) and other not in (source,rid))
            row["comparison_id"]=other
        if subtype in ("offline_daylight","offline_project_wind") and rec.get("parent_job"):
            _guard(_ID.fullmatch(rec["parent_job"]) and rec["parent_job"]!=rid)
            row["resumed_from"]=rec["parent_job"]
    if issue:
        row["review"] = issue
    if kind in _LOOKUP:
        tool, key = _LOOKUP[kind]
        row.update(status_tool=tool, status_args={key: rid})
    if m == "VENT" and kind == "parameters" and subtype == "submit" and state == "inputs_verified":
        row.update(status_tool="native_wind_status", status_args={"run": rid})
    name = rec.get("dwg" if kind == "cad" else "drawing", "")
    sha = rec.get("drawing_sha256", rec.get("dwg_sha256", ""))
    _guard(isinstance(sha, str) and (not sha or _HASH.fullmatch(sha)))
    _guard(isinstance(name, str))
    dwg = Path(name) if name else None
    if dwg:
        _guard(
            m
            and dwg.is_absolute()
            and dwg.is_relative_to(b.CASES / m)
            and dwg.suffix.lower() == ".dwg"
            and all(part != ".." and ":" not in part for part in dwg.relative_to(b.CASES / m).parts)
        )
    return row, stamp, dwg, sha


def _binding(index, rid, visited=()):
    _guard(rid not in visited and len(visited) < 4)
    row, _, dwg, sha = index[rid]
    source = row.get("source_id")
    if source:
        parent = index[source][0]
        allowed = {
            "images": {"report", "pdf"},
            "tables": {"report", "pdf"},
            "pdf": {"report"},
            "wind_batch": {"parameters"},
            "dxf":{"cad"},
            "pv_excel":{"report"},
            "chart": {"parameters"} if row["subtype"] == "wind" else {"daylight_board":{"daylight"},"project_wind_board":{"project_wind"}}.get(row["subtype"],{"report"}),
        }
        _guard(parent["module"] == row["module"] and parent["kind"] in allowed[row["kind"]])
        if row["subtype"]=="project_wind_board":
            _guard(parent["state"]==("done" if row["accepted"] else "diagnostic"))
            if row.get("comparison_id"):
                check=index[row["comparison_id"]][0]
                _guard(row["accepted"] and check["kind"]=="project_wind" and check["state"]=="done")
        if row["subtype"]=="daylight_board":
            _guard(parent["state"]=="done")
            if row.get("comparison_id"):
                check=index[row["comparison_id"]][0]
                _guard(check["kind"]=="daylight" and check["state"]=="done")
        if row["kind"]=="dxf":
            _guard(parent["subtype"]=="GBSDXF" and parent["state"]=="command_ended")
        if row["kind"] == "wind_batch":
            _guard(parent["subtype"] == "submit" and parent["state"] == "inputs_verified")
        path, digest = _binding(index, source, visited + (rid,))
        _guard(not (dwg and path and dwg != path or sha and digest and sha != digest))
        dwg = dwg or path
        sha = sha or digest
    return dwg, sha


def _index():
    reader = _Reader()
    files = defaultdict(list)
    skipped = 0
    for count, (rid, kind, path) in enumerate(_files(), 1):
        if count > _MAX_RECORDS:
            raise _BudgetExceeded
        files[rid].append((kind, path))
    index = {}
    for rid, items in files.items():
        if len(items) != 1:
            skipped += 1
            continue
        try:
            item = _load(reader, rid, *items[0])
            if item:
                index[rid] = item
        except _ERRORS:
            skipped += 1
    return index, skipped


def search(module="", drawing="", kind="all", view="all", limit=20, offset=0, related=""):
    """List compact redacted metadata, newest receipt write first. No COM, UI or replay."""
    if kind not in _KINDS or view not in _VIEWS:
        raise ValueError("请使用已知的 kind 和 view")
    if (
        type(limit) is not int
        or not 1 <= limit <= 32
        or type(offset) is not int
        or not 0 <= offset <= _MAX_RECORDS
    ):
        raise ValueError("limit 为 1 至 32，offset 为非负分页位置")
    m = b.module(module) if module else ""
    if drawing and not m:
        raise ValueError("按工作副本筛选时请指定模块")
    if related:
        b.valid(related)
    path = h.case_path(m, drawing) if drawing else None
    target = h.digest(path) if path else ""
    try:
        index, skipped = _index()
    except _BudgetExceeded:
        raise ValueError("记录数量或体积超过索引上限，未返回不完整的列表") from None
    valid = {}
    for rid, (row, stamp, _, _) in index.items():
        try:
            dwg, sha = _binding(index, rid)
        except _ERRORS:
            skipped += 1
            continue
        valid[rid] = (row, stamp, dwg, sha)
    if related and related not in valid:
        raise ValueError("未找到可关联的任务号")

    def root(rid):
        while valid[rid][0].get("source_id"):
            rid = valid[rid][0]["source_id"]
        return rid

    results = []
    excluded = Counter()
    for rid, (row, stamp, dwg, sha) in valid.items():
        if (m and m != row["module"]) or (kind != "all" and row["kind"] != kind):
            continue
        if related and root(rid) != root(related) and row.get("comparison_id")!=related and valid[related][0].get("comparison_id")!=rid:
            continue
        state = row["state"]
        row["attention"] = "review" in row or (state not in _DONE and state not in _ACTIVE)
        if view == "attention" and not row["attention"] or view == "active" and state not in _ACTIVE:
            continue
        if view == "candidate" and not row["delivery_candidate"]:
            continue
        if path:
            if dwg != path:
                excluded["other_copy" if dwg else "no_path"] += 1
                continue
            if sha and sha != target:
                excluded["changed_copy"] += 1
                continue
        row["drawing_evidence"] = (
            ("path_and_hash" if sha else "path_only") if dwg else ("hash_only" if sha else "none")
        )
        results.append((stamp, rid, row))
    if path and h.digest(path) != target:
        raise ValueError("查询期间图纸发生变化，请重新核对")
    results.sort(reverse=True)
    page = [item for _, _, item in results[offset : offset + limit]]
    next_offset = offset + len(page) if offset + len(page) < len(results) else None
    return {
        "state": "listed",
        "dispatched": False,
        "simulation_verified": False,
        "total": len(results),
        "skipped": skipped,
        "excluded_by_drawing": dict(excluded),
        "drawing_checked": bool(path),
        "offset": offset,
        "next_offset": next_offset,
        "items": page,
        "note": "按本机回执修改时间倒序。状态只供定位，未重算或验收文件。指定 drawing 时，path_only 只匹配路径。候选编号请先用 native_delivery 预览。中断时先检查原任务，勿重复提交。",
    }
