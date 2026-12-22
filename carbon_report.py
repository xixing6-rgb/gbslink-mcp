"""Read the CEEB 2025 public-building fast calculation side by side with its own Word tables."""

from __future__ import annotations

import csv
import hashlib
import io
import math
import re
import uuid
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory

from defusedxml import ElementTree as ET

import bridge as b
import carbon_data as data
import handoff as h
from report_content import _W, _cell, _plain, carbon

KEYS = ("design", "reference")
LIGHTING_HEADING = [
    "房间类型",
    "单位面积电耗(kWh/m2.a)",
    "房间数量",
    "房间合计面积(m2)",
    "合计电耗(kWh/a)",
    "碳排放因子(kgCO2/kWh)",
    "碳排放量(tCO2/a)",
]
FILE_NAMES = ("carbon_comparison.csv", "carbon_breakdown.csv", "carbon_lighting.csv")
VALUE = r"-?[0-9]{1,10}(?:\.[0-9]{1,8})?"


def only(items):
    if len(items) != 1:
        raise ValueError("碳排报告的分项、对照表或目标不唯一")
    return items[0]


def _tables(root):
    result = []
    count = 0
    for t in root.iter(_W + "tbl"):
        rows = []
        for r in t.findall(_W + "tr"):
            cells = r.findall(_W + "tc")
            count += len(cells)
            if count > 100_000:
                raise ValueError("碳排报告表格过大")
            rows.append([_cell(c) for c in cells])
        if rows:
            result.append(rows)
    return result


def _goal(summary, label):
    row = only([r for r in summary if r and r[0] == label])
    match = (
        re.fullmatch(rf"({VALUE})\(目标值:({VALUE})\)", row[1])
        if len(row) == 2
        else None
    )
    if not match:
        raise ValueError("碳排降幅或目标值格式不匹配")
    return float(match[1]), float(match[2])


def _close(actual, expected, tolerance):
    if (
        not math.isfinite(actual)
        or not math.isfinite(expected)
        or abs(actual - expected) > tolerance + 1e-7
    ):
        raise ValueError("碳排报告分项与原生计算数据不一致")


def _lighting(table, scenario):
    rooms = scenario["rooms"]
    if len(table) != len(rooms) + 2 or len(table[-1]) != 2 or table[-1][0] != "总计":
        raise ValueError("照明房间明细或合计不完整")
    seen = set()
    total = 0
    for r in table[1:-1]:
        if len(r) != len(LIGHTING_HEADING):
            raise ValueError("照明列数不符")
        name = only(
            [k for k in rooms if r[0] == _plain(k) or r[0].endswith("-" + _plain(k))]
        )
        room = rooms[name]
        if name in seen or r[2] != str(room["count"]):
            raise ValueError("照明房间重复或数量不符")
        seen.add(name)
        _close(data.number(r[1]), room["annual_kwh_m2"], 0.00501)
        _close(data.number(r[3]), room["area_m2"], 0.505)
        # Printed areas and rates in .nr are rounded, Word presents whole kWh.
        _close(data.number(r[4]), room["annual_kwh_m2"] * room["area_m2"], 0.6)
        total += data.number(r[-1])
    printed = data.number(table[-1][1])
    _close(total, printed, 0.0005 * (len(rooms) + 1))
    return printed


def _parts(tables, summary, pair, life):
    groups = [t for t in tables if t[0] == LIGHTING_HEADING]
    loads = [
        t
        for t in tables
        if t[0]
        and t[0][0] == "类别"
        and t[0][-1] == "碳排放量(tCO2/a)"
        and "负荷(kWh/a)" in t[0]
    ]
    if len(groups) != 2 or len(loads) != 4:
        raise ValueError("目前仅核对两组供冷、供暖与照明的快速计算报告")
    indexes = {}
    for name in ("供冷(Ec)", "供暖(Eh)", "照明"):
        r = only([r for r in summary if r and r[0] == name])
        if len(r) != 3:
            raise ValueError("碳排分项列数不符")
        indexes[name] = [data.number(v) for v in r[1:]]
    gas = only([r for r in summary if len(r) == 4 and r[1] == "供暖系统"])
    for i, text in enumerate(gas[2:]):
        if not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?(?:燃料:[^\d]{1,20})?", text):
            raise ValueError("供暖燃料分项格式不符")
        indexes["供暖(Eh)"][i] += data.number(text.split("燃料:")[0])
    parts = []
    for i, key in enumerate(KEYS):
        case = pair[key]
        annual = []
        for idx, label in enumerate(("供冷", "供暖")):
            tbl = loads[2 * i + idx]
            if (
                len(tbl) != 2
                or len(tbl[1]) != len(tbl[0])
                or not tbl[1]
                or tbl[1][0] != label
            ):
                raise ValueError("供冷供暖表不完整或顺序改变")
            annual.append(data.number(tbl[1][-1]))
        annual.append(_lighting(groups[i], case))
        # Allow the three independently rounded t/year entries to differ by half a unit each.
        _close(sum(annual), case["lifetime_tco2"] / life, 0.00151)
        for category, label, amount in zip(indexes, ("供冷", "供暖", "照明"), annual):
            intensity = indexes[category][i]
            tol = 0.01 if label == "供暖" else 0.005
            _close(
                amount * 1000 / case["area_m2"], intensity, tol + 0.5 / case["area_m2"]
            )
            parts.append(
                {
                    "scenario": key,
                    "category": label,
                    "tonnes_per_year": amount,
                    "kgco2_m2_a": intensity,
                }
            )
    return parts


