"""Review SEDU result XML and the original images, never treat a calculation as certification."""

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
import noise_data as data
from noise_data import check

REQUIRES = "需要本机 SEDU 联合计算、昼夜存图和 Word 全部完成的任务号"
MISMATCH = "声环境源文件、图纸或报告不再匹配"
ORIGINALS = {
    "points": "noise_points.xml",
    "day": "noise_day.bmp",
    "night": "noise_night.bmp",
    **{key: f"noise_{key}.wmf" for key in data.VECTORS},
}


def review(rec):
    evidence = rec.get("report", {})
    check(
        rec.get("module") == "SEDU"
        and rec.get("state") == "exported"
        and rec.get("export_verified") is True
        and rec.get("calculate") is True
        and rec.get("command") == "LJ_ZS_ZSBG"
        and rec.get("stages") == ["LJ_ZS_ZSJS", "LJ_ZS_ZSBG"]
        and evidence.get("noise_totals_checked") is True
        and evidence.get("noise_word")
        and isinstance(rec.get("noise_input"), dict)
        and re.fullmatch(r"[0-9a-f]{64}", str(rec["noise_input"].get("sha256", ""))),
        REQUIRES,
    )
    path = h.case_path("SEDU", rec["drawing"])
    from native_noise import check_stages
    from native_report import verify

    folder = b.BASE / "studies" / b.valid(rec["run"])
    word = Path(evidence["path"])
    check(
        word == folder / "SEDU.docx"
        and word.resolve() == word
        and verify(word, "SEDU")["sha256"] == evidence["sha256"],
        MISMATCH,
    )
    check_stages(folder, rec, path)
    sent = folder / "report-send.once"
    check(sent.is_file() and sent.resolve() == sent, REQUIRES)
    summary, groups = data.confirm_report(path, rec, evidence.copy())
    report = evidence["noise_word"]
    points = data.source_files(path)["points"].read_bytes()
    check(hashlib.sha256(points).hexdigest() == rec["noise_sources"]["points"], MISMATCH)
    facades = data.facade_groups(points, summary, groups)
    hashes = {**rec["noise_sources"], **{k: v["sha256"] for k, v in report["vectors"].items()}}
    result = dict(
        module="SEDU",
        state="noise_checked",
        report_run=rec["run"],
        word_sha256=evidence["sha256"],
        sources=hashes,
        input_sha256=rec["noise_input"]["sha256"],
        simulation_verified=False,
        noise_area_m2=rec["noise_area_m2"],
        display_points=rec["noise_display_points"],
        solver_seconds=rec["noise_solver_seconds"],
        grid_m=20,
        facade_spacing_m=3,
        facades=facades,
        height_m=1.5,
        **summary,
        **report,
        note="楼栋统计使用 1.5 米沿线点。场地网格单列。得分照录原文，未判断工程达标。",
    )
    return result, groups, {**data.source_files(path), **data.vector_files(path)}


def source(run):
    import native_report

    rec = native_report.read(b.valid(run))
    check(rec.get("run") == run, REQUIRES)
    return review(rec)


def table(head, rows):
    buf = io.StringIO(newline="")
    writer = csv.writer(buf)
    writer.writerow(head)
    writer.writerows(rows)
    return buf.getvalue().encode("utf-8-sig")


