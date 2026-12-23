"""Collect selected local GBSLink results. No command dispatch, directory-wide replay or client paths."""

from __future__ import annotations

from pathlib import Path
from dataclasses import dataclass
import hashlib
import json
import re

from defusedxml import ElementTree as ET

import artifact_tools as artifacts
import bridge as b
import handoff as h

from verify_package import ALLOWED, MAX_BYTES, MAX_INPUTS, MAX_ITEMS, SHA, ensure

MODULE = re.compile("[A-Z]{3,6}")
CHART_NAMES = {
    "SPON": r"sponge_(?:rates|storage)\.(?:svg|png)|sponge_(?:indicators|facilities|areas)\.csv",
    "SEDU": r"noise(?:_sections|_facades)?\.(?:svg|png)|noise_(?:grid|buildings)\.csv|noise_points\.xml|noise_(?:day|night)\.bmp|noise_(?:model|line_day|line_night)\.wmf",
    "CEEB": r"carbon(?:_(?:lifecycle|energy|renewable))\.(?:svg|png)|carbon\.(?:svg|png)|carbon_(?:comparison|breakdown|lighting|basis|lifecycle|energy|renewable)\.csv|carbon_(?:design|reference)\.(?:esr|nr)",
    "BECH": r"annual\.(?:svg|png)|(?:hourly|monthly)\.csv",
    "BPV": r"pv\.(?:svg|png)|pv_(?:hourly|monthly|word_months|word_years)\.csv",
    "VENT": r"wind_(?:speed|pressure|residuals|checks|delta|reference)(?:_limit_[0-9]{1,4})?\.(?:svg|png|csv)|section_[0-9]{10}[ASW]\.csv",
    "SUN": r"(?:sun_labels(?:_[0-9]{2})?|sun_hours|sun_shading)\.(?:svg|png)|(?:sun_(?:buildings|hours|shading|text)|labels|grid_[0-9]{2}|positions|counts)\.csv",
}
TITLES = {
    "sponge_rates": "五项海绵指标与原表差异",
    "sponge_storage": "分区调蓄与设施构成",
    "sponge_indicators": "目标、正文与两表指标",
    "sponge_facilities": "逐项设施及调蓄容积",
    "sponge_areas": "分区面积、雨量与容积",
    "noise": "昼夜场地噪声复核图",
    "sun_hours": "逐栋日照时数与户数复核",
    "sun_shading": "遮挡关系对照",
    "sun_buildings": "分栋户数明细",
    "sun_text": "原表文字与图内句柄",
    "noise_sections": "垂向剖面与建筑沿线图",
    "noise_facades": "逐栋立面声级分布",
    "noise_grid": "原生计算点坐标与昼夜值",
    "noise_buildings": "逐栋沿线极值与原报告取整",
    "noise_points": "原始声环境数据",
    "noise_day": "原生昼间彩图",
    "noise_night": "原生夜间彩图",
    "noise_model": "原生模型平面图",
    "noise_line_day": "原生昼间沿线声压图",
    "noise_line_night": "原生夜间沿线声压图",
    "carbon": "运行碳排放对比",
    "carbon_comparison": "设计与参照强度",
    "carbon_breakdown": "运行排放分项",
    "carbon_lighting": "照明逐月复核",
    "carbon_basis":"住宅指标与复核提示",
    "carbon_lifecycle":"全生命周期分项",
    "carbon_renewable":"可再生能源供需",
    "carbon_energy":"逐月负荷与电耗",
    "carbon_design": "设计建筑原生数据",
    "carbon_reference": "参照建筑原生数据",
    "annual": "全年冷热负荷",
    "hourly": "逐时负荷",
    "monthly": "逐月汇总",
    "pv": "首年光伏发电",
    "pv_hourly": "逐时发电",
    "pv_monthly": "逐月发电",
    "pv_word_months": "首年月表核对",
    "pv_word_years": "逐年发电核对",
    "wind_speed": "风速分布",
    "wind_pressure": "运动压力",
    "wind_residuals": "迭代残差",
    "wind_checks": "网格与求解核对",
    "wind_delta": "同网格风速差",
    "wind_reference": "末段残差与参考值",
    "sun_labels": "日照标注",
    "labels": "日照标注源表",
    "counts": "标记频数",
    "positions": "逐点对照",
    "electricity_hourly_generation": "光伏逐时原表",
    "economic_analysis": "经济效益参数",
    "project": "工程参数",
}
KINDS = {"office": "文稿", "image": "图片", "cad": "图纸", "pdf": "PDF", "data": "数据"}
RECEIPT_LIMIT = 16_000_000


