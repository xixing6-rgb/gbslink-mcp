"""Export and revalidate data from one native SPON Word receipt, never an arbitrary document."""

from __future__ import annotations

import csv
import io
import uuid
from pathlib import Path
from tempfile import TemporaryDirectory

import bridge as b
import handoff as h
from sponge_data import MISMATCH, SOURCE, notice, require, review


def source(run):
    import native_report

    r = native_report.read(b.valid(run))
    require(r.get("run") == run, SOURCE)
    return review(r)


def table(head, rows):
    out = io.StringIO(newline="")
    writer = csv.writer(out)
    writer.writerow(head)
    for row in rows:
        writer.writerow(
            [
                "'" + x
                if isinstance(x, str) and x.lstrip().startswith(("=", "+", "-", "@", "＝", "＋", "－", "＠"))
                else x
                for x in row
            ]
        )
    return out.getvalue().encode("utf-8-sig")


def csv_content(data):
    tabs = data["tables"]
    rates = [
        [
            x["name"],
            "%",
            x["summary_target_pct"],
            x["detail_pct"],
            x["summary_pct"],
            x["delta_pp"],
            x["body_pct"],
            x["check_pct"],
            x["self_target_pct"],
            x["self_pct"],
            x["table"],
            tabs["summary"],
            tabs["final"],
        ]
        for x in data["indicators"]
    ]
    period = data["period"]
    rates.append(
        [
            "雨水管网设计暴雨重现期",
            "年",
            period["target_y"],
            None,
            period["design_y"],
            None,
            None,
            None,
            None,
            None,
            None,
            tabs["summary"],
            None,
        ]
    )
    areas = [
        [
            name,
            x["area_m2"],
            x["coefficient"],
            x["rain_mm"],
            x["target_pct"],
            x["required_m3"],
            x["storage_m3"],
            x["difference_m3"],
            x.get("control_table_m3"),
            x.get("rate_pct"),
            tabs["required"],
            tabs["facilities"],
        ]
        for name, x in [*enumerate(data["areas"], 1), ("整体", data["overall"])]
    ]
    areas[-1][9] = data["indicators"][0]["detail_pct"]
    children = [
        [
            x["zone"],
            x["type"],
            x["area_m2"],
            x["depth_m"],
            x["removal_pct"],
            x["storage_m3"],
            tabs["facilities"],
        ]
        for x in data["facilities"]
    ]
    return {
        "sponge_indicators.csv": table(
            [
                "指标",
                "单位",
                "上位规划",
                "计算表",
                "方案设计",
                "计算表减方案设计(百分点)",
                "正文",
                "按显示数复算",
                "自评目标",
                "自评完成",
                "计算表序号",
                "汇总表序号",
                "自评表序号",
            ],
            rates,
        ),
        "sponge_areas.csv": table(
            [
                "分区序号",
                "汇水面积(m²)",
                "综合雨量径流系数",
                "降雨量(mm)",
                "设计控制率(%)",
                "所需容积(m³)",
                "设施容积(m³)",
                "差额(m³)",
                "分区控制率表容积(m³)",
                "控制率(%)",
                "需量表序号",
                "设施表序号",
            ],
            areas,
        ),
        "sponge_facilities.csv": table(
            ["分区序号", "类型", "规模(m²)", "列示深度(m)", "SS去除率(%)", "列示调蓄容积(m³)", "设施表序号"],
            children,
        ),
    }


def outputs(folder, result, export_csv, export_board):
    files = []
    if export_csv:
        for name, value in csv_content(result).items():
            p = folder / name
            p.write_bytes(value)
            files.append(p)
    if export_board:
        from sponge_board import render

        files.extend(render(folder, result))
    return files


def analysis(report_run, export_csv=False, export_board=False):
    result = source(report_run)
    if not export_csv and not export_board:
        return result
    root = b.BASE / "exports"
    require(root.resolve() == root, MISMATCH)
    root.mkdir(exist_ok=True)
    dest = root / uuid.uuid4().hex
    with TemporaryDirectory(dir=root) as tmp:
        stage = Path(tmp) / "sponge"
        stage.mkdir()
        files = outputs(stage, result, export_csv, export_board)
        require(source(report_run) == result, MISMATCH)
        result.update(
            export_id=dest.name,
            summary=str(dest / "summary.json"),
            export_csv=export_csv,
            export_board=export_board,
            outputs=[{"file": str(dest / p.name), "sha256": h.digest(p)} for p in files],
        )
        b.save(stage / "summary.json", result)
        stage.rename(dest)
    return result


def collect(collector, rec, run, file):
    original = collector.original(b.valid(rec["report_run"]), "SPON")
    result = review(original)
    require(
        all(result[k] == rec.get(k) for k in result)
        and rec.get("export_id") == run
        and Path(rec["summary"]) == file
        and type(rec["export_csv"]) is bool
        and type(rec["export_board"]) is bool,
        MISMATCH,
    )
    with TemporaryDirectory() as tmp:
        expected = {
            p.name: h.digest(p) for p in outputs(Path(tmp), result, rec["export_csv"], rec["export_board"])
        }
    recorded = {Path(a["file"]).name: a["sha256"] for a in rec["outputs"]}
    require(expected and expected == recorded and len(rec["outputs"]) == len(expected), MISMATCH)
    for name, digest in expected.items():
        collector.pin(file.parent / name, digest)
    collector.start(run, "SPON", "海绵专篇复核", notice(result), file)
    collector.entry.update(source_run=rec["report_run"], word_sha256=result["word_sha256"])
