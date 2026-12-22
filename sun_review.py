"""Cross-check SUN's three existing model-space tables and the exported Word, with optional drawings."""

from __future__ import annotations

import csv
import hashlib
import io
import re
import uuid
from pathlib import Path
from tempfile import TemporaryDirectory

import bridge as b
import handoff as h
import sun_tables as data
from sun_tables import require

REQUIRES = "需要由日照读表组件完成并核验三张原表的本机 Word 任务号"
MISMATCH = "日照图表、选表回执或原始报告与任务记录不符"
STEPS = ["sun-read", "report-send"] + [f"sun-{k}{end}" for k in data.ORDER for end in ("", "-accept")]


def review(rec):
    import native_report

    evidence = rec.get("report", {})
    require(
        rec.get("module") == "SUN"
        and rec.get("state") == "exported"
        and rec.get("export_verified") is True
        and rec.get("calculate") is False
        and rec.get("command") == "LJ_RZ_RZBG"
        and rec.get("cover_accepted") is True
        and evidence.get("sun_totals_checked") is True
        and evidence.get("sun_word")
        and rec.get("sun_snapshot")
        and rec.get("sun_insunits") in (0, 4)
        and re.fullmatch(r"[0-9a-f]{64}", str(rec.get("sun_plugin_sha256", ""))),
        REQUIRES,
    )
    path = h.case_path("SUN", rec["drawing"])
    folder = b.BASE / "studies" / b.valid(rec["run"])
    for key in STEPS:
        stage = folder / (key + ".once")
        require(stage.is_file() and stage.resolve() == stage, REQUIRES)
    word = Path(evidence["path"])
    require(
        word == folder / "SUN.docx"
        and word.resolve() == word
        and native_report.verify(word, "SUN")["sha256"] == evidence["sha256"],
        MISMATCH,
    )
    checked = data.confirm(path, rec, evidence.copy())
    report = evidence["sun_word"]
    require(checked["project"] == rec["sun_overview"]["project"], MISMATCH)
    source = data.table_path(path, rec)
    warnings = list(report["warnings"])
    for band in checked["bands"]:
        if band["review_percent"]:
            warnings.append(
                f"{band['label']}原表标为 {band['printed_percent']}%，按 {band['units']} 户除以 {checked['units']} 户复算为 {band['percent']:.2f}%，请核对。"
            )
    result = dict(
        **checked,
        module="SUN",
        state="sun_checked",
        report_run=rec["run"],
        word_sha256=evidence["sha256"],
        sources={"snapshot": checked["snapshot_sha256"], "trace": rec["sun_trace_sha256"]},
        drawing_sha256=rec["drawing_sha256"],
        simulation_verified=False,
        calculation_performed=False,
        word_tables=report["tables"],
        shade_links=report["shade_links"],
        warnings=warnings,
        note=data.NOTE + "分段时数取自 CAD 窗照分析表。不满足要求为后三档合计，未重复计入。",
    )
    return result, {"snapshot": source, "trace": source.with_suffix(".evt")}


def notice(result):
    return result["note"] + "".join(result["warnings"])


def source(run):
    import native_report

    rec = native_report.read(b.valid(run))
    require(rec.get("run") == run, REQUIRES)
    return review(rec)


def table(head, rows):
    buf = io.StringIO(newline="")
    writer = csv.writer(buf)
    writer.writerow(head)
    writer.writerows(rows)
    return buf.getvalue().encode("utf-8-sig")


