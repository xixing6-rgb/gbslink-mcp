"""Synthetic residential reports. No installing CAD or writing genuine vendor output."""

from __future__ import annotations

import time
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
from xml.sax.saxutils import escape
from zipfile import ZipFile

from defusedxml import ElementTree as ET

import bridge as b
import carbon_books as books
import carbon_data as cd
import carbon_report as analysis
import carbon_scope as scope
import handoff as h
import native_params as params
import native_report as nr
import report_content

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
PROJECT = "测试住宅"
L = "lifecycle"
R = "renewable"
E = "energy"
HEAD = ["月", "供冷", "供暖", "空调风机", "照明", "插座设备", "排风机", "电梯", "热水"]


def tables(book):
    summary = [["工程名称", PROJECT], ["计算建筑面积(m2)", "地上1000地下0"]]
    if book != E:
        summary.append(["建筑寿命(年)", "50"])
    common = [
        [[books.TITLES[book] + "居住建筑"], [PROJECT]],
        summary,
        [["分区", "用水定额(L/人·d)", "所需热量(kWh/a)"], ["办公", 1, 60], ["总计", 60]],
        [["太阳能板分组名称", "集热器面积(m2)", "太阳能供热(kWh/a)"], ["供热", 4, 80], ["总计", 80]],
    ]
    if book == L:
        rows = [
            ["建筑材料生产", 0, 0],
            ["建筑材料运输", 0, 0],
            ["建筑建造", "0.1", 5],
            ["建筑拆除", "0.1", 5],
            ["建筑运行", "直接碳排放", 0, 0],
            ["", "间接碳排放", 20, 1000],
            ["全生命周期", "20.2", 1010],
        ]
        return common + [
            [["材料", "单位", "用量"], ["合计", 0]],
            [["材料", "重量(t)", "运输距离(km)"], ["总计", 0]],
            [["绿植", "CO2固定量kg/(m2·a)", "面积(m2)"], ["合计", 0]],
            [
                ["建筑面积(m2)", "地上层数", "单位面积碳排放量(kgCO2/m2)", "建造碳排放量(tCO2)"],
                [1000, 4, 5, 5],
            ],
            [
                ["建筑面积(m2)", "地上层数", "单位面积碳排放量(kgCO2/m2)", "拆除碳排放量(tCO2)"],
                [1000, 4, 5, 5],
            ],
            [["电力", "碳排放量(tCO2)"], ["建筑运行碳排放合计", 1000]],
            [["类别", "年均碳排放量kgCO2/(m2·a)", "50年碳排放量(kgCO2/m2)"]] + deepcopy(rows),
            [["类别", "年均碳排放量(tCO2/a)", "50年碳排放量(tCO2)"]] + deepcopy(rows),
        ]
    if book == R:
        tb = [["能耗分项", "需求量(电)(kWh/m2)", "需求量(热)(kWh/m2)", "一次能源(kWh/m2)"]]
        for name, value in zip(
            ["耗冷量", "耗热量", "照明", "电梯", "生活热水", "插座设备", "排风机", "其他设备"],
            [30, 20, 10, 20, 10, "-", 10, 0],
        ):
            tb.append([name, "-", value, value])
        tb.extend(
            [
                ["合计", 100],
                ["可再生分项", "可再生发电(kWh/m2)", "可再生利用(热)(kWh/m2)", "一次能源(kWh/m2)"],
            ]
        )
        for name, value in zip(
            [
                r"集中地源\空气源供热",
                r"单体空调\多联机供热",
                "太阳能热水",
                "热泵热水",
                "光伏发电",
                "风力发电",
            ],
            [0, 12, 5, 0, 0, 0],
        ):
            tb.append([name, "-", value, value])
        return common + [tb + [["合计", 17], ["可再生能源利用率(%)", 17]]]
    sub = [
        ["能耗分类", "能耗子类", "设计建筑(kWh/m2)", "备注"],
        ["", "供冷合计", 12, ""],
        ["", "供暖合计", 24, ""],
        ["", "风机合计", 0, ""],
        ["照明电耗", 12, ""],
        ["", "合计", 6, ""],
        ["", "光伏发电(Ep)", 0, ""],
        ["", "风力发电(Ew)", 0, ""],
        ["建筑总能耗(E1):电耗(kWh/m2)", 54, ""],
        ["建筑总能耗(E1):标煤(kgce/m2)", 17, ""],
    ]
    months = (
        [HEAD.copy()]
        + [[k, 1, 2, 0, 1, "-"] + ([6, 0, 0] if k == 1 else ["", "", ""]) for k in range(1, 13)]
        + [["合计", 12, 24, 0, 12, "-", 6, 0, 0]]
    )
    loads = [
        [
            "月份",
            "供暖(kWh)",
            "供冷(kWh)",
            "热负荷峰值(kW)",
            "热负荷峰值时刻",
            "冷负荷峰值(kW)",
            "冷负荷峰值时刻",
        ]
    ]
    return common + [sub, months, loads + [[str(k) + "月", 12, 15, 4, "--", 6, "--"] for k in range(1, 13)]]


