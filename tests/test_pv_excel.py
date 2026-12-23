"""No workbook fixture or vendor template is required. Build the six cell matrices in memory."""

import json
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import pv_excel as x
import pv_excel_export as exp


def tables():
    a, g, y, e, c, p = data = [
        [[None for j in range(n)] for i in range(m)]
        for m, n in ((84, 5), (40, 7), (40, 13), (9, 8), (2, 10), (3, 25))
    ]
    a[0][0] = "光伏组件发电项目产能预估报告书"
    a[4][:2] = ["地点", "样例市"]
    a[9][:4] = ["组件数量", 100, None, "10.0 kW"]
    a[16][2] = "交流发电量MWh"
    for i in range(12):
        a[17 + i][:4] = [f" {i + 1}月", 123, 1, 8.3]
    a[29][:4] = ["全年", 1476, 12.0, 100.0]
    a[30][:2] = ["年总发电量", 12.0]
    for sheet in (g, y):
        sheet[1][2] = "10 kW"
        sheet[1][4] = 12.0
        sheet[3][3] = "发电量（MWh）"
        for i in range(25):
            sheet[4 + i][1:5] = [i + 1, 0.0, 12.0, 1200]
        sheet[29][3] = 300
    for i in range(25):
        y[4 + i][4:7] = [1.0, i - 29.0, 1200]
    y[1][12] = 30
    y[3][4:6] = ["年收益（万元）", "累计收益（万元）"]
    y[29][4] = 25
    y[33][3] = 25
    y[33][6] = -5.0
    y[33][9] = 4.0
    y[34][1:10] = ["NPV（万元）", None, -10.0, "IRR", None, "--", "静态投资回收期(年)", None, "未收回"]
    e[2][1:7] = ["发电量", None, None, 12.0, 300.0, "MWh"]
    for k in range(3, 8):
        e[k][1:7] = ["CO₂" if k == 5 else "其它", 0.5, "kg/kWh", 6.0, 150.0, "吨"]
    c[0][0] = "序号"
    c[0][4] = "功率(Wp)"
    c[1] = [1, "默认组件", "种类", 100.0, 100.0, 5.0, None, None, 0.0, 0.0]
    p[0] = ["时刻"] + [str(i + 1) for i in range(24)]
    p[1] = ["上网单价(元)"] + [0.5] * 24
    p[2] = ["市网单价(元)"] + [1] * 24
    return data