def safe_file(path, root):
    if (
        not path.is_absolute()
        or not path.is_relative_to(root)
        or path.resolve() != path
        or any(":" in part or part in (".", "..") for part in path.relative_to(root).parts)
        or not path.is_file()
    ):
        raise ValueError("成果文件缺失或不在本任务允许的目录内")
    return path


def check_svg(path):
    # Only the static vocabulary used by the built-in, script-free board renderer.
    ensure(path.stat().st_size <= 16_000_000, "矢量图过大")
    raw = path.read_bytes()
    ensure(b"<?" not in raw and b"\x00" not in raw, "仅接收内置制图器生成的静态 SVG")
    root = ET.fromstring(raw, forbid_dtd=True)
    namespace = "{http://www.w3.org/2000/svg}"
    ensure(root.tag == namespace + "svg", "缺少 SVG 根元素")
    tags = {namespace + k for k in ("svg", "title", "rect", "circle", "text", "polyline", "path")}
    allowed = {
        "x",
        "y",
        "width",
        "height",
        "fill",
        "viewBox",
        "font-family",
        "font-weight",
        "font-size",
        "text-anchor",
        "points",
        "stroke",
        "stroke-width",
        "stroke-linecap",
        "stroke-linejoin",
        "cx",
        "cy",
        "r",
        "shape-rendering",
        "d",
        "fill-rule",
        "opacity",
    }
    for node in root.iter():
        ensure(node.tag in tags and not set(node.attrib) - allowed, "矢量图包含外部或非静态内容")
        for key in ("fill", "stroke"):
            if key in node.attrib:
                ensure(re.fullmatch(r"none|#[0-9a-fA-F]{3,8}", node.attrib[key]), "矢量图包含外部颜色引用")


def chart_label(p):
    stem = p.stem
    if stem.startswith("section_"):
        return {"S": "夏季", "A": "过渡季", "W": "冬季"}[stem[-1]] + "截面"
    if stem.startswith("grid_"):
        return "第 " + stem[-2:] + " 组原标记"
    if stem.startswith("sun_labels_"):
        return "日照标注第 " + stem[-2:] + " 页"
    return TITLES[stem.split("_limit_")[0]]


@dataclass(frozen=True)
class Item:
    path: Path
    metadata: dict


