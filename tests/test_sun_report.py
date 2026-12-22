"""Synthetic SUN tables, CAD event transcripts, OOXML and export receipts. No CAD required."""

from __future__ import annotations

import base64
import csv
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from xml.sax.saxutils import escape
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bridge as b
import delivery
import handoff as h
import native_params
import native_report
import native_sun
import sun_profile as profile
import sun_review as review
import sun_tables as data

TITLE = "南院 & 西院"
CAPTION = TITLE + "日照分析结果统计"
SHADE = ["遮挡关系表", "被遮挡建筑", "遮挡物建筑", "1#", "商业楼", "2#", "1#,商业楼"]
UNITS = [
    CAPTION,
    *data.COLUMNS,
    "1#",
    "3",
    "2",
    "6",
    "5",
    "1",
    "7/10=70%",
    "2#",
    "2",
    "2",
    "4",
    "2",
    "2",
    "合计",
    "10",
    "7",
    "3",
]
HOURS = [
    "日照时数",
    "总户数",
    "比例",
    "栋号",
    "户数",
    "≥3小时",
    "7",
    "70%",
    "1#",
    "5",
    "2#",
    "2",
    "2~3小时",
    "1",
    "10%",
    "1#",
    "1",
    "1~2小时",
    "1",
    "10%",
    "2#",
    "1",
    "不足1小时",
    "1",
    "9%",
    "2#",
    "1",
    "不满足要求",
    "3",
    "30%",
    "1#",
    "1",
    "2#",
    "2",
    "总计",
    "10",
    "100%",
]
TABLES = [SHADE, HOURS, UNITS]


def snap(rows=TABLES):
    lines = ["GBSSUN1"]
    for i, table in enumerate(rows, 1):
        lines.append(f"S\tA{i}\t0.0000\t0.0000\t30.0000\t32.0000")
        for val in table:
            lines.append("T\t1.0000\t2.0000\t" + base64.b64encode(val.encode()).decode())
    return ("\n".join(lines) + "\n").encode("ascii")