def fixture(tb, merge=True):
    output = [f'<w:document xmlns:w="{W}"><w:body>']
    for t in tb:
        output.append("<w:tbl>")
        for i, row in enumerate(t):
            output.append("<w:tr>")
            for j, value in enumerate(row):
                prop = ""
                if merge and t[0] == HEAD and 1 <= i <= 12 and j >= 6:
                    mode = "restart" if i == 1 else "continue"
                    prop = f'<w:tcPr><w:vMerge w:val="{mode}"/></w:tcPr>'
                output.append(f"<w:tc>{prop}<w:p><w:r><w:t>{escape(str(value))}</w:t></w:r></w:p></w:tc>")
            output.append("</w:tr>")
        output.append("</w:tbl>")
    output.append("</w:body></w:document>")
    return "".join(output)


def read(book, edit=None, merge=True):
    tb = tables(book)
    if edit:
        edit(tb)
    return books.read(ET.fromstring(fixture(tb, merge)), book)


class Data(unittest.TestCase):
    def test_unsupported(self):
        for mod, calc, mode in (
            ("SPON", True, E),
            ("CEEB", False, R),
            ("CEEB", True, 1),
            ("CEEB", True, "other"),
            ("CEEB", 1, R),
        ):
            self.assertRaises(ValueError, books.validate, mod, calc, mode)

    def test_lifecycle_does_not_construct_reference(self):
        x = read(L)
        v = x["carbon_totals"]
        self.assertEqual(v["operational_tco2"], 1000)
        self.assertEqual(v["lifecycle_tco2"], 1010)
        self.assertNotIn("reference_kgco2_m2_a", v)
        self.assertEqual(v["empty_schedules"], ["材料生产", "材料运输", "绿植碳汇"])
        self.assertEqual(len(x["report_warnings"]), 5)

    def test_renewable_not_pv(self):
        q = read(R)["carbon_totals"]
        self.assertEqual(q["renewable_pct"], 17)
        self.assertIsNone(q["demand"][5]["primary_kwh_m2"])
        self.assertEqual(q["supply"][4]["primary_kwh_m2"], 0)

    def test_spans_do_not_duplicate(self):
        q = read(E)["carbon_totals"]
        self.assertEqual(q["energy_kwh_m2"], 54)
        self.assertNotIn("years", q)
        self.assertEqual(q["yearly"]["排风机"], 6)
        self.assertIsNone(q["yearly"]["插座设备"])
        self.assertEqual(q["heat_kwh"], 144)
        self.assertEqual(q["cool_kwh"], 180)
        self.assertNotIn("排风机", q["months"][0])
        self.assertRaises(ValueError, read, E, merge=False)

    def test_tampered_phases(self):
        for r, c, v in (
            (-1, -1, 1000),
            (0, 1, "年均"),
            (1, 0, "拆除"),
            (2, 2, "1/0"),
            (3, 1, "1.0"),
            (6, 1, "直接碳排放"),
        ):
            with self.subTest(row=r, col=c), self.assertRaises(ValueError):
                read(L, lambda t: t[-1][r].__setitem__(c, v))

    def test_units_rows_and_totals(self):
        for mode, r, c, v in (
            (R, -1, -1, 19),
            (R, 0, 3, "一次能源(kWh)"),
            (R, 10, 2, "电耗"),
            (E, 1, 0, "2月"),
            (E, -1, 3, "0 1"),
        ):
            with self.assertRaises(ValueError):
                read(mode, lambda t: t[-1][r].__setitem__(c, v))

    def test_merged_annual_field_and_month_are_distinct(self):
        for r, c, v in ((1, 6, 7), (5, 6, 6), (1, 5, 0), (7, 2, 5)):
            with self.assertRaises(ValueError):
                read(E, lambda t: t[-2][r].__setitem__(c, v))

    def test_duplicate_summary_or_swapped_type(self):
        for book in books.TITLES:
            with self.assertRaises(ValueError):
                read(book, lambda t: t.append(t[-1]))
            with self.assertRaises(ValueError):
                read(book, lambda t: t[0][0].__setitem__(0, "其他报告"))

    def test_report_csv_never_evaluates_formula(self):
        for book in books.TITLES:
            result = {
                "ceeb_book": book,
                "area_m2": 1000,
                "life_years": 50,
                "data": read(book)["carbon_totals"],
                "warnings": ["=1+1"],
            }
            files = analysis.csv_content(result, {})
            self.assertEqual(len(files), 2)
            self.assertIn("'=1+1", files["carbon_basis.csv"].decode("utf8"))