def csv_content(result):
    totals = []
    links = []
    for key, r in result["buildings"].items():
        totals.append(
            [
                key,
                *[r[k] for k in ("floors", "per_floor", "units", "passed", "failed")],
                f"{data.percentage(r['passed'], r['units'], 2):.2f}",
                *r["bins"][:4],
                len(r["shaded_by"]),
            ]
        )
        links.extend([key, idx, name] for idx, name in enumerate(r["shaded_by"], 1))
    return {
        "sun_buildings.csv": table(
            [
                "楼号",
                "层数",
                "每层户数",
                "总户数",
                "原表达标户数",
                "原表未达标户数",
                "复算达标率_pct",
                *data.BANDS[:4],
                "遮挡物数量",
            ],
            totals,
        ),
        "sun_hours.csv": table(
            ["时数或合计", "计数层次", "户数", "原表占比_pct", "复算占比_pct", "原表整数比例需核对"],
            [
                [
                    r["label"],
                    "后三档合计" if i == 4 else "分档",
                    r["units"],
                    r["printed_percent"],
                    f"{r['percent']:.2f}",
                    "是" if r["review_percent"] else "否",
                ]
                for i, r in enumerate(result["bands"])
            ],
        ),
        "sun_shading.csv": table(["被遮挡建筑", "原表列出顺序", "遮挡物建筑"], links),
    }


def table_content(result, paths):
    src = paths["snapshot"]
    require(src.resolve() == src and 0 < src.stat().st_size <= data.LIMIT, MISMATCH)
    payload = src.read_bytes()
    require(hashlib.sha256(payload).hexdigest() == result["sources"]["snapshot"], MISMATCH)
    sheets = data.decode(payload)
    rows = []
    for i, key in enumerate(data.ORDER):
        sheet = sheets[key]
        for j, t in enumerate(sheet["text"], 1):
            escaped = data.compact(t).startswith(("=", "+", "-", "@"))
            rows.append(
                (data.NAMES[i], "0x" + sheet["handle"], j, int(escaped), ("'" if escaped else "") + t)
            )
    return table(["原表", "图内句柄", "文字顺序", "加保护前缀", "文字内容"], rows)


def analysis(report_run, export_csv=False, export_board=False, include_table_details=False):
    result, paths = source(report_run)
    if not (export_csv or export_board or include_table_details):
        return result
    root = b.BASE / "exports"
    require(root.resolve() == root, "日照导出目录异常")
    root.mkdir(exist_ok=True)
    dest = root / uuid.uuid4().hex
    with TemporaryDirectory(dir=root) as folder:
        stage = Path(folder) / "sunlight"
        stage.mkdir()
        files = []
        if export_csv:
            for name, value in csv_content(result).items():
                (stage / name).write_bytes(value)
                files.append(stage / name)
        if export_board:
            from sun_report_board import render

            files.extend(render(stage, result))
        if include_table_details:
            detail = stage / "sun_text.csv"
            detail.write_bytes(table_content(result, paths))
            files.append(detail)
        require(source(report_run) == (result, paths), MISMATCH)
        result.update(
            export_id=dest.name,
            summary=str(dest / "summary.json"),
            include_table_details=include_table_details,
            export_csv=export_csv,
            export_board=export_board,
            outputs=[{"file": str(dest / x.name), "sha256": h.digest(x)} for x in files],
        )
        b.save(stage / "summary.json", result)
        stage.rename(dest)
    return result


def collect(collector, rec, run, file):
    """Re-read all sources and regenerate the numeric derivatives, even when receipts are edited."""
    origin = collector.original(b.valid(rec["report_run"]), "SUN")
    result, paths = review(origin)
    folder = file.parent
    require(all(v == rec.get(k) for k, v in result.items()), MISMATCH)
    actual = {Path(v["file"]).name for v in rec["outputs"]}
    expected = {}
    if rec.get("include_table_details") is True:
        expected["sun_text.csv"] = hashlib.sha256(table_content(result, paths)).hexdigest()
    if rec.get("export_csv") is True:
        expected.update(
            {name: hashlib.sha256(value).hexdigest() for name, value in csv_content(result).items()}
        )
    if rec.get("export_board") is True:
        from sun_report_board import render

        with TemporaryDirectory() as tmp:
            expected.update({p.name: h.digest(p) for p in render(Path(tmp), result)})
    require(actual == set(expected) and len(rec["outputs"]) == len(expected), MISMATCH)
    for name, digest in expected.items():
        collector.pin(folder / name, digest)
    collector.start(run, "SUN", "日照原表复核", notice(result), file)
    collector.entry.update(source_run=rec["report_run"], word_sha256=result["word_sha256"])