class Collector:
    def __init__(self, *, include_table_text=False):
        self.items = []
        self.entries = []
        self.bytes = 0
        self.pins = {}
        self.inline_tables = {} if include_table_text else None
        self.table_budget = 5_000_000

    def pin(self, path, expected=None):
        safe_file(path, b.BASE)
        ensure(0 < path.stat().st_size <= artifacts.MAX_BYTES, "文件为空或超过单文件限制")
        digest = h.digest(path)
        if expected is not None:
            ensure(
                isinstance(expected, str) and SHA.fullmatch(expected) and digest == expected,
                "文件摘要与任务记录不符",
            )
        ensure(self.pins.setdefault(path, digest) == digest, "验收期间文件发生变化")
        return digest

    def read(self, path):
        safe_file(path, b.BASE)
        ensure(0 < path.stat().st_size <= RECEIPT_LIMIT, "回执大小异常")
        data = path.read_bytes()
        self.pin(path, hashlib.sha256(data).hexdigest())
        value = json.loads(data.decode("utf-8-sig"))
        ensure(isinstance(value, dict), "任务记录类型不符")
        return value

    def recheck(self):
        for path, expected in self.pins.items():
            self.pin(path, expected)

    def start(self, run, module, source, description, receipt):
        ensure(MODULE.fullmatch(module) and module in b.CAT, "模块代码不符")
        self.entry = dict(
            id=run,
            module=module,
            category=source,
            detail=description,
            files=[],
            receipt_sha256=self.pins[receipt],
        )
        self.entries.append(self.entry)

    def add(self, path, digest, label, root, *, chart=False):
        safe_file(path, root)
        ext = path.suffix.lower()
        ensure(ext in ALLOWED, "不打包纯文本、运行日志或未知格式")
        ensure(len(self.items) < MAX_ITEMS, "请减少本次选择的文件数")
        size = path.stat().st_size
        self.bytes += size
        ensure(0 < size and self.bytes <= MAX_BYTES, "本次成果为空或超过 512 MiB")
        self.pin(path, digest)
        if ext == ".svg":
            ensure(chart, "仅收录连接器生成的静态 SVG")
            check_svg(path)
        module = self.entry["module"]
        record = artifacts.validate_file(path, module)
        ensure(
            record["valid"] and record["sha256"] == digest and record["bytes"] == size,
            "格式校验未通过或复核期间文件已改变",
        )
        if record["kind"] == "office":
            ensure(record.get("office_verified"), "文稿未经模块正文或逐时表核对")
        seq = len(self.items) + 1
        meta = dict(
            file=f"files/{seq:03d}-{module}{ext}",
            label=label,
            sha256=digest,
            bytes=size,
            kind=record["kind"],
            validation=record["validation"],
        )
        for k in ("pages", "width", "height", "image_format", "lines", "columns"):
            if k in record:
                meta[k] = record[k]
        self.items.append(Item(path, meta))
        self.entry["files"].append(meta)
        return meta

    def original(self, run, module="", drawing=None):
        root = b.BASE / "studies" / b.valid(run)
        data = self.read(root / "report.json")
        ensure(
            data.get("run") == run
            and data.get("export_verified") is True
            and data.get("state") == "exported",
            "原生报告未确认导出",
        )
        m = b.module(data["module"])
        path = h.case_path(m, data["drawing"])
        ensure((not module or module == m) and (drawing is None or drawing == path), "报告和所选工作图不匹配")
        self.pin(path, data["drawing_sha256"])
        p = Path(data["report"]["path"])
        safe_file(p, root)
        ensure(p.parent == root and p.suffix.lower() in (".xlsx", ".xls", ".docx"), "原生报告目录或格式异常")
        self.pin(p, data["report"]["sha256"])
        ensure(p.stat().st_size == data["report"]["bytes"], "原生报告大小不符")
        if m == "SPON":
            import sponge_data

            try:
                note = sponge_data.notice(sponge_data.review(data))
            except (ValueError, TypeError, KeyError, OSError):
                if "overview_sha256" in data or "sponge_echo" in data["report"]:
                    raise
                note = "旧专篇未能复核分区及指标，请以原文为准。"
            data = dict(data, sponge_notice=note)
        if m == "SUN" and (
            any(k.startswith("sun_") for k in data) or data["report"].get("sun_word")
            or data["report"].get("sun_totals_checked") or (root / "sun-read.once").exists()
        ):
            import sun_review

            result, parts = sun_review.review(data)
            for key, digest in result["sources"].items():
                self.pin(parts[key], digest)
            data = dict(data, sun_notice=sun_review.notice(result))
        elif m == "SUN":
            data = dict(data, sun_notice="旧报告未绑定三张日照原表，不能据此认定重新计算或日照达标。")
        if m == "SEDU" and (data.get("calculate") or data.get("noise_sources") or data["report"].get("noise_word")):
            import noise_report

            current, _, paths = noise_report.review(data)
            for key, digest in current["sources"].items():
                self.pin(paths[key], digest)
        if m == "CEEB":
            import carbon_data
            import native_report

            verified = native_report.verify(p, "CEEB")
            ensure(not verified["carbon_totals"].get("review_reference"),
                   "碳排参照强度非正，不能作为有效降碳结果归档")
            if data.get("ceeb_book") or (data.get("calculate") and verified.get("ceeb_book")):
                import carbon_books
                checked,_=carbon_books.source(run,data)
                data=dict(data,home_notice=checked["description"]+"".join(checked["warnings"]))
            if data.get("calculate") and (data.get("ceeb_book") or data.get("stages") == ["LJ_TPJS", "LJ_TPBG"]):
                ensure(data["report"].get("carbon_totals_checked") is True, "碳排联合计算缺少复核记录")
                carbon_data.confirm_report(path, data, verified)
                for name, sha in data["carbon_sources"].items():
                    self.pin(carbon_data.folder(path) / name, sha)
            data = dict(data, report={**data["report"], **verified})
        return data

    def report(self, run, file):
        data = self.original(run)
        p = Path(data["report"]["path"])
        excel = p.suffix.lower() in (".xlsx", ".xls")
        note = "原生逐时表，已核对时序。" if excel else "原生报告任务，已核对正文。"
        if data["module"] == "SUN":
            note += data["sun_notice"]
        if data["module"] == "SPON":
            note += data["sponge_notice"]
        if data["module"] == "SEDU":
            import native_report
            note += native_report.verify(p, "SEDU").get("layout_warning", "")
        if data.get("home_notice"):
            note+=data["home_notice"]
        if data["module"] == "CEEB" and data["report"].get("native_conclusion") == "不满足":
            note += "斯维尔报告的运行碳排放结论为不满足，请保留原文说明。"
        self.start(
            run,
            data["module"],
            "原生报告",
            note,
            file,
        )
        self.add(p, data["report"]["sha256"], "原生 Excel" if excel else "原生 Word", file.parent)

    def pdf(self, run, file):
        initial = self.read(file)
        late = file.with_name("pdf-recheck.json")
        rec = initial
        if late.exists():
            rec = self.read(late)
            ensure(
                rec.get("state") == "rechecked"
                and all(
                    initial[k] == rec[k]
                    for k in ("module", "drawing", "source", "source_sha256", "report_run", "run", "origin")
                ),
                "迟到 PDF 与原任务不符",
            )
        ensure(
            rec.get("run") == run
            and rec.get("origin") == "wps_conversion"
            and rec.get("export_verified") is True
            and rec.get("state") in ("exported", "rechecked"),
            "PDF 尚未取得有效转换回执",
        )
        m = b.module(rec["module"])
        drawing = h.case_path(m, rec["drawing"])
        src = Path(rec["source"])
        rr = rec["report_run"]
        if rr:
            orig = self.original(rr, m, drawing)
            ensure(Path(orig["report"]["path"]) == src, "PDF 源文稿与报告任务不符")
            root = b.BASE / "studies" / rr
            note = "源文稿来自已核验的原生报告任务。"
            if m == "SUN":
                note += orig["sun_notice"]
            if m == "SPON":
                note += orig["sponge_notice"]
            if m == "BPV" and orig.get("economics_warning"):
                note += "原生软件提示经济效益极低，请保留原文警告。"
            if m == "CEEB" and orig["report"].get("native_conclusion") == "不满足":
                note += "斯维尔报告的运行碳排放结论为不满足，请保留原文说明。"
        else:
            root = drawing.parent
            ensure(src.parent == root and src.suffix.lower() == ".docx", "既有文稿必须在对应工作图目录")
            note = "源文稿为工作图旁的既有 Word，生成步骤未绑定到此任务。"
        ensure(src.suffix.lower() == ".docx", "需要 DOCX 转换源")
        safe_file(src, root)
        if m == "SUN" and not rr:
            import native_report

            note += "未校验图内三表。" + "".join(native_report.verify(src, "SUN").get("report_warnings", []))
        if m == "CEEB" and not rr:
            import native_report

            verified = native_report.verify(src, "CEEB")
            ensure(not verified["carbon_totals"].get("review_reference"),
                   "碳排参照强度非正，不能作为有效降碳结果归档")
            if verified.get("native_conclusion") == "不满足":
                note += "斯维尔报告的运行碳排放结论为不满足，请保留原文说明。"
        p = file.parent / (src.stem + ".pdf")
        ensure(Path(rec["report"]["path"]) == p, "PDF 必须属于当前转换目录")
        if m == "SEDU":
            import noise_layout

            safe_file(p, file.parent)
            adjustment = noise_layout.prepare(src)
            ensure(adjustment == rec.get("layout_adjustment", {}), noise_layout.ISSUE)
            if adjustment:
                ensure(noise_layout.check_pdf(p) == rec.get("figure_check"), noise_layout.FAIL)
                note += adjustment["note"]
        if rec is not initial:
            note += "已按原任务复查迟到文件。"
        self.start(run, m, "WPS 转换", note, late if rec is not initial else file)
        self.add(src, rec["source_sha256"], "原生 Word" if rr else "既有 Word", root)
        result = self.add(p, rec["report"]["sha256"], "WPS 转换 PDF", file.parent)
        ensure(type(rec["report"].get("pages")) is int, "转换回执缺少页数，请用原文稿重新转换")
        ensure(result["pages"] == rec["report"]["pages"], "PDF 页数与回执不符")

    def changed(self, run, file):
        data = self.read(file)
        ensure(
            data.get("run") == run and data.get("state") == "files_captured" and data.get("changed"),
            "尚未取得本次命令的候选文件",
        )
        m = b.module(data["module"])
        dwg = h.case_path(m, data["drawing"])
        self.pin(dwg, data["drawing_sha256"])
        self.start(
            run, m, "命令后新增或变化", "只核对文件格式、变化记录与摘要。请另核实文件归属和实际工况。", file
        )
        for idx, record in enumerate(data["changed"], 1):
            src = Path(record["path"])
            ensure(
                record.get("fresh") is True
                and record.get("valid") is True
                and not record.get("input_drawing")
                and src != dwg,
                "候选文件无有效的本次变化记录",
            )
            name = KINDS[artifacts.kind_for(src)]
            self.add(src, record["sha256"], f"候选{name} {idx:02d}", dwg.parent)

    def cad(self, run, file):
        data = self.read(file)
        code = data["code"]
        ensure(code in b.CAD_EXPORTS, "只接收专用 CAD 导出回执")
        ack = file.with_suffix(".ack")
        self.pin(ack)
        self.pin(file.with_suffix(".drawing"))
        parts = ack.read_text(encoding="utf-8-sig").rstrip("\r\n").split("\t")
        ensure(b.receipt_valid(parts, data) and parts[0] == "command_ended", "中望导出未取得完成回执")
        m = b.module(data["module"])
        dwg = h.case_path(m, data["dwg"])
        proof = b.drawing_proof(run, code, dwg)
        ensure(proof.get("export_verified"), "缺少 CAD 导出复核")
        reader = "中望重读" if proof["cad_reopened"] else "仅独立读取，中望重读未确认"
        self.start(run, m, "CAD 导出", f"{reader}。模型空间记录 {proof['source_entities']:,} 个实体。", file)
        self.add(Path(proof["path"]), proof["sha256"], "图纸副本", dwg.parent)

    def photovoltaic(self, run, file, rec):
        from native_pv import case_files, yield_summary

        note = "按原始行序汇总，逐时原表无时间戳。"
        if not rec.get("report_run"):
            ensure(
                not any(rec.get(k) for k in (
                    "word_totals_match", "word_tables_match", "word_months_checked",
                    "word_years_checked", "continuous_report", "source_bound",
                )), "光伏结果声明已核对报告，却没有报告任务号",
            )
            self.start(run, "BPV", "光伏发电重绘", note + "未附原生报告回执。", file)
            return
        report = self.original(rec["report_run"], "BPV")
        dwg = h.case_path("BPV", report["drawing"])
        current = yield_summary(dwg, rec["report_run"])
        required = ("word_sha256", "drawing_sha256", "sources", "capacity_kwp",
                    "first_year_mwh", "monthly", "hours", "word_totals_match")
        ensure(all(rec.get(k) == current[k] for k in required)
               and all(rec[k] == v for k, v in current.items() if k in rec),
               "光伏图表与原生文稿或数据复核结果不符")
        note += "年总量和装机容量已与 Word 核对。"
        if current["word_months_checked"]:
            note += "已核对 12 个月的发电量、辐照量和占比。"
        if current["word_years_checked"]:
            note += f"已核对两张逐年表的 {current['word_years_checked']} 年发电量。"
        if current["native_economic_warning"] or current["payback_unrecovered"]:
            note += "原生报告提示经济效益低或投资未收回。"
        if not current["continuous_report"]:
            note += "分步取证，未确认同一次连续执行。"
        self.start(run, "BPV", "光伏发电重绘", note, file)
        for p in case_files(dwg):
            if p.name in current["sources"]:
                self.add(p, current["sources"][p.name], TITLES[p.stem], dwg.parent / dwg.stem)

    def chart(self, run, file):
        rec = self.read(file)
        ensure(rec.get("summary"), "旧图表缺少导出记录路径，请从已核对的源数据重新出图")
        ensure(Path(rec["summary"]) == file and rec.get("export_id", run) == run, "图表与导出编号不符")
        folder = file.parent
        if file.name == "result.json":
            ensure(
                rec.get("state") in ("single_grid", "group_selected", "repeated_grids"),
                "原表分组存在歧义或为旧版回执，请用 sun_labels 复核",
            )
            m = "SUN"
            outputs = rec["outputs"]
            from sun_records import load, describe

            original = load(folder / "labels.csv", rec["sha256"])
            active = original.choice(rec["selected_group"] or 0, rec["sha256"])
            detail = describe(original, active)
            ensure(
                not original.problem and all(detail[k] == rec.get(k) for k in detail),
                "日照分组记录与源表不符",
            )
            n = original.total
            action = f"查看第 {active} 组。" if active and n > 1 else ""
            note = f"{n} 组标注，共 {original.size:,} 个平面位置。{action}组号仅代表排列次序，保留加号，不判断达标率。"
            self.start(run, m, "标注重绘", note, file)
            ensure(
                any(
                    Path(a["file"]) == folder / "labels.csv" and a["sha256"] == original.sha for a in outputs
                ),
                "日照图缺少原始标注",
            )
        elif rec.get("state") == "hourly_checked" and rec.get("module") == "BECH":
            m = "BECH"
            ensure(rec["hourly_verified"] is True, "未核对逐时负荷")
            outputs = rec.get("board", []) + rec.get("exports", [])
            p = Path(rec["source"])
            rr = rec.get("report_run")
            if rr:
                report = self.original(rr, m)
                ensure(
                    Path(report["report"]["path"]) == p and report["report"]["sha256"] == rec["sha256"],
                    "负荷图所用工作簿与报告不符",
                )
                root = b.BASE / "studies" / rr
            else:
                root = b.CASES / m
            ensure(p.suffix.lower() in (".xlsx", ".xls"), "负荷表格式异常")
            self.start(
                run, m, "逐时负荷重绘", "逐时冷热负荷由源工作簿汇总。负荷积分不能直接当作用电量。", file
            )
            self.add(p, rec["sha256"], "逐时工作簿", root)
        elif rec.get("module") == "SPON" and rec.get("state") == "sponge_checked":
            import sponge_review

            m = "SPON"
            outputs = rec["outputs"]
            sponge_review.collect(self, rec, run, file)
        elif rec.get("module") == "SUN" and rec.get("state") == "sun_checked":
            import sun_review

            m = "SUN"
            outputs = rec["outputs"]
            sun_review.collect(self, rec, run, file)
        elif rec.get("module") == "SEDU" and rec.get("state") == "noise_checked":
            import noise_report

            m = "SEDU"
            outputs = rec["outputs"]
            noise_report.collect(self, rec, run, file)
        elif rec.get("module") == "CEEB" and rec.get("state") == "carbon_checked":
            import carbon_data as carbon
            from carbon_report import csv_content, native_files, source

            m = "CEEB"
            rid = b.valid(rec["report_run"])
            original = self.original(rid, m)
            current, pair = source(rid)
            ensure(all(rec.get(k) == v for k, v in current.items()), "碳排数据与复核图表回执不符")
            root = carbon.folder(Path(original["drawing"]))
            for name, digest in current["sources"].items():
                self.pin(root / name, digest)
            outputs = rec["outputs"]
            expected = csv_content(current, pair)
            names = {Path(a["file"]).name for a in outputs}
            raw = native_files(pair)
            if rec.get("include_native_data") is True:
                ensure(raw.keys() <= names, "碳排原始文件组不完整")
                for name, (_, sha) in raw.items():
                    self.pin(folder / name, sha)
            else:
                ensure(not names.intersection(raw), "未选择附带原始文件")
            if names.intersection(expected):
                ensure(set(expected) <= names and all(
                    self.pin(folder / name) == hashlib.sha256(content).hexdigest()
                    for name, content in expected.items()
                ), "碳排数据与复核图表回执不符")
            if current.get("ceeb_book"):
                import carbon_books
                carbon_books.check_exports(self,folder,run,rec,current,pair,expected)
                self.start(run,m,current["title"]+"复核",original["home_notice"],file)
                self.entry.update(source_run=rid,word_sha256=current["word_sha256"])
            else:
                note = (
                    f"降碳比例在原生 Word 中为 {current['word_percent']:.2f}%，按原始值复算为 "
                    f"{current['reduction_percent']:.2f}%。原报告结论为{current['native_conclusion']}。"
                    "已核对两套结果与分项。图表由 GBSLink 绘制。"
                )
                self.start(run, m, "运行碳排放复核", note, file)
        elif rec.get("hourly_verified") is True and "capacity_kwp" in rec:
            m = "BPV"
            outputs = rec["outputs"]
            self.photovoltaic(run, file, rec)
        elif rec.get("complete") is True and rec.get("recoveries"):
            m = "VENT"
            outputs = rec["outputs"]
            origin = b.BASE / "studies" / b.valid(rec["run"]) / "parameters.json"
            self.pin(origin, rec["parameter_record_sha256"])
            ensure("iteration_cap" in rec, "风场图记录缺少迭代上限，请核对原工况并重新出图")
            cap = rec["iteration_cap"]
            ensure(type(cap) is int and 0 <= cap <= 2000, "风场迭代上限异常")
            n = len(rec["recoveries"])
            ensure(
                1 <= n <= 3
                and all(
                    t["state"] == "diagnosed" and t.get("iteration_cap", 0) == cap for t in rec["recoveries"]
                ),
                "风场图中工况不符",
            )
            k = sum(1 for t in rec["recoveries"] if t["solver_reported_convergence"] is True)
            ensure(k == rec["convergence_declarations"], "风场图中收敛声明数量不符")
            from wind_delivery import validate as check_wind

            check_wind(self, rec, folder)
            note = f"独立对照，上限 {cap} 步。" if cap else "按原参数隔离复跑。"
            if rec.get("selected_case"):
                note += f"仅选 {rec['selected_case']}，原任务共 {rec['source_cases']} 个工况。"
            note += f"求解器声明收敛 {k}/{n}。截面采用模型绝对 Z 坐标。未回填厂商队列。"
            self.start(run, m, "通风数据重绘", note, file)
        else:
            raise ValueError("不支持的图表回执或未取得完整结果")
        ensure(outputs and isinstance(outputs, list), "回执中没有可用的制图文件")
        names = set()
        for entry in outputs:
            p = Path(entry["file"])
            ensure(
                p.parent == folder and re.fullmatch(CHART_NAMES[m], p.name) and p.name not in names,
                "重复或非本组的图表输出",
            )
            if m == "VENT" and p.stem.startswith("wind_"):
                expected = f"_limit_{cap}" if cap else ""
                ensure(p.stem.split("_limit_")[0] + expected == p.stem, "风场图与迭代设置不匹配")
            names.add(p.name)
            self.add(p, entry["sha256"], chart_label(p), folder, chart=True)

    def collect(self, run):
        from pv_excel_export import collect as collect_pv_excel
        from light_review import collect as collect_daylight
        from wind_prism_review import collect as collect_wind
        from native_dxf import collect as collect_dxf
        from report_images import collect_images
        from report_tables import collect_tables

        b.valid(run)
        studies = b.BASE / "studies" / run
        exports = b.BASE / "exports" / run
        records = [
            (exports / "daylight.json", lambda rid, file: collect_daylight(self, rid, file)),
            (exports / "prism.json", lambda rid, file: collect_wind(self, rid, file)),
            (exports / "dxf.json", lambda rid, file: collect_dxf(self, rid, file)),
            (exports / "bpv_excel.json",lambda rid,file:collect_pv_excel(self,rid,file)),
            (studies / "report.json", self.report),
            (studies / "artifacts.json", self.changed),
            (exports / "pdf.json", self.pdf),
            (exports / "images.json", lambda rid, file: collect_images(self, rid, file)),
            (exports / "tables.json", lambda rid, file: collect_tables(self, rid, file)),
            (exports / "summary.json", self.chart),
            (exports / "result.json", self.chart),
            (b.BUS / (run + ".json"), self.cad),
        ]
        matches = [(p, fn) for p, fn in records if p.is_file()]
        ensure(
            len(matches) == 1, "编号没有唯一的可归档回执。制图请传 export_id，文稿请传 run，CAD 请传 job_id。"
        )
        p, fn = matches[0]
        fn(run, p)
        ensure(self.entry["files"], "没有可归档文件")


def collect(runs, *, include_table_text=False):
    ensure(isinstance(runs, list) and 1 <= len(runs) <= MAX_INPUTS, "每次可选择 1 至 32 个本地任务号")
    ensure(all(isinstance(v, str) for v in runs) and len(set(runs)) == len(runs), "任务号无效或重复")
    result = Collector(include_table_text=include_table_text)
    for i, run in enumerate(runs, 1):
        try:
            result.collect(run)
        except (ValueError, KeyError, TypeError, IndexError, OSError) as ex:
            why = str(ex) if isinstance(ex, ValueError) else "回执结构异常或文件不可用"
            raise ValueError(f"第 {i} 项无法归档。{why}") from ex
    return result