def make_doc(word, project=TITLE, passed="5", edge="商业楼"):
    def table(rows):
        return (
            "<w:tbl>"
            + "".join(
                "<w:tr>"
                + "".join("<w:tc><w:p><w:r><w:t>" + escape(val) + "</w:t></w:r></w:p></w:tc>" for val in row)
                + "</w:tr>"
                for row in rows
            )
            + "</w:tbl>"
        )

    body = table([["项目名称:", project + "(章)"]]) + table(
        [
            data.COLUMNS + [""],
            ["1#", "3", "2", "6", passed, "1", "7/10=70%", ""],
            ["2#", "2", "2", "4", "2", "2", "", ""],
            ["合计", "", "", "10", "7", "3", "", ""],
            [""] * 8,
        ]
    )
    body += table([["被遮挡建筑", "遮挡物建筑"], ["1#", edge], ["2#", "1#,商业楼"]])
    note = "日照分析报告。分析软件：日照分析Sun2020 分析标准：城市名称：经度： 9.1日照情况：9.2日照情况："
    doc = '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
    doc += (
        "<w:p><w:r><w:t>"
        + escape(CAPTION)
        + "</w:t></w:r></w:p>"
        + body
        + "<w:p><w:r><w:t>"
        + note
        + "</w:t></w:r></w:p></w:body></w:document>"
    )
    with ZipFile(word, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("word/document.xml", doc)


class SourceTests(unittest.TestCase):
    def test_decoded_five_labels_four_disjoint_bands(self):
        v = data.parse(snap())
        self.assertEqual((v["units"], v["passed"], v["failed"]), (10, 7, 3))
        self.assertEqual(v["review_percent"], ["不足1小时"])
        self.assertEqual(v["buildings"]["2#"]["bins"], [2, 0, 1, 1, 2])
        self.assertEqual(sum(i["units"] for i in v["bands"][:4]), 10)
        self.assertEqual(v["bands"][3]["percent"], 10.0)
        self.assertEqual(data.percentage(1, 8, 0), 13.0)
        self.assertEqual(data.percentage(2, 1080, 2), 0.19)

    def test_missing_duplicate_or_unknown_table(self):
        for group in [
            TABLES[:-1],
            [SHADE, SHADE, UNITS],
            TABLES + [UNITS],
            [SHADE, ["?"], UNITS],
            [SHADE, [], UNITS],
        ]:
            with self.subTest(group=len(group)), self.assertRaises(ValueError):
                data.parse(snap(group))

    def test_malformed_encoded_source(self):
        good = snap()
        for bad in [
            b"",
            b"\xff",
            good.replace(b"A3", b"A2"),
            good.replace(b"30.0000", b"0.0000"),
            good + b"T\t1.0000\t1.0000\t!!!\n",
            good.replace(b"GBSSUN1", b"GBSSUN2"),
        ]:
            with self.assertRaises(ValueError):
                data.parse(bad)

    def test_bad_totals(self):
        for i, k, x in [
            (2, 11, "-1"),
            (2, 12, "4"),
            (2, 15, "1#"),
            (2, -1, "2"),
            (2, 14, "7/10=80%"),
            (1, 8, "3#"),
            (1, 9, "4"),
            (1, 7, "130%"),
            (1, -2, "11"),
        ]:
            changed = [list(row) for row in TABLES]
            changed[i][k] = x
            with self.subTest(k=k, x=x), self.assertRaises(ValueError):
                data.parse(snap(changed))

    def test_shading_direction_and_csv_input(self):
        for text in ["2#", "1#,1#", "1#,=cmd", "-1", "商业楼,"]:
            with self.subTest(text=text), self.assertRaises(ValueError):
                data.parse(snap([SHADE[:-1] + [text], HOURS, UNITS]))

    def test_profile_field_allowlist_and_conflict(self):
        given = {"project": TITLE, "address": "北街"}
        self.assertEqual(profile.plan({"project": TITLE, "address": ""}, given), {"address": "北街"})
        with self.assertRaises(ValueError):
            profile.plan({"project": "其他", "address": ""}, given)
        with self.assertRaises(ValueError):
            profile.plan({"project": "", "address": ""}, {})
        with self.assertRaises(ValueError):
            profile.validate("VENT", given)
        for item in [{"name": "张"}, {"address": "1\n2"}, {"project": "a" * 81}, {"project": False}]:
            with self.assertRaises(ValueError):
                profile.validate("SUN", item)

    def test_all_three_prompt_guards(self):
        self.assertTrue(native_sun.previous(0, "命令: LJ_RZ_RZBG"))
        for j in (1, 2):
            msg = "请选择" + data.NAMES[j - 1] + "<退出>:"
            self.assertTrue(native_sun.previous(j, msg))
            self.assertFalse(native_sun.previous(3 - j, msg))
        for unknown in ("", "命令: INSERT", "请选择对象:", "命令: LJ_RZ_RZBG_1"):
            self.assertFalse(native_sun.previous(0, unknown))

    def test_wcs_modelspace_and_units(self):
        o = Mock()
        db = {"UCSORG": (0, 0, 0), "UCSXDIR": (1, 0, 0), "UCSYDIR": (0, 1, 0), "TILEMODE": 1, "INSUNITS": 0}
        o.GetVariable.side_effect = db.__getitem__
        native_sun.world(o, 0)
        db["INSUNITS"] = 4
        native_sun.world(o, 4)
        with self.assertRaises(ValueError):
            native_sun.world(o, 0)
        db["TILEMODE"] = 0
        with self.assertRaises(ValueError):
            native_sun.world(o, 4)

    def test_selection_is_derived_from_native_entity(self):
        doc = Mock()
        sheet = doc.HandleToObject.return_value
        sheet.GetBoundingBox.return_value = ([0, 0, 0], [30, 32, 0])
        sheet.Handle = "A1"
        sheet.ObjectName = "TDbSheet"
        sheet.Visible = True
        sheet.Layer = "建筑-文字"
        sheet.CellTextCont = "被遮挡建筑"
        sheet.CellCol = sheet.CellRow = 1
        meta = data.parse(snap())["sheets"]["shade"]
        self.assertEqual(native_sun.sheet_point(doc, meta, "shade"), "0.000000,32.000000")
        for name, value in [
            ("Handle", "B"),
            ("Visible", False),
            ("CellRow", 2),
            ("CellTextCont", "楼号"),
            ("Layer", "0"),
        ]:
            with patch.object(sheet, name, value), self.assertRaises(ValueError):
                native_sun.sheet_point(doc, meta, "shade")


class ReportTests(unittest.TestCase):
    def setUp(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.multiple(b, BASE=home, CASES=home / "cases", BUS=home / "exchange"))
        self.enterContext(patch.object(native_params, "ROOT", home / "studies"))
        self.runid = "a" * 32
        self.root = home / "studies" / self.runid
        self.root.mkdir(parents=True)
        self.path = home / "cases" / "SUN" / "试验" / "日照.dwg"
        self.path.parent.mkdir(parents=True)
        self.path.write_bytes(b"dwg fixture")
        self.src = self.path.with_suffix(".sun-tables-" + "1" * 32 + ".txt")
        self.src.write_bytes(snap())
        self.summary = data.read_file(self.src)
        self.trace = self.src.with_suffix(".evt")
        self.lines = data.events(self.summary["sheets"])
        self.trace.write_text("\n".join(self.lines) + "\n", "ascii")
        self.word = self.root / "SUN.docx"
        make_doc(self.word)
        self.rec = {
            "run": self.runid,
            "module": "SUN",
            "command": "LJ_RZ_RZBG",
            "state": "exported",
            "export_verified": True,
            "calculate": False,
            "format": "word",
            "drawing": str(self.path),
            "drawing_sha256": h.digest(self.path),
            "sun_snapshot": self.src.name,
            "sun_summary": self.summary,
            "sun_overview": {"project": TITLE},
            "sun_trace_sha256": h.digest(self.trace),
            "sun_plugin_sha256": "e" * 64,
            "sun_insunits": 0,
            "cover_accepted": True,
        }
        evidence = native_report.verify(self.word, "SUN")
        data.confirm(self.path, self.rec, evidence)
        self.rec["report"] = evidence
        for step in review.STEPS:
            (self.root / (step + ".once")).touch()
        b.save(self.root / "report.json", self.rec)

    def test_issues_preserved(self):
        r = review.analysis(self.runid)
        self.assertEqual(r["shade_links"], 3)
        self.assertEqual(r["pass_percent"], 70)
        self.assertEqual(len(r["warnings"]), 5)
        self.assertIn("Sun2020", review.notice(r))
        self.assertNotIn("export_id", r)
        self.assertFalse(r["calculation_performed"] or r["simulation_verified"])

    def test_trace_checks_prompt_and_confirmed_object(self):
        for i, x in ((0, "END"), (1, "ASK\twindow"), (2, "ADD\tA2"), (3, "TAKE\tA2"), (10, "STOP")):
            seq = self.lines.copy()
            seq[i] = x
            self.trace.write_text("\n".join(seq), "ascii")
            with self.assertRaises(ValueError):
                data.trace(self.trace, self.summary["sheets"], complete=True)
        self.trace.write_text("BEGIN\nASK\tunknown\n", "ascii")
        self.assertEqual(data.trace(self.trace, self.summary["sheets"])[0], 2)
        with self.assertRaises(ValueError):
            data.trace(self.trace, self.summary["sheets"], complete=True)

    def test_bad_snapshot_name_and_stale_copy(self):
        with self.assertRaises(ValueError):
            native_sun.fresh(self.path)
        with self.assertRaises(ValueError):
            data.table_path(self.path, {"sun_snapshot": "../" + self.src.name})

    def test_word_project_shading_counts_checked_even_after_redigest(self):
        for opt in ({"project": "同名副本"}, {"passed": "4"}, {"edge": "3#"}):
            make_doc(self.word, **opt)
            with self.assertRaisesRegex(ValueError, "日照报告"):
                data.compare_word(self.word, self.summary)

    def test_source_change_rejects_review_and_delivery(self):
        for path in (self.src, self.word, self.trace, self.path):
            raw = path.read_bytes()
            path.write_bytes(raw + b"\n")
            with self.assertRaises(ValueError):
                review.analysis(self.runid)
            with self.assertRaises(ValueError):
                delivery.create([self.runid])
            path.write_bytes(raw)

    def test_stage_missing(self):
        (self.root / "sun-units-accept.once").unlink()
        with self.assertRaises(ValueError):
            review.analysis(self.runid)

    def test_legacy_candidate_does_not_make_checked_summary(self):
        for key in ("calculate", "sun_plugin_sha256", "cover_accepted", "command"):
            with self.assertRaises(ValueError):
                review.review(dict(self.rec, **{key: None}))

    def test_text_csv_preserves_spreadsheet_prefix(self):
        rows = [SHADE, HOURS, ["=" + CAPTION, *UNITS[1:]]]
        self.src.write_bytes(snap(rows))
        value = review.table_content({"sources": {"snapshot": h.digest(self.src)}}, {"snapshot": self.src})
        values = list(csv.reader(io.StringIO(value.decode("utf-8-sig"))))
        self.assertEqual(len(values), 1 + sum(map(len, TABLES)))
        self.assertTrue(any(row[-2] == "1" and row[-1] == "'=" + CAPTION for row in values))

    def test_numeric_csv_matches_original_and_recomputed(self):
        r = review.analysis(self.runid, True, include_table_details=True)
        self.assertEqual(len(r["outputs"]), 4)
        path = Path(r["summary"]).parent
        with (path / "sun_hours.csv").open(encoding="utf-8-sig", newline="") as f:
            rows = list(csv.reader(f))
        self.assertEqual(rows[4], ["不足1小时", "分档", "1", "9", "10.00", "是"])
        self.assertEqual(rows[5][1], "后三档合计")
        plan = delivery.create([r["export_id"]])
        self.assertEqual(plan["counts"]["files"], 4)

    def test_edited_receipt_does_not_allow_another_table(self):
        r = review.analysis(self.runid, True)
        meta = r["outputs"][0]
        file = Path(meta["file"])
        file.write_bytes(file.read_bytes().replace(b"1#", b"9#"))
        meta["sha256"] = h.digest(file)
        b.save(Path(r["summary"]), r)
        with self.assertRaises(ValueError):
            delivery.create([r["export_id"]])

    def test_board_sources_and_uncertainty(self):
        r = review.analysis(self.runid, export_board=True)
        path = Path(r["summary"]).parent
        for name in ("sun_shading", "sun_hours"):
            txt = (path / (name + ".svg")).read_text("utf8")
            self.assertIn("未重新计算", txt)
            self.assertIn("&amp;", txt)
            self.assertIn(r["word_sha256"][:16], txt)
        self.assertIn("不一致", (path / "sun_hours.svg").read_text("utf8"))
        plan = delivery.create([r["export_id"], self.runid])
        self.assertGreaterEqual(plan["counts"]["files"], 3)

    def test_summary_changed_mid_export_not_published(self):
        real = review.csv_content

        def change(r):
            self.src.write_bytes(b"x")
            return real(r)

        with patch.object(review, "csv_content", side_effect=change), self.assertRaises(ValueError):
            review.analysis(self.runid, True)
        self.assertEqual(list((b.BASE / "exports").iterdir()), [])

    def test_dispatch_rechecks_ucs_and_refuses_used_trace(self):
        doc = Mock(HWND=20)
        variables = {
            "UCSORG": (0, 0, 0),
            "UCSXDIR": (1, 0, 0),
            "UCSYDIR": (0, 1, 0),
            "TILEMODE": 1,
            "INSUNITS": 0,
            "DBMOD": 0,
        }
        doc.GetVariable.side_effect = variables.__getitem__
        rec = {**self.rec, "sun_mdi": 20}
        with patch.object(native_sun, "verify_drawing") as check:
            with self.assertRaises(ValueError):
                native_sun.before_dispatch(self.root, rec, self.path, doc)
            self.trace.unlink()
            native_sun.before_dispatch(self.root, rec, self.path, doc)
            variables["UCSORG"] = (1, 0, 0)
            with self.assertRaises(ValueError):
                native_sun.before_dispatch(self.root, rec, self.path, doc)
            self.assertEqual(check.call_count, 3)
        doc.SendCommand.assert_not_called()

    def test_valid_name_brackets_not_glob(self):
        path = self.path.with_name("小区[1].dwg")
        decoy = self.path.with_name("小区1.sun-tables-test.txt")
        decoy.touch()
        native_sun.fresh(path)
        path.with_suffix(".sun-tables-test.txt").touch()
        with self.assertRaises(ValueError):
            native_sun.fresh(path)

    def test_board_checks_changed_artifact_even_when_manifest_is_updated(self):
        r = review.analysis(self.runid, export_board=True)
        meta = next(v for v in r["outputs"] if v["file"].endswith("sun_hours.svg"))
        file = Path(meta["file"])
        raw = file.read_bytes()
        altered = raw.replace(b"70.0%", b"80.0%")
        self.assertNotEqual(raw, altered)
        file.write_bytes(altered)
        meta["sha256"] = h.digest(file)
        b.save(Path(r["summary"]), r)
        with self.assertRaises(ValueError):
            delivery.create([r["export_id"]])


if __name__ == "__main__":
    unittest.main()
