"""Synthetic BPV export tuples: the three files must agree before charting."""

from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import native_pv as pv
import native_report as reports
import bridge as b
from artifact_tools import validate_file


def data(loss=5, days=365):
    lengths = [31, days - 337, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
    months = "".join(f"<发电量>{d * 24 * (1 - loss / 100) / 1000}</发电量>" for d in lengths)
    return f"""<?xml version="1.0" encoding="GB2312"?>
<工程设置>
<项目设置><工程地点>样例</工程地点></项目设置>
<太阳能资源><气象数据来源>测试</气象数据来源></太阳能资源>
<组件参数><类型数量>1</类型数量><组件类型>
<数量>20</数量><峰值功率>500</峰值功率><首年衰减>{loss}</首年衰减>
</组件类型></组件参数>
<首年逐月辐照量>{"<辐照量>100</辐照量>" * 12}</首年逐月辐照量>
<首年逐月发电量>{months}</首年逐月发电量>
</工程设置>""".encode("gb18030")


class PvTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name).resolve()
        p = patch.multiple(b, BASE=root, CASES=root / "cases")
        p.start()
        self.addCleanup(p.stop)
        self.dwg = b.CASES / "BPV" / "新 01.dwg"
        self.dwg.parent.mkdir(parents=True)
        self.dwg.write_bytes(b"fixture")
        self.xml, self.hours, self.econ = pv.case_files(self.dwg)
        self.xml.parent.mkdir()
        self.xml.write_bytes(data())
        self.hours.write_text("1\n" * 8760, encoding="utf8")

    def test_generation_conventions(self):
        for days in (365, 366):
            self.xml.write_bytes(data(5, days))
            for value, basis in (("1", "before_degradation"), ("0.95", "direct")):
                self.hours.write_text((value + "\n") * 24 * days)
                s = pv.yield_summary(self.dwg.name)
                self.assertFalse(s["simulation_verified"])
                self.assertEqual(s["basis"], basis)
                self.assertAlmostEqual(s["first_year_mwh"], days * 24 * 0.95 / 1000)
                self.assertAlmostEqual(s["capacity_kwp"], 10)
                self.assertEqual(s["months_checked"], 12)
                self.assertEqual(s["monthly"][1]["hours"], (days - 337) * 24)
                self.assertEqual(s["max_delta_kwh"], 0)
        self.assertEqual(validate_file(self.xml, "BPV")["validation"], "xml")
        self.assertRaises(ValueError, validate_file, self.xml, "VENT")

    def test_incomplete_nonfinite_and_month_mismatch(self):
        for fragment in ("", "nan\n", "inf\n", "-1\n", "=1\n", "0\n", "1,1\n"):
            self.hours.write_text("1\n" * 8759 + fragment)
            self.assertRaises(ValueError, pv.read_results, self.dwg)
        self.hours.write_text("0\n" * 8760)
        self.assertRaises(ValueError, pv.read_results, self.dwg)
        self.hours.write_text("1\n" * 8760)
        self.xml.write_bytes(b'<!DOCTYPE x [<!ENTITY a "value">]><x>&a;</x>')
        from defusedxml.common import DTDForbidden

        with self.assertRaises(DTDForbidden):
            pv.read_results(self.dwg)

    def test_distinct_scopes(self):
        self.econ.write_bytes(b"<project/>")
        self.assertRaises(ValueError, pv.read_results, self.dwg)
        self.assertRaises(ValueError, pv.report_match, "国内光伏发电", {})
        self.assertRaises(ValueError, reports.start, "BECH", str(self.dwg), False, False, "excel", "", True)
        self.assertEqual(reports.prerequisite("BPV", reports.PV_ECONOMICS), reports.PV_ECONOMICS)
        self.assertIsNone(reports.prerequisite("VENT", reports.PV_ECONOMICS))

    def test_board_and_report_must_agree(self):
        result = pv.yield_summary(self.dwg.name, export_csv=True, export_board=True)
        self.assertEqual(result["first_year_mwh"], 8.322)
        exported = {Path(p["file"]).name: Path(p["file"]) for p in result["outputs"]}
        self.assertIn("pv.svg", exported)
        self.assertEqual(len(exported["pv_hourly.csv"].read_text(encoding="utf-8-sig").splitlines()), 8761)
        self.assertEqual(len(exported["pv_monthly.csv"].read_text(encoding="utf-8-sig").splitlines()), 13)
        self.assertIn("逐时发电量分布", exported["pv.svg"].read_text(encoding="utf8"))
        self.assertEqual(pv.ET.parse(exported["pv.svg"]).getroot().tag.split("}")[-1], "svg")
        text = "经济效益分析 减排效益分析 工程地点 样例 首年发电量 年总发电量8.32MWh 装机容量 kWp 10 静态投资回收期为未收回"
        self.assertTrue(pv.report_match(text, result)["payback_unrecovered"])
        for a, z in (("8.32", "8.33"), ("样例", "其他"), ("kWp 10", "kWp 20")):
            self.assertRaises(ValueError, pv.report_match, text.replace(a, z), result)

    def test_warning_is_not_automatic_approval(self):
        text = (
            "经济评价指标如下：\r\n投资回收期：0.00年\r\n净现值(NPV)：-10.00万元\r\n内部收益率(IRR)：0.00%\r\n"
            "经济效益评估结果极低，强烈建议重新评估项目可行性。\r\n是否仍要输出报告书？"
        )
        with patch.object(pv, "report_question", return_value=text):
            r = {}
            self.assertFalse(pv.report_allowed(r))
            self.assertEqual(r["economics_warning"]["npv_wan"], "-10.00")
            r["export_despite_pv_warning"] = True
            self.assertTrue(pv.report_allowed(r))
        for q in ("是否仍要输出报告书？", text + "其他", "", text.replace("输出报告书", "修改原文件")):
            self.assertRaises(ValueError, pv.loss_warning, q)

    def test_selection_guards(self):
        self.assertEqual(pv.selection_count(" 找到 393 个，已过滤 92 个 "), 393)
        self.assertEqual(pv.selection_count("找到1个"), 1)
        for prompt in ("找到0个", "找到5个 其他文字", "命令: LJ_RZ_GFFD", "已过滤3个"):
            self.assertRaises(ValueError, pv.selection_count, prompt)

    def test_empty_case_and_site_required(self):
        p = self.dwg.with_name("fresh.dwg")
        p.write_bytes(b"fresh")
        actions = {pv.PV: "光伏发电", pv.ECON: "经济效益", "LJ_RZ_GFBG": "光伏报告"}
        with patch.dict(b.CAT, BPV={"actions": actions, "installed": True}):
            with self.assertRaisesRegex(ValueError, "地点"):
                reports.start("BPV", str(p), calculate=True)
            self.assertRaisesRegex(
                ValueError, "已有成果", reports.start, "BPV", str(self.dwg), False, True, "word", "测试"
            )
            preview = reports.start("BPV", str(p), calculate=True, weather_site="测试")
            self.assertEqual(preview["stages"], [pv.PV, pv.ECON, "LJ_RZ_GFBG"])
            self.assertFalse(preview["export_despite_pv_warning"])
            self.assertFalse(preview["export_verified"])
            actions.pop(pv.ECON)
            self.assertRaises(ValueError, reports.start, "BPV", str(p), False, True, "word", "测试")

    def test_pv_modal_requires_city_and_dataset(self):
        fields = {
            1: [("Button", "★ 精算", True, 0)],
            2: [("ComboBox", "测试", True, None)],
            3: [("Static", "中国气象局", True, None)],
        }
        self.assertEqual(pv.generation_settings(fields, "测试")[1], 1)
        self.assertRaises(ValueError, pv.generation_settings, fields, "其他")
        fields[4] = [("Button", "彩图输出", True, 1)]
        self.assertRaises(ValueError, pv.generation_settings, fields, "测试")
        fields.pop(4)
        fields.pop(3)
        self.assertRaises(ValueError, pv.generation_settings, fields, "测试")

    def test_finance_inputs_and_first_year(self):
        eco = """<经济效益><计算设置><组件占比>50</组件占比><贴现率>6</贴现率>
            <贷款参数><贷款利率>4</贷款利率><贷款比例>70</贷款比例>
            <贷款年限>15</贷款年限><还款方式>等额本息</还款方式></贷款参数>
            <运维单价>0.05</运维单价></计算设置>
            <计算输出><年发电量><发电量>8322</发电量></年发电量></计算输出></经济效益>"""
        self.econ.write_text(eco, encoding="utf8")
        totals = pv.read_results(self.dwg, True)[0]
        self.assertEqual(totals["economics"]["generation_kwh"], [8322])
        expected = totals["economics"]["settings"]
        self.assertEqual(expected["rate_percent"], 4)
        self.assertEqual(expected["discount_percent"], 6)
        self.assertRaisesRegex(
            ValueError, "原生回读", pv.read_results, self.dwg, True, dict(expected, rate_percent=6)
        )
        self.econ.write_text(eco.replace("8322", "7500"), encoding="utf8")
        self.assertRaisesRegex(ValueError, "首年发电量", pv.read_results, self.dwg, True)


if __name__ == "__main__":
    unittest.main()
