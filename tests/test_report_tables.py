"""Test the Word receipt to CSV to offline delivery path with an isolated drawing."""

from __future__ import annotations

import csv
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

import bridge as b
import delivery
import handoff as h
import native_history
import report_tables as tables
from word_grid import W


class ReportTables(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.multiple(b, BASE=base, CASES=base / "cases", BUS=base / "exchange"))
        self.rid = "f" * 32
        self.dwg = b.CASES / "SUN" / "样例" / "测试.dwg"
        self.dwg.parent.mkdir(parents=True)
        self.dwg.write_bytes(b"source")
        self.path = base / "studies" / self.rid / "SUN.docx"
        self.path.parent.mkdir(parents=True)
        self.first = (
            "<w:tbl><w:tblGrid><w:gridCol/><w:gridCol/></w:tblGrid>"
            '<w:tr><w:tc><w:tcPr><w:vMerge w:val="restart"/></w:tcPr>'
            "<w:p><w:r><w:t>私人标题</w:t></w:r></w:p></w:tc>"
            "<w:tc><w:p><w:r><w:t>=1+2</w:t></w:r></w:p></w:tc></w:tr>"
            "<w:tr><w:tc><w:tcPr><w:vMerge/></w:tcPr>"
            "<w:p><w:r><w:t>续行文字</w:t></w:r></w:p></w:tc>"
            "<w:tc><w:p><w:r><w:t>-1.25</w:t></w:r></w:p></w:tc></w:tr></w:tbl>"
        )
        self.second = self.first.replace("私人标题", '带"引号"和,逗号')
        self.write(self.first + self.second)

    def write(self, body):
        with ZipFile(self.path, "w") as z:
            z.writestr("[Content_Types].xml", "<Types/>")
            z.writestr(
                "word/document.xml",
                f'<w:document xmlns:w="{W[1:-1]}"><w:body>'
                "<w:p><w:r><w:t>日照分析"
                + "样例" * 80
                + "</w:t></w:r></w:p>"
                + body
                + "</w:body></w:document>",
            )
        b.save(
            self.path.parent / "report.json",
            {
                "run": self.rid,
                "module": "SUN",
                "format": "word",
                "state": "exported",
                "export_verified": True,
                "drawing": str(self.dwg),
                "drawing_sha256": h.digest(self.dwg),
                "report": {
                    "path": str(self.path),
                    "bytes": self.path.stat().st_size,
                    "sha256": h.digest(self.path),
                },
            },
        )

    def test_default_preview_never_includes_cell_text(self):
        with patch("socket.create_connection", side_effect=AssertionError("offline")):
            data = tables.export(self.rid)
        self.assertEqual(data["state"], "preview")
        self.assertEqual(data["count"], 2)
        self.assertEqual(data["cells"], 8)
        self.assertEqual(data["continued_with_text"], 2)
        self.assertEqual(data["sample"], [])
        self.assertNotIn("私人标题", str(data))
        self.assertFalse((b.BASE / "exports").exists())

    def test_explicit_rows_return_only_the_selected_table(self):
        data = tables.export(self.rid, [2], preview_rows=1)
        self.assertEqual(data["sample"][0]["values"], [['带"引号"和,逗号', "=1+2"]])
        self.assertTrue(data["sample"][0]["more_rows"])
        self.assertFalse(data["sample"][0]["clipped"])
        self.assertEqual(data["body_tables"], 2)
        self.assertEqual(data["count"], 1)

    def test_clipped_rows_are_labelled(self):
        self.write(self.first.replace("私人标题", "蔚" * 90))
        sample = tables.export(self.rid, [1], preview_rows=2)["sample"][0]
        self.assertTrue(sample["clipped"])
        self.assertEqual(len(sample["values"][0][0]), 80)

    def test_grid_keeps_blank_positions_and_ignores_continuation_text(self):
        data = tables.export(self.rid, [2, 1], layout="grid", execute=True)
        self.assertEqual([f["number"] for f in data["files"]], [1, 2])
        self.assertTrue(all(f["escaped"] == 1 for f in data["files"]))
        with (Path(data["folder"]) / data["files"][0]["file"]).open(encoding="utf-8-sig", newline="") as f:
            self.assertEqual(list(csv.reader(f)), [["私人标题", "'=1+2"], ["", "-1.25"]])
        packet = delivery.create([data["export_id"]], execute=True)
        self.assertEqual(packet["counts"]["files"], 2)

    def test_cells_keep_positions_binding_and_measurable_archive(self):
        sums = tables.export(self.rid)
        data = tables.export(self.rid, expected_word_sha256=sums["word_sha256"], execute=True)
        self.assertFalse(data["simulation_verified"])
        self.assertEqual(data["files"], sums["files"])
        folder = Path(data["folder"])
        with (folder / data["files"][0]["file"]).open(encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), 8)
        self.assertEqual(rows[0]["跨行"], "2")
        self.assertEqual(rows[2]["合并起始行"], "1")
        self.assertEqual(rows[2]["纵向续格"], "1")
        self.assertEqual(rows[2]["正文文本"], "续行文字")
        self.assertEqual(rows[1]["文本已加前缀"], "1")
        self.assertEqual(rows[1]["正文文本"], "'=1+2")
        self.assertEqual(rows[4]["正文文本"], '带"引号"和,逗号')
        hist = native_history.search(module="SUN", view="candidate", kind="tables", related=self.rid)
        self.assertEqual(hist["total"], 1)
        self.assertEqual(hist["items"][0]["id"], data["export_id"])
        packet = delivery.create([data["export_id"]], execute=True)
        self.assertTrue(delivery.check(packet["run"], packet["zip_sha256"])["verified"])
        html = Path(packet["index"]).read_text("utf8")
        self.assertIn("报告正文表格", html)
        self.assertNotIn("私人标题", html)
        self.assertNotIn("私人标题", (folder / "tables.json").read_text("utf8"))

    def test_edited_csv_and_receipt_still_cannot_pass_against_original(self):
        data = tables.export(self.rid, execute=True)
        folder = Path(data["folder"])
        file = folder / "tables.json"
        row = b.read(file)
        path = folder / row["files"][0]["file"]
        path.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            delivery.create([data["export_id"]])
        row["files"][0].update(sha256=h.digest(path), bytes=7)
        b.save(file, row)
        with self.assertRaisesRegex(ValueError, "表格与源文稿"):
            delivery.create([data["export_id"]])

    def test_inline_text_is_explicit_escaped_and_bound_to_the_preview(self):
        self.write(
            "<w:p><w:r><w:t>表 7 热舒适</w:t></w:r></w:p>"
            + self.first.replace("私人标题", "&lt;script&gt;alert(1)&lt;/script&gt;")
        )
        result = tables.export(self.rid, execute=True)
        ids = [result["export_id"]]
        default = delivery.create(ids)
        view = delivery.create(ids, include_table_text=True)
        self.assertTrue(view["include_table_text"])
        self.assertNotIn("热舒适", str(view))
        self.assertNotEqual(default["plan_sha256"], view["plan_sha256"])
        with self.assertRaises(ValueError):
            delivery.create(ids, expected_plan_sha256=default["plan_sha256"], include_table_text=True)
        packet = delivery.create(
            ids, execute=True, expected_plan_sha256=view["plan_sha256"], include_table_text=True
        )
        html = Path(packet["index"]).read_text("utf8")
        self.assertIn("表 7 热舒适", html)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html)
        self.assertNotIn("<script", html)
        self.assertNotIn("续行文字", html)
        self.assertIn('rowspan="2"', html)
        self.assertNotIn("热舒适", Path(packet["manifest"]).read_text("utf8"))
        self.assertTrue(delivery.check(packet["run"], packet["zip_sha256"])["verified"])

    def test_inline_needs_tables_and_has_a_strict_page_limit(self):
        from table_view import render_tables

        data = tables.export(self.rid, execute=True)
        with self.assertRaisesRegex(ValueError, "导出编号"):
            delivery.create([self.rid], include_table_text=True)
        with (
            patch("table_view.render_tables", side_effect=lambda values, _: render_tables(values, 16)),
            self.assertRaisesRegex(ValueError, "首页容量"),
        ):
            delivery.create([data["export_id"]], include_table_text=True)

    def test_changed_source_or_drawing_is_refused(self):
        data = tables.export(self.rid, execute=True)
        self.write(self.second)
        with self.assertRaises(ValueError):
            delivery.create([data["export_id"]])
        self.dwg.write_bytes(b"new")
        with self.assertRaises(ValueError):
            tables.export(self.rid)

    def test_invalid_selection_or_hash_writes_nothing(self):
        bad = [
            {"numbers": []},
            {"numbers": [True]},
            {"numbers": [1, 1]},
            {"numbers": [3]},
            {"numbers": [0]},
            {"numbers": [1], "preview_rows": True},
            {"numbers": [1], "preview_rows": 6},
            {"preview_rows": 1},
            {"layout": "xlsx"},
            {"expected_word_sha256": "0" * 64},
            {"expected_word_sha256": None},
        ]
        for params in bad:
            with self.subTest(args=params), self.assertRaises(ValueError):
                tables.export(self.rid, **params)
        with self.assertRaises(ValueError):
            tables.export(self.rid, [1], preview_rows=1, execute=True)
        self.assertFalse((b.BASE / "exports").exists())

    def test_no_table_does_not_create_empty_output(self):
        self.write("")
        self.assertEqual(tables.export(self.rid)["count"], 0)
        with self.assertRaises(ValueError):
            tables.export(self.rid, execute=True)
        self.assertFalse((b.BASE / "exports").exists())

    def test_failure_does_not_publish_partial_receipt(self):
        with patch.object(tables, "_MAX_CSV", 10), self.assertRaises(ValueError):
            tables.export(self.rid, execute=True)
        with patch.object(b, "save", side_effect=OSError("disk")), self.assertRaises(OSError):
            tables.export(self.rid, execute=True)
        self.assertEqual(list((b.BASE / "exports").iterdir()), [])

    def test_formula_like_text_is_quoted_but_signed_numbers_remain_numeric(self):
        for text in ("=1+2", "＠x", "@sum()", "　+CMD", "-2+3", "\ufeff=1", "\t-1", "\n42", "\u200b=3"):
            self.assertEqual(tables.escape_cell(text), ("'" + text, 1))
        for text in ("-2", "-2.13e+9", "+.5", "", "-9.5%", "'raw", "材料A"):
            self.assertEqual(tables.escape_cell(text), (text, 0))
