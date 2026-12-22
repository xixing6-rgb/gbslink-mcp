"""Receipt-bound export of plain text and grid positions from native Word reports."""

from __future__ import annotations

import csv
import re
import uuid
from hashlib import sha256
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unicodedata import category, normalize
from zipfile import ZipFile

import bridge as b
import handoff as h
import native_excel
from delivery_sources import Collector, safe_file
from report_source import word_source, xml_part
from verify_package import SHA, ensure
from word_grid import MAX_TABLES, parse

FORMAT = "GBSLink.word-table/1"
_FIELDS = (
    "表号",
    "表行数",
    "表列数",
    "行号",
    "列号",
    "合并起始行",
    "跨行",
    "跨列",
    "纵向续格",
    "含图形或特殊对象",
    "含域",
    "文本已加前缀",
    "正文文本",
)
_SIGNED = re.compile(r"[+-](?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?%?")
_MAX_CSV = 64 * 1024**2


def escape_cell(text):
    """Do not pass active spreadsheet expressions through a vendor project label."""
    probe = normalize("NFKC", text)
    start = 0
    while start < len(probe) and (probe[start].isspace() or category(probe[start]) in ("Cf", "Cc")):
        start += 1
    token = probe[start:]
    if (token.startswith(("=", "@", "+", "-")) and not _SIGNED.fullmatch(text)) or text.startswith(
        ("\t", "\n", "\r")
    ):
        return "'" + text, 1
    return text, 0


def _csv(tables, layout):
    stream = StringIO(newline="")
    out = csv.writer(stream, quoting=csv.QUOTE_ALL, lineterminator="\r\n")
    escaped = 0
    if layout == "cells":
        out.writerow(_FIELDS)
        for t in tables:
            for c in t.cells:
                text, changed = escape_cell(c.text)
                escaped += changed
                out.writerow(
                    (
                        t.number,
                        t.rows,
                        t.columns,
                        c.row,
                        c.col,
                        c.anchor_row,
                        c.height,
                        c.width,
                        int(c.continuation),
                        int(c.graphic),
                        int(c.field),
                        changed,
                        text,
                    )
                )
    else:
        for row in tables[0].matrix():
            values = []
            for raw in row:
                text, changed = escape_cell(raw)
                escaped += changed
                values.append(text)
            out.writerow(values)
    return stream.getvalue().encode("utf-8-sig"), escaped


def _selection(numbers, layout, preview_rows):
    ensure(layout in ("cells", "grid"), "layout 只接受 cells 或 grid")
    ensure(type(preview_rows) is int and 0 <= preview_rows <= 5, "preview_rows 应为 0 至 5")
    if numbers is not None:
        ensure(
            isinstance(numbers, list)
            and 1 <= len(numbers) <= MAX_TABLES
            and all(type(i) is int and 1 <= i <= MAX_TABLES for i in numbers)
            and len(set(numbers)) == len(numbers),
            "正文表号必须是非空且不重复的正整数列表",
        )
    if preview_rows:
        ensure(numbers and len(numbers) <= 5, "预览文本请指定 1 至 5 个正文表号")


def _sample(tables, count):
    # Returned only on explicit request. Do not write project text to receipts.
    sample = []
    for t in tables:
        rows = t.matrix(count)
        clipped = t.columns > 24 or any(len(value) > 80 for row in rows for value in row[:24])
        sample.append(
            {
                "number": t.number,
                "values": [[value[:80] for value in row[:24]] for row in rows],
                "clipped": clipped,
                "more_rows": t.rows > count,
            }
        )
    return sample