def compare(root, pair, calculated):
    totals = carbon(root)["carbon_totals"]
    data.compare_totals(totals, calculated)
    tables = _tables(root)
    summary = only(
        [t for t in tables if t[0] and t[0][-1].startswith("参照建筑碳排放量")]
    )
    years = only(
        [
            row[1]
            for t in tables
            for row in t
            if len(row) == 2 and row[0] == "建筑寿命(年)"
        ]
    )
    if years != str(calculated["life_years"]):
        raise ValueError("碳排报告与结果页的建筑寿命不同")
    area = only(
        [
            row[1]
            for t in tables
            for row in t
            if len(row) == 2 and row[0] == "计算建筑面积(m2)"
        ]
    )
    area = re.fullmatch(r"地上([0-9.]+)地下([0-9.]+)", area)
    if not area:
        raise ValueError("碳排报告建筑面积格式不明确")
    _close(data.number(area[1]) + data.number(area[2]), calculated["area_m2"], 1)
    percent, target_pct = _goal(summary, "相对参照建筑降碳比例(%)")
    gap, target_int = _goal(summary, "相对参照建筑碳排放强度降低值kgCO2/(m2·a)")
    design, ref = (totals[k + "_kgco2_m2_a"] for k in KEYS)
    printed_basis = 100 * (1 - design / ref)
    basis = "printed_intensities"
    if abs(printed_basis - percent) > 0.005001:
        _close(calculated["reduction_percent"], percent, 0.005001)
        basis = "source_intensities"
    if abs(ref - design - gap) > 0.005001:
        _close(calculated["reduction_kgco2_m2_a"], gap, 0.005001)
    parts = _parts(tables, summary, pair, int(years))
    return {
        "word_percent": percent,
        "word_reduction_kgco2_m2_a": gap,
        "word_percent_basis": basis,
        "target_percent": target_pct,
        "target_reduction_kgco2_m2_a": target_int,
        "word_design_kgco2_m2_a": design,
        "word_reference_kgco2_m2_a": ref,
        "parts": parts,
        "lighting_types_checked": len(pair["design"]["rooms"]),
        "lighting_months_checked": 12,
        "word_details_checked": True,
    }


def source(run):
    import native_report

    rec = native_report.read(run)
    if rec.get("ceeb_book"):
        import carbon_books
        return carbon_books.source(run, rec)
    evidence = rec.get("report", {})
    if (
        rec.get("module") != "CEEB"
        or rec.get("state") != "exported"
        or not rec.get("export_verified")
        or not rec.get("calculate")
        or not evidence.get("carbon_totals_checked")
        or rec.get("command") != "LJ_TPBG"
        or rec.get("stages") != ["LJ_TPJS", "LJ_TPBG"]
    ):
        raise ValueError("需要 CEEB 联合计算且已核对设计与参照强度的报告任务")
    path = h.case_path("CEEB", rec["drawing"])
    pair = data.bound_pair(path, rec)
    calculated = rec["carbon_summary"]
    doc = Path(evidence["path"])
    if doc.name != "CEEB.docx":
        raise ValueError("原生碳排报告路径不匹配")
    verified = native_report.verify(doc, "CEEB")
    with zipfile.ZipFile(doc) as z:
        root = ET.fromstring(z.read("word/document.xml"), forbid_dtd=True)
    detail = compare(root, pair, calculated)
    if (
        h.digest(doc) != evidence["sha256"]
        or h.digest(path) != rec["drawing_sha256"]
        or data.read_pair(path, rec["carbon_started"]) != pair
    ):
        raise ValueError("碳排复核期间源文件发生变化")
    result = dict(
        module="CEEB",
        state="carbon_checked",
        report_run=run,
        simulation_verified=False,
        word_sha256=evidence["sha256"],
        drawing_sha256=rec["drawing_sha256"],
        sources=pair["sources"],
        native_conclusion=verified.get("native_conclusion", "见原文"),
        description="运行阶段的供冷、供暖与照明。目标取自本报告，完整性核对不构成合规判定。",
        **calculated,
        **detail,
    )
    return result, pair