class PairedSheets(unittest.TestCase):
    def test_all_six(self):
        info = x.info_from_rows(tables())
        self.assertEqual(info["total_mwh"], 300.0)
        self.assertEqual(info["co2_t"], 150.0)
        self.assertEqual(info["payback_raw"], "未收回")
        self.assertEqual(len(info["prices"]), 24)

    def test_incompatible_or_modified(self):
        for i, r, c, val in [
            (0, 17, 0, "2月"),
            (0, 18, 3, 1.0),
            (0, 19, 1, float("nan")),
            (0, 17, 2, 2.0),
            (0, 9, 3, "2 kW"),
            (0, 9, 1, True),
            (1, 4, 1, 2),
            (1, 7, 3, 0.0),
            (1, 8, 4, None),
            (1, 29, 3, 299.0),
            (2, 9, 3, 80),
            (2, 5, 6, 800),
            (2, 5, 4, float("inf")),
            (2, 34, 9, 0),
            (2, 34, 6, "0.00"),
            (3, 2, 5, 25),
            (3, 5, 3, "g/kWh"),
            (3, 5, 5, 500),
            (4, 1, 3, 100.5),
            (4, 1, 4, 0.0),
            (5, 0, 2, "3"),
            (5, 1, 23, "invalid"),
            (5, 2, 3, None),
        ]:
            data = tables()
            data[i][r][c] = val
            with self.subTest(sheet=i, row=r, col=c), self.assertRaises(ValueError):
                x.info_from_rows(data)

    def test_extra_sheet_and_size(self):
        data = tables()
        for bad in [data[:5], data + [data[1]], [data[0] * 20] + data[1:]]:
            with self.assertRaises(ValueError):
                x.info_from_rows(bad)

    def test_regenerated_chart_and_year_table(self):
        result = x.info_from_rows(tables())
        with TemporaryDirectory() as a, TemporaryDirectory() as b:
            files = exp.products(Path(a), result)
            self.assertEqual(files, exp.products(Path(b), result))
            self.assertIn("pv_finance.svg", files)
            self.assertEqual(len((Path(a) / "pv_annual.csv").read_text("utf-8-sig").splitlines()), 26)
            self.assertIn("未收回", (Path(a) / "pv_finance.svg").read_text("utf8"))

    def test_not_a_native_book(self):
        with TemporaryDirectory() as a:
            f = Path(a) / "a.xls"
            f.write_bytes(b"not an OLE file")
            with self.assertRaises((ValueError, OSError)):
                x.read(f)

    def test_source_comparison(self):
        with TemporaryDirectory() as root:
            d = Path(root).resolve() / "Project.dwg"
            project, hourly, economics = x.pv.case_files(d)
            project.parent.mkdir()
            project.write_text(
                "<工程设置><组件参数><组件类型><数量>100</数量><峰值功率>100</峰值功率><每瓦成本>5</每瓦成本><首年衰减>0</首年衰减><其它年衰减>0</其它年衰减></组件类型></组件参数></工程设置>",
                "utf8",
            )
            hourly.write_bytes(b"raw")
            economics.write_text(
                "<经济效益><计算设置><电价>"
                + "<上网>0.5</上网><市网>1</市网>" * 24
                + "</电价></计算设置><计算输出><年经济收益>"
                + "<上网>10000</上网><自用>0</自用>" * 25
                + "</年经济收益><NPV>-100000</NPV><项目总投资>300000</项目总投资><贷款利息>40000</贷款利息><回收期>0</回收期><IRR>0</IRR></计算输出></经济效益>",
                "utf8",
            )
            result = dict(
                weather_site="样例市",
                modules=100,
                word_tables_match=True,
                word_months_checked=12,
                word_years_checked=25,
                hourly_verified=True,
                capacity_kwp=10,
                word_lifetime_mwh=300,
                first_year_mwh=12,
                monthly=[dict(month=i + 1, first_year_mwh=1, irradiation_kwh_m2=123) for i in range(12)],
                economics=dict(generation_kwh=[12000] * 25),
                payback_unrecovered=True,
                sources={p.name: x.pv.h.digest(p) for p in (project, hourly, economics)},
            )
            self.assertTrue(x.compare(x.info_from_rows(tables()), d, result)["source_agreement"])
            for part, key in [
                ("components", "cost_per_watt"),
                ("prices", "purchase_yuan"),
                ("years", "revenue_wan"),
                ("months", "irradiation_kwh_m2"),
                ("years", "mwh"),
            ]:
                item = x.info_from_rows(tables())
                item[part][-1][key] += 1.0
                with self.subTest(part=part, key=key), self.assertRaises(ValueError):
                    x.compare(item, d, result)
            hourly.write_bytes(b"changed")
            with self.assertRaises(ValueError):
                x.compare(x.info_from_rows(tables()), d, result)


class Binding(unittest.TestCase):
    def test_process_and_data_pin(self):
        a = dict(window=[5.0, 10.0], report_run="0" * 32)
        who = dict(pid=142, born=7.0)
        key = exp.bound_key(a, who, "1" * 64, False)
        for item in [
            dict(pid=0, born=7),
            dict(pid=1, born=11),
            dict(pid=1, born=4),
            None,
            dict(pid=True, born=8),
        ]:
            with self.assertRaises(ValueError):
                exp.bound_key(a, item, "1" * 64, False)
        self.assertNotEqual(key, exp.bound_key(a, who, "1" * 64, True))
        self.assertNotEqual(key, exp.bound_key(a, who, "0" * 64, False))
        self.assertNotEqual(key, exp.bound_key(a, dict(pid=231, born=7), "1" * 64, False))

    def test_pending_and_missing_result(self):
        with TemporaryDirectory() as f, patch.object(exp.b, "BASE", Path(f).resolve()):
            rec = dict(run="c" * 32, ended=time.time() - 2.0)
            self.assertEqual(exp.linked(rec)["state"], "working")
            rec["ended"] -= 500
            self.assertEqual(exp.linked(rec)["state"], "unconfirmed")

    def test_preserve_word_on_office_timeout(self):
        with TemporaryDirectory() as f, patch.object(exp, "bounded", side_effect=TimeoutError):
            folder = Path(f)
            doc = folder / "BPV.docx"
            doc.write_bytes(b"saved")
            exp.automatic(folder, "c" * 32)
            reply = json.loads((folder / "pv_workbook.json").read_bytes())
            self.assertEqual(reply["state"], "unconfirmed")
            self.assertEqual(doc.read_bytes(), b"saved")

    def test_validate_before_opening_office(self):
        with patch("subprocess.run") as run:
            for opts in [
                dict(run="../bad"),
                dict(run="a" * 32, origin="bad"),
                dict(run="a" * 32, include_native=2),
                dict(run="a" * 32, expected="local/path"),
            ]:
                with self.assertRaises(ValueError):
                    exp.bounded(**opts)
            run.assert_not_called()