def csv_content(result, groups):
    names = {v["group"]: k for k, v in result["buildings"].items()}
    elevations = {i: k for k, v in result["facades"].items() for i in v["groups"]}

    def rows():
        for tag in data.KINDS:
            for group, series in enumerate(groups[tag], 1):
                building = (
                    names[group]
                    if tag == data.LINE
                    else elevations.get(group, "")
                    if tag == data.FACE
                    else ""
                )
                for i, (x, y, z, d, n) in enumerate(series, 1):
                    yield (tag, group, i, building, x, y, z, d, n)

    summary = []
    for name, v in sorted(result["buildings"].items()):
        w = result["reported_buildings"][name]
        summary.append(
            (
                name,
                v["height_m"],
                v["group"],
                v["points"],
                v["day"],
                v["night"],
                w["day"],
                w["night"],
                w["score"],
            )
        )
    return {
        "noise_grid.csv": table(
            ["点类型", "组号", "组内序号", "参评楼", "X_m", "Y_m", "Z_m", "昼间_dBA", "夜间_dBA"], rows()
        ),
        "noise_buildings.csv": table(
            [
                "建筑名称",
                "高度_m",
                "沿线组号",
                "沿线点数",
                "昼间沿线最大值_dBA",
                "夜间沿线最大值_dBA",
                "原报告昼间_dBA",
                "原报告夜间_dBA",
                "原报告得分",
            ],
            summary,
        ),
    }


def analysis(report_run, export_csv=False, export_board=False, include_native_data=False):
    result, groups, paths = source(report_run)
    if not (export_csv or export_board or include_native_data):
        return result
    root = b.BASE / "exports"
    check(root.resolve() == root, "声环境导出目录异常")
    root.mkdir(exist_ok=True)
    dest = root / uuid.uuid4().hex
    with TemporaryDirectory(dir=root) as folder:
        stage = Path(folder) / "acoustics"
        stage.mkdir()
        files = []
        if export_csv:
            for name, value in csv_content(result, groups).items():
                (stage / name).write_bytes(value)
                files.append(stage / name)
        if export_board:
            from noise_board import render

            files.extend(render(stage, result, groups))
        if include_native_data:
            for key, name in ORIGINALS.items():
                src = paths[key]
                check(src.resolve() == src and 0 < src.stat().st_size <= 64_000_000, MISMATCH)
                payload = src.read_bytes()
                check(hashlib.sha256(payload).hexdigest() == result["sources"][key], MISMATCH)
                (stage / name).write_bytes(payload)
                files.append(stage / name)
        check(source(report_run) == (result, groups, paths), MISMATCH)
        result.update(
            export_id=dest.name,
            summary=str(dest / "summary.json"),
            include_native_data=include_native_data,
            export_csv=export_csv,
            export_board=export_board,
            outputs=[{"file": str(dest / x.name), "sha256": h.digest(x)} for x in files],
        )
        b.save(stage / "summary.json", result)
        stage.rename(dest)
    return result


def collect(collector, rec, run, file):
    """Re-read all sources and regenerate the numeric derivatives, even when receipts are edited."""
    origin = collector.original(b.valid(rec["report_run"]), "SEDU")
    result, groups, _ = review(origin)
    folder = file.parent
    check(all(v == rec.get(k) for k, v in result.items()), MISMATCH)
    actual = {Path(v["file"]).name for v in rec["outputs"]}
    expected = {}
    if rec.get("include_native_data") is True:
        expected.update({name: result["sources"][key] for key, name in ORIGINALS.items()})
    if rec.get("export_csv") is True:
        expected.update(
            {name: hashlib.sha256(value).hexdigest() for name, value in csv_content(result, groups).items()}
        )
    if rec.get("export_board") is True:
        from noise_board import render

        with TemporaryDirectory() as tmp:
            expected.update({p.name: h.digest(p) for p in render(Path(tmp), result, groups)})
    check(actual == set(expected) and len(rec["outputs"]) == len(expected), MISMATCH)
    for name, digest in expected.items():
        collector.pin(folder / name, digest)
    note = (
        f"已对照 {result['point_count']:,} 个原生计算点、{len(result['buildings'])} 栋建筑的沿线最大值和 Word。"
        "原生 BMP、WMF、XML 与 GBSLink 复核图、CSV 分列。场地网格峰值不参与楼栋沿线统计。"
    )
    collector.start(run, "SEDU", "场地噪声复核", note, file)
    collector.entry.update(source_run=rec["report_run"], word_sha256=result["word_sha256"])