def csv_content(result, pair):
    from report_tables import escape_cell

    def table(header, rows):
        f = io.StringIO(newline="")
        writer = csv.writer(f)
        writer.writerow(header)
        for row in rows:
            writer.writerow([escape_cell(str(value))[0] for value in row])
        return f.getvalue().encode("utf-8-sig")

    if result.get("ceeb_book"):
        import carbon_books
        return carbon_books.csv_content(result,table)

    totals = [
        ("设计强度", "design_kgco2_m2_a", "kgCO2/(m2·a)", ""),
        ("参照强度", "reference_kgco2_m2_a", "kgCO2/(m2·a)", ""),
        ("降碳比例", "reduction_percent", "%", result["target_percent"]),
        (
            "强度降低值",
            "reduction_kgco2_m2_a",
            "kgCO2/(m2·a)",
            result["target_reduction_kgco2_m2_a"],
        ),
    ]
    rows = [
        (
            label,
            result["word_" + key]
            if key != "reduction_percent"
            else result["word_percent"],
            round(result[key], 8),
            unit,
            target,
        )
        for label, key, unit, target in totals
    ]
    parts = [
        (v["scenario"], v["category"], v["tonnes_per_year"], v["kgco2_m2_a"])
        for v in result["parts"]
    ]
    lighting = [
        (
            key,
            name,
            item["count"],
            item["area_m2"],
            item["annual_kwh_m2"],
            *item["monthly_kwh_m2"],
        )
        for key in KEYS
        for name, item in pair[key]["rooms"].items()
    ]
    return {
        FILE_NAMES[0]: table(
            ["指标", "原生Word", "源数据复算", "单位", "报告目标"], rows
        ),
        FILE_NAMES[1]: table(["scenario", "分项", "tCO2/a", "kgCO2/(m2·a)"], parts),
        FILE_NAMES[2]: table(
            [
                "scenario",
                "房间类型",
                "数量",
                "面积_m2",
                "全年_kWh/m2",
                *(f"{m:02d}月_kWh/m2" for m in range(1, 13)),
            ],
            lighting,
        ),
    }


def native_files(pair):
    files = {}
    for name, sha in pair["sources"].items():
        raw = Path(name)
        which = "reference" if raw.stem.casefold().endswith("_ceeb_ref") else "design"
        files["carbon_" + which + raw.suffix.lower()] = (name, sha)
    if (len(files) != (2 if "project" in pair and "values" in pair else 4)
        or not {"carbon_design.esr","carbon_design.nr"}<=files.keys()):
        raise ValueError("碳排原始文件组不完整")
    return files


def analysis(
    report_run, export_csv=False, export_board=False, include_native_data=False
):
    result, pair = source(report_run)
    if not (export_csv or export_board or include_native_data):
        return result
    root = b.BASE / "exports"
    if root.resolve() != root:
        raise ValueError("碳排导出目录异常")
    root.mkdir(exist_ok=True)
    dest = root / uuid.uuid4().hex
    with TemporaryDirectory(dir=root) as tmp:
        stage = Path(tmp) / "carbon"
        stage.mkdir()
        files = []
        if export_csv:
            for name, content in csv_content(result, pair).items():
                (stage / name).write_bytes(content)
                files.append(stage / name)
        if export_board:
            if result.get("ceeb_book"):
                from carbon_home_board import render
            else:
                from carbon_board import render

            files.extend(render(stage, result, pair))
        if include_native_data:
            import native_report

            original = native_report.read(report_run)
            root_data = data.folder(h.case_path("CEEB", original["drawing"]))
            for dest_name, (name, digest) in native_files(pair).items():
                p = root_data / name
                if p.resolve() != p or not 0 < p.stat().st_size <= 2_000_000:
                    raise ValueError("碳排原始结果文件已变化")
                raw = p.read_bytes()
                if hashlib.sha256(raw).hexdigest() != digest:
                    raise ValueError("碳排原始结果文件已变化")
                (stage / dest_name).write_bytes(raw)
                files.append(stage / dest_name)
        if source(report_run) != (result, pair):
            raise ValueError("碳排复核期间源文件发生变化")
        result.update(
            export_id=dest.name,
            summary=str(dest / "summary.json"),
            include_native_data=include_native_data,
            export_csv=export_csv,
            export_board=export_board,
            outputs=[
                {"file": str(dest / f.name), "sha256": h.digest(f)} for f in files
            ],
        )
        b.save(stage / "summary.json", result)
        stage.rename(dest)
    return result
