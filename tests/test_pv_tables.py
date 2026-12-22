"""Synthetic BPV report tables. No manufacturer data or Word installation required."""

from __future__ import annotations

import json
import sys
import unittest
import xml.etree.ElementTree as ET
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bridge as b
import cad_runtime as rt
import native_report
import pv_tables as tables


def build(tableset):
    root = ET.Element(tables.W + "document")
    for matrix in tableset:
        table = ET.SubElement(root, tables.W + "tbl")
        for row in matrix:
            tr = ET.SubElement(table, tables.W + "tr")
            for contents in row:
                cell = ET.SubElement(tr, tables.W + "tc")
                for text in (contents[:2], contents[2:]):
                    ET.SubElement(cell, tables.W + "t").text = text
    return root


class ReportTables(unittest.TestCase):
    def setUp(self):
        monthly = [
            {"month": i, "hours": 720, "raw_kwh": i * 1000, "first_year_mwh": i, "irradiation_kwh_m2": i * 10}
            for i in range(1, 13)
        ]
        self.info = {
            "monthly": monthly,
            "first_year_mwh": 78,
            "economics": {"generation_kwh": [78000, 77456]},
        }
        self.month = [["月份", "太阳能总辐照量 kWh/㎡", "交流发电量 MWh", "占全年百分比%"]]
        self.month.extend(
            [[f"{i}月", f"{10 * i:.1f}", f"{i:.2f}", f"{100 * i / 78:.1f}"] for i in range(1, 13)]
        )
        self.month += [["全年", "780", "78.00", "100"], ["年总发电量", "78.00MWh"]]
        self.years = [
            ["年", "组件衰减率（%）", "年发电量（MWh）", "发电利用小时数（h）"],
            ["第1年", "5.00%", "78.00", "1110"],
            ["第2年", "0.70%", "77.46", "1102"],
            ["总计", "-", "155.46MWh", "2212h"],
        ]
        self.balance = [
            [
                "年",
                "组件衰减率(%)",
                "年发电量（MWh）",
                "收益（万元）",
                "收益平衡（万元）",
                "发电利用小时数（h）",
            ],
            ["第1年", "5.00%", "78.00", "5", "-11", "1110"],
            ["第2年", "0.70%", "77.46", "4", "-7", "1102"],
            ["2年总计", "155.46MWh", "9万元"],
        ]
        self.all = [self.month, self.years, self.balance]

    def test_valid_precision_and_arbitrary_table_location(self):
        tree = build([[["目录"]], self.balance, self.month, self.years])
        result = tables.compare(tree, self.info)
        self.assertTrue(result["word_tables_match"])
        self.assertEqual(result["word_months_checked"], 12)
        self.assertEqual(result["word_years_checked"], 2)
        self.assertEqual(result["word_months"][0]["word_mwh"], 1)
        self.assertEqual(result["word_years"][1]["word_minus_xml_mwh"], 0.004)
        self.assertEqual(result["word_lifetime_mwh"], 155.46)
        self.assertEqual(result["word_irradiation_kwh_m2"], 780)

    def test_swapping_months_preserves_total_but_is_rejected(self):
        self.month[1][2], self.month[2][2] = self.month[2][2], self.month[1][2]
        with self.assertRaisesRegex(ValueError, "1月交流发电量"):
            tables.compare(build(self.all), self.info)

    def test_native_capture_checks_supplied_series_before_confirming_export(self):
        totals = dict(self.info, weather_site="样例", capacity_kwp=80.5)
        tree = build(self.all)
        ET.SubElement(
            tree, tables.W + "t"
        ).text = "光伏发电 经济效益分析 减排效益分析 工程地点 样例 首年发电量 装机容量 kWp 80.5"
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "BPV.docx"
            with ZipFile(path, "w") as z:
                z.writestr("[Content_Types].xml", "<Types/>")
                z.writestr("word/document.xml", ET.tostring(tree, encoding="utf-8"))
            result = native_report.verify(path, "BPV", totals)
            self.assertTrue(result["word_tables_match"])
            self.assertEqual(result["word_years_checked"], 2)
            totals["monthly"][5]["irradiation_kwh_m2"] = 1.0
            with self.assertRaisesRegex(ValueError, "6月总辐照量"):
                native_report.verify(path, "BPV", totals)

    def test_invalid_numeric_or_shifted_rows(self):
        for index, row, cell, wrong in [
            (0, 0, 2, "交流发电量kWh"),
            (0, 2, 0, "3月"),
            (0, 6, 1, "63"),
            (0, 2, 2, "2.006"),
            (0, 8, 3, "100"),
            (0, 13, 2, "78.03"),
            (0, 13, 3, "99"),
            (0, 14, 1, "78.01MWh"),
            (1, 0, 2, "年发电量(kWh)"),
            (1, 2, 0, "第1年"),
            (1, 2, 2, "nan"),
            (1, 3, 2, "155.46kWh"),
            (2, 2, 2, "77.45"),
            (2, 1, 1, "5.1%"),
            (2, 1, -1, "0"),
            (2, 3, 1, "155.47MWh"),
            (2, 3, 0, "3年总计"),
        ]:
            data = deepcopy(self.all)
            data[index][row][cell] = wrong
            with self.subTest(wrong=wrong), self.assertRaises(ValueError):
                tables.compare(build(data), self.info)

    def test_partial_coverage_remains_partial(self):
        no_econ = self.info.copy()
        del no_econ["economics"]
        for group, info, count in [
            (self.all, no_econ, 12),
            ([self.month], self.info, 12),
            ([], self.info, 0),
        ]:
            result = tables.compare(build(group), info)
            self.assertFalse(result["word_tables_match"])
            self.assertEqual(result["word_months_checked"], count)
            self.assertEqual(result["word_years_checked"], 0)
            self.assertNotIn("word_years", result)

    def test_duplicate_or_incomplete_table(self):
        for variant in (
            self.all[:2],
            self.all + [self.month],
            self.all + [self.balance],
            [self.years, self.balance[:-1]],
            [self.month[0:12] + self.month[13:]],
        ):
            with self.assertRaises(ValueError):
                tables.compare(build(variant), self.info)

    def test_one_unit_in_last_decimal_of_both_word_rows_is_rejected(self):
        self.years[2][2] = self.balance[2][2] = "77.45"
        with self.assertRaisesRegex(ValueError, "第2年"):
            tables.compare(build(self.all), self.info)