class Receipt(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.multiple(b, BASE=self.root, CASES=self.root / "cases"))
        self.enterContext(
            patch.dict(b.CAT, {"CEEB": {"actions": {"LJ_TPJS": "碳排计算", "LJ_TPBG": "报告书"}}})
        )
        self.enterContext(patch.object(params, "ROOT", self.root / "studies"))
        self.enterContext(patch.object(report_content, "SUITE", self.root / "suite"))
        self.run = "3" * 32
        self.out = params.ROOT / self.run
        self.out.mkdir(parents=True)
        self.path = b.CASES / "CEEB" / "Work" / "home.dwg"
        self.path.parent.mkdir(parents=True)
        self.path.write_bytes(b"dwg")
        self.d = cd.folder(self.path)
        self.since = time.time() - 1
        self.panel = (9, 18, 1000.0, 50)
        self.esr = self.d / (PROJECT + "_CEEB.esr")
        self.nr = self.esr.with_suffix(".nr")

    def create(self, book=L):
        self.d.mkdir(parents=True)
        values = {
            "Area": 1000,
            "E_TolCarbon": 1000,
            "HLI": 10,
            "CLI": 20,
            "E_TolEnergy": 2700,
            "E_TolEnergyRequire": 2700,
            "E_BudDemandQ": 100,
            "E_RenewSupplyQ": 17,
            "RenewRatio": 17,
            "E_SolarWater": 2,
            "E_Ac": 600,
            "E_He": 1200,
            "E_Li": 600,
            "E_AcPowerEnergy": 0,
            "E_OtherEnergy": 300,
        }
        self.esr.write_text(
            "<Root>" + "".join(f"<{k}>{v}</{k}>" for k, v in values.items()) + "</Root>", encoding="utf8"
        )
        self.nr.write_text(
            '<ResRoot><LightEx><rmtp name="Room" SpCount="1" TolArea="1000" EnPerArea="12" MonthEnPerArea="'
            + "1," * 12
            + '"/></LightEx></ResRoot>',
            encoding="utf8",
        )
        survey = scope.result_sources(self.path, self.since, self.panel)
        for name in ("send", "load", "scope", "scope-report", "scope-choose", "scope-save", "result"):
            (self.out / ("ceeb-" + name + ".once")).touch()
        dest = self.out / "CEEB.docx"
        with ZipFile(dest, "w") as z:
            z.writestr("[Content_Types].xml", "<Types/>")
            z.writestr("word/document.xml", fixture(tables(book)))
        receipt = nr.verify(dest, "CEEB")
        rec = {
            "module": "CEEB",
            "ceeb_book": book,
            "drawing": str(self.path),
            "drawing_sha256": h.digest(self.path),
            "carbon_started": self.since,
            "carbon_sources": survey["sources"],
            "carbon_summary": survey,
            "report": receipt,
            "command": "LJ_TPJS",
            "stages": ["LJ_TPJS", "计算设置", "输出报告", scope.REPORTS[book][1]],
            "run": self.run,
            "calculate": True,
            "state": "exported",
            "export_verified": True,
            "ended": time.time(),
            "time": self.since,
        }
        cd.confirm_report(self.path, rec, receipt)
        b.save(self.out / "report.json", rec)
        return rec

    def test_preview_command_roles(self):
        for book in (L, E, R):
            pre = nr.start("CEEB", str(self.path), calculate=True, ceeb_book=book)
            self.assertEqual(pre["command"], "LJ_TPJS")
            self.assertEqual([a["command"] for a in pre["route"]], ["LJ_TPJS"])
            self.assertEqual(pre["stages"][-1], scope.REPORTS[book][1])
        self.assertEqual(nr.start("CEEB", str(self.path), calculate=True)["command"], "LJ_TPBG")
        self.assertRaises(ValueError, nr.start, "CEEB", str(self.path), ceeb_book=L)

    def test_one_source_no_reference(self):
        q = self.create()
        result, raw = analysis.source(self.run)
        self.assertEqual(result["data"]["lifecycle_tco2"], 1010)
        self.assertEqual(set(analysis.native_files(raw)), {"carbon_design.esr", "carbon_design.nr"})
        self.assertEqual(result["word_sha256"], q["report"]["sha256"])
        self.assertTrue(nr.status(self.run)["carbon_sources_current"])
        self.assertNotIn("reduction_percent", result)

    def test_renewable_sources(self):
        self.create(R)
        result = analysis.analysis(self.run, True, False, True)
        self.assertEqual(len(result["outputs"]), 4)
        self.assertEqual(result["data"]["renewable_pct"], 17)
        self.assertFalse(result["simulation_verified"])

    def test_energy_sources(self):
        rec = self.create(E)
        result = analysis.analysis(self.run, True)
        self.assertEqual(result["data"]["yearly"]["排风机"], 6)
        rec["report"]["carbon_totals"]["yearly"]["排风机"] = 60
        b.save(self.out / "report.json", rec)
        self.assertRaises(ValueError, analysis.source, self.run)

    def test_report_with_wrong_project(self):
        rec = self.create(E)
        rec["ceeb_book"] = R
        self.assertRaises(ValueError, cd.confirm_report, self.path, rec, rec["report"])
        rec["ceeb_book"] = E
        rec["report"]["carbon_project"] = "another"
        self.assertRaises(ValueError, cd.confirm_report, self.path, rec, rec["report"])

    def test_missing_stage(self):
        self.create()
        (self.out / "ceeb-scope.once").unlink()
        self.assertRaises(ValueError, analysis.source, self.run)

    def test_source_changed(self):
        self.create(R)
        self.nr.write_bytes(self.nr.read_bytes() + b" ")
        self.assertFalse(nr.status(self.run)["carbon_sources_current"])
        self.assertRaises(ValueError, analysis.source, self.run)

    def test_disallow_ref(self):
        self.create()
        (self.d / (PROJECT + "_CEEB_REF.esr")).write_bytes(self.esr.read_bytes())
        self.assertRaises(ValueError, analysis.source, self.run)

    def test_reject_extra_missing_and_old(self):
        self.create()
        self.assertRaises(ValueError, scope.result_sources, self.path, self.since + 200, self.panel)
        self.assertRaises(ValueError, scope.result_sources, self.path, self.since, (9, 18, 10, 50))
        copy = self.d / "B_CEEB.esr"
        copy.write_bytes(self.esr.read_bytes())
        self.assertRaises(ValueError, analysis.source, self.run)
        copy.unlink()
        self.nr.unlink()
        self.assertRaises(ValueError, analysis.source, self.run)

    def test_disagreeing_results(self):
        q = self.create(R)
        t = q["report"]["carbon_totals"]
        t["renewable_pct"] = 87
        self.assertRaises(ValueError, books.aligned, R, t, q["carbon_summary"])
        t["renewable_pct"] = 17
        t["demand_kwh_m2"] = 110
        self.assertRaises(ValueError, books.aligned, R, t, q["carbon_summary"])

    def test_document_gate(self):
        doc = Mock(Path="", HasVBProject=False)
        doc.Content.End = 1622
        doc.Range.return_value.Text = "建筑碳排放报告书居住建筑\x07\x07" + PROJECT + "\x07\x07设计编号"
        doc.Tables.Count = 8
        doc.InlineShapes.Count = 4
        with patch.object(nr, "office", return_value={"文档1": [doc]}) as office:
            self.assertEqual(scope.document(set(), L, PROJECT)[1], ("文档1", 1622, 8, 4))
            self.assertIsNone(scope.document({"文档1"}, L, PROJECT)[0])
            self.assertIsNone(scope.document(set(), E, PROJECT)[0])
            self.assertIsNone(scope.document(set(), L, PROJECT + "2")[0])
            doc.HasVBProject = True
            self.assertRaises(ValueError, scope.document, set(), L, PROJECT)
            office.return_value = {"文档1": [doc], "文档2": [doc]}
            self.assertRaises(ValueError, scope.document, set(), L, PROJECT)
            doc.SaveAs2.assert_not_called()

    def test_previous_selection_switches_once(self):
        data = {
            "ceeb_book": R,
            "report_phase": "carbon_select",
            "phase_started": time.time(),
            "host": {},
            "carbon_started": self.since,
        }
        obj = scope.Export(self.out, data)
        obj.panel = self.panel
        obj.prior = set()
        expected = (30, 29, 18)

        def mark(stage, _):
            data.update(report_phase=stage, phase_started=time.time())

        with (
            patch.object(scope, "current_book", return_value=(E, expected)) as selected,
            patch.object(scope, "switch_book") as switch,
            patch.object(scope, "confirm_book") as confirm,
            patch.object(nr, "office", return_value={}),
        ):
            obj.step(self.path, mark)
            self.assertEqual(data["report_phase"], "carbon_switch")
            obj.step(self.path, mark)
            confirm.assert_not_called()
            selected.return_value = (R, expected)
            obj.step(self.path, mark)
            switch.assert_called_once()
            confirm.assert_called_once()
            self.assertEqual(data["report_phase"], "carbon_book")

    def test_selector_timeout_cannot_resubmit(self):
        data = {
            "ceeb_book": L,
            "report_phase": "carbon_select",
            "phase_started": time.time() - 50,
            "host": {},
            "carbon_started": self.since,
        }
        with patch.object(scope, "confirm_book") as confirm:
            self.assertRaises(ValueError, scope.Export(self.out, data).step, self.path, Mock())
            confirm.assert_not_called()