def _build(run, numbers, layout, expected_word_sha256, preview_rows=0):
    _selection(numbers, layout, preview_rows)
    pins = Collector()
    module, origin, docx, _ = word_source(run, pins)
    digest = pins.pins[docx]
    ensure(
        isinstance(expected_word_sha256, str)
        and (
            not expected_word_sha256 or SHA.fullmatch(expected_word_sha256) and expected_word_sha256 == digest
        ),
        "源文稿与指定摘要不符",
    )
    native_excel.office_zip(docx)
    with ZipFile(docx) as package:
        total, tables = parse(xml_part(package, "word/document.xml", 48_000_000), numbers)
    output = {}
    files = []
    size = 0
    if tables:
        groups = [tables] if layout == "cells" else [[t] for t in tables]
        for group in groups:
            data, escapes = _csv(group, layout)
            size += len(data)
            ensure(size <= _MAX_CSV, "正文表格导出超过限制，请分批选择")
            number = group[0].number if layout == "grid" else None
            name = f"{module}-table-{number:03d}.csv" if number else f"{module}-cells.csv"
            output[name] = data
            files.append(
                {
                    "file": name,
                    "number": number,
                    "bytes": len(data),
                    "sha256": sha256(data).hexdigest(),
                    "escaped": escapes,
                }
            )
    stats = [t.stats() for t in tables]
    result = {
        "format": FORMAT,
        "module": module,
        "source_run": run,
        "origin": origin,
        "word_sha256": digest,
        "layout": layout,
        "numbers": sorted(numbers) if numbers is not None else None,
        "body_tables": total,
        "count": len(tables),
        "rows": sum(t.rows for t in tables),
        "cells": sum(len(t.cells) for t in tables),
        "continued_with_text": sum(t["continued_with_text"] for t in stats),
        "tables": stats,
        "files": files,
        "simulation_verified": False,
        "note": (
            "按 Word 正文顺序取表，行列从 1 开始。cells 保留续格及位置，grid 只填左上格。"
            "只提取文字，不计算域，不读取图片数值。可能包含项目资料，请按文本导入并核对原表和单位。"
        ),
    }
    pins.recheck()
    return result, output, pins, tables


def export(run, numbers=None, layout="cells", expected_word_sha256="", preview_rows=0, execute=False):
    ensure(not (execute and preview_rows), "正文文本仅支持预览，导出时请将 preview_rows 设为 0")
    result, output, pins, tables = _build(run, numbers, layout, expected_word_sha256, preview_rows)
    if not execute:
        return dict(result, state="preview", sample=_sample(tables, preview_rows) if preview_rows else [])
    ensure(output, "正文没有可导出的表格")
    root = b.BASE / "exports"
    ensure(root.resolve() == root, "导出根目录异常")
    root.mkdir(exist_ok=True)
    target = root / uuid.uuid4().hex
    with TemporaryDirectory(dir=root) as tmp:
        stage = Path(tmp) / "tables"
        stage.mkdir()
        for item in result["files"]:
            path = stage / item["file"]
            path.write_bytes(output[item["file"]])
            ensure(h.digest(path) == item["sha256"], "表格保存后复核失败")
        result.update(export_id=target.name, state="exported")
        b.save(stage / "tables.json", result)
        pins.recheck()
        ensure(not target.exists() and target.resolve() == target, "输出目录已被占用")
        stage.rename(target)
    return dict(result, folder=str(target))


def collect_tables(collector, run, file):
    """Regenerate selected CSVs in memory, then check the receipt and exact file bytes."""
    row = collector.read(file)
    ensure(row.get("export_id") == run and row.get("state") == "exported", "表格回执未确认")
    expected, _, pins, tables = _build(row["source_run"], row["numbers"], row["layout"], row["word_sha256"])
    ensure(
        expected["count"] and row == dict(expected, export_id=run, state="exported"),
        "表格与源文稿或导出回执不符",
    )
    for path, digest in pins.pins.items():
        collector.pin(path, digest)
    mode = "单元格明细，含合并坐标" if row["layout"] == "cells" else "逐表网格，合并区域仅保留左上格"
    origin = "原生报告任务" if row["origin"] == "report" else "既有 Word"
    label = f"{origin} · {row['count']} 张表，{row['rows']} 行。{mode}。按文本导入后核对原文。"
    if row["continued_with_text"]:
        label += f" 另有 {row['continued_with_text']} 个纵向续格含文字，请复核。"
    collector.start(run, row["module"], "报告表格", label, file)
    if collector.inline_tables is not None:
        from table_view import render_tables

        # Render only after the source and the generated records agree.
        # Raw values stay out of the manifest, history and MCP preview.
        html = render_tables(tables, collector.table_budget)
        collector.table_budget -= len(html.encode("utf8"))
        collector.inline_tables[run] = html
    collector.entry.update(
        word_sha256=row["word_sha256"],
        source_run=row["source_run"],
        layout=row["layout"],
        table_count=row["count"],
    )
    for item in expected["files"]:
        path = safe_file(file.parent / item["file"], file.parent)
        title = f"表 {item['number']:02d}" if item["number"] else f"{row['cells']:,} 个单元格"
        meta = collector.add(path, item["sha256"], title, file.parent)
        meta.update(table_number=item["number"], prefixed_cells=item["escaped"])