class ProbeEvidence(unittest.TestCase):
    def test_never_return_arbitrary_command_text(self):
        example = '正在输出"参照建筑建筑总碳排放kgCO2_m2_a"，请稍候... \t0.00'
        self.assertEqual(rt.report_stage("CEEB", "LJ_BSBB", example), "ceeb_reference_carbon")
        for m, code, query in [
            ("BPV", "LJ_BSBB", example),
            ("CEEB", "X", example),
            ("CEEB", "LJ_BSBB", example + "其他文字"),
            ("CEEB", "LJ_BSBB", "私人信息"),
        ]:
            self.assertIsNone(rt.report_stage(m, code, query))

    def test_incomplete_probe_cannot_claim_matched_drawing(self):
        for partial in (
            None,
            [],
            {},
            {"idle": 1, "menu": None},
            {"idle": True, "menu": []},
            {"idle": True},
            {"idle": True, "menu": "OtherCommand"},
        ):
            reply = SimpleNamespace(returncode=0, stdout=json.dumps(partial).encode())
            row = {}
            with patch.object(rt.subprocess, "run", return_value=reply):
                rt.busy_probe("CEEB", Path("Local.dwg"), row)
            self.assertNotIn("cad_drawing_match", row)
            self.assertIsNone(row["cad_idle"])

    def test_busy_phrase_only_applies_to_exact_report_profile(self):
        status = {"menu": "LJ_BSBB", "idle": False, "stage": "ceeb_reference_carbon"}
        reply = SimpleNamespace(returncode=0, stdout=json.dumps(status).encode())
        row = {}
        with (
            patch.object(rt.subprocess, "run", return_value=reply),
            patch.dict(b.CAT, CEEB={"actions": {"LJ_BSBB": "碳排专篇"}}),
        ):
            rt.busy_probe("CEEB", Path("Local.dwg"), row)
        self.assertEqual(row["state"], "busy")
        self.assertEqual(row["cad_stage"], status["stage"])
        self.assertEqual(row["cad_stage_source"], "LASTPROMPT")
        self.assertFalse(row["cad_prompt_verified"])
        self.assertIn("插入点", row["next_step"])
        self.assertNotIn("0.00", row["next_step"])
