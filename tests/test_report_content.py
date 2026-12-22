"""Only synthetic OOXML is used. No project or vendor documents are distributed."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from xml.sax.saxutils import escape
from zipfile import ZipFile

import native_report as reports
import report_content as content


def table(rows):
    body = "<w:tbl>"
    for row in rows:
        body += "<w:tr>"
        for val in row:
            body += "<w:tc><w:p><w:r><w:t>" + escape(val) + "</w:t></w:r></w:p></w:tc>"
        body += "</w:tr>"
    return body + "</w:tbl>"


def comparison(design="12.50", reference="16.88"):
    return [
        ["类别", "设计建筑碳排放量 kgCO₂/(㎡·a)", "参照建筑碳排放量kgCO2(/㎡·a)"],
        ["用电", "3.8", "10.0"],
        ["碳排放合计kgCO2/(m²·a)", design, reference],
    ]


def doc(p, body="", title="建筑碳排放报告书"):
    heading = title + "示例项目未用于实际工程" * 13
    xml = f'<w:document xmlns:w="{content._W[1:-1]}"><w:body><w:p><w:r><w:t>{heading}</w:t></w:r></w:p>{body}</w:body></w:document>'
    with ZipFile(p, "w") as f:
        f.writestr("[Content_Types].xml", "<Types/>")
        f.writestr("word/document.xml", xml)


class ReportContent(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        self.enterContext(patch.object(content, "SUITE", root))
        self.sys = root / "CEEB2025" / "sys" / "ste"
        self.sys.mkdir(parents=True)
        self.path = root / "report.docx"
        self.addCleanup(content._template.cache_clear)

    def test_cleared_templates_of_another_name_and_layout(self):
        ref = self.sys / "blank.dotx"
        doc(ref, table(comparison()))
        doc(self.path, table(comparison()), title="建 筑 碳 排 放 报 告 书")
        with self.assertRaisesRegex(ValueError, "模板"):
            reports.verify(self.path, "CEEB")
        doc(ref, table(comparison("", "")), "另一套模板")
        v = reports.verify(self.path, "CEEB")
        self.assertEqual(v["templates_compared"], 1)
        self.assertFalse(v["template_scan_incomplete"])

    def test_generic_blank_with_title(self):
        library = content.SUITE / "DALI2025" / "sys"
        library.mkdir(parents=True)
        doc(library / "part.docx", title="采光分析")
        doc(self.path, title="采光分析")
        with self.assertRaisesRegex(ValueError, "模板"):
            reports.verify(self.path, "DALI")

    def test_unsupported_install_does_not_grant_template_check(self):
        doc(self.path, table(comparison()))
        (self.sys / "broken.dotx").write_bytes(b"not a document")
        v = reports.verify(self.path, "CEEB")
        self.assertTrue(v["template_scan_incomplete"])
        self.assertEqual(v["templates_skipped"], 1)
        self.assertEqual(v["templates_compared"], 0)

    def test_reference_and_design_are_distinct(self):
        doc(self.path, table(comparison()), "建筑节能运行降碳报告书")
        x = reports.verify(self.path, "CEEB")
        self.assertEqual(x["carbon_totals"], {"design_kgco2_m2_a": 12.5, "reference_kgco2_m2_a": 16.88})
        self.assertNotIn("simulation_verified", x)

    def test_wrong_unit_column_order_missing_or_duplicate(self):
        base = comparison()
        for rows in (
            [base[0], base[1]],
            [base[0], base[2], base[2]],
            [base[0][::-1], base[1], base[2]],
            [[base[0][0], base[0][1], "参照建筑碳排放量(tCO2)"], base[1], base[2]],
            [base[0], base[1], [*base[2], "33.5"]],
        ):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                doc(self.path, table(rows))
                reports.verify(self.path, "CEEB")

    def test_zero_reference_is_flagged_with_no_ratio(self):
        doc(self.path, table(comparison("0.17", "0.00")))
        amounts = reports.verify(self.path, "CEEB")["carbon_totals"]
        self.assertTrue(amounts["review_reference"])
        self.assertEqual(amounts["reference_kgco2_m2_a"], 0)
        self.assertFalse(any("ratio" in k for k in amounts))

    def test_ambiguous_unfilled_and_unlabelled_totals(self):
        for value in (
            "",
            " ",
            "待计算",
            "-",
            "Infinity",
            "NaN",
            "3.5kg",
            "1,2.23",
            "10%",
            "2e3",
            "1.00+2.00",
        ):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "合计"):
                doc(self.path, table(comparison("12", value)))
                reports.verify(self.path, "CEEB")
        doc(self.path, table([["碳排放合计", "2.00", "3.00"]]))
        with self.assertRaisesRegex(ValueError, "未识别"):
            reports.verify(self.path, "CEEB")

    def test_operation_total_not_mixed_with_intensity(self):
        op = table([["类别", "耗电量", "碳排放量（tCO₂）"], ["建筑运行碳排放合计", "1,234.500"]])
        doc(self.path, op + table(comparison()))
        amounts = reports.verify(self.path, "CEEB")["carbon_totals"]
        self.assertEqual(amounts["operational_tco2"], 1234.5)
        self.assertEqual(amounts["design_kgco2_m2_a"], 12.5)
        doc(self.path, op + op)
        with self.assertRaisesRegex(ValueError, "多张"):
            reports.verify(self.path, "CEEB")

    def test_duplicate_or_hidden_values(self):
        good = table(comparison())
        for bad in (good + good, good.replace("16.88", "16</w:t><w:vanish/><w:t>.88")):
            with self.subTest(bad=bad[:20]), self.assertRaises(ValueError):
                doc(self.path, bad)
                reports.verify(self.path, "CEEB")

    def test_independent_numbers_not_concatenated(self):
        good = table(comparison())
        for text in ("1 6.88", "1</w:t><w:br/><w:t>6.88", "1</w:t></w:r></w:p><w:p><w:r><w:t>6.88"):
            doc(self.path, good.replace("16.88", text))
            with self.assertRaisesRegex(ValueError, "合计"):
                reports.verify(self.path, "CEEB")
