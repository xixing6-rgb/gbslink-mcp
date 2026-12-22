"""CEEB 2025 checks with generated XML, never a real CAD session or a distributed drawing."""

from __future__ import annotations

import csv
import io
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from xml.sax.saxutils import escape
from zipfile import ZipFile

import artifact_tools
import bridge as b
import carbon_data as data
import carbon_report as analysis
import delivery_sources
import handoff as h
import native_carbon as calc
import native_params
import native_report as report
import native_tasks
import report_content as content


def table(rows):
    text = "<w:tbl>"
    for values in rows:
        text += (
            "<w:tr>"
            + "".join(
                f"<w:tc><w:p><w:r><w:t>{escape(str(v))}</w:t></w:r></w:p></w:tc>"
                for v in values
            )
            + "</w:tr>"
        )
    return text + "</w:tbl>"


def word(path, *, reference="25.00", goal="20.00", edits=(), room="工作室"):
    # The deliberately different bases round to 20.00% in the Word table and 19.98% in raw data.
    body = table([["建筑寿命(年)", "50"], ["计算建筑面积(m2)", "地上1000地下0"]])
    for cool, heat, light in (("10.004", "5", "5"), ("13", "6", "6")):
        for name, value in (("供冷", cool), ("供暖", heat)):
            body += table(
                [["类别", "负荷(kWh/a)", "碳排放量(tCO2/a)"], [name, "990", value]]
            )
        body += table(
            [
                analysis.LIGHTING_HEADING,
                ["办公-" + room, "12", "1", "1000", "12000", "0.4", light],
                ["总计", light],
            ]
        )
    body += table(
        [
            [
                "电力",
                "类别",
                "设计建筑碳排放量kgCO2/(m2·a)",
                "参照建筑碳排放量kgCO2(/m2·a)",
            ],
            ["供冷(Ec)", "10.00", "13.00"],
            ["供暖(Eh)", "5.00", "0"],
            ["照明", "5.00", "6.00"],
            ["", "供暖系统", "0", "6.00 燃料：燃气"],
            ["碳排放合计", "20.00", reference],
            ["相对参照建筑降碳比例(%)", f"{goal} (目标值: 40)"],
            ["相对参照建筑碳排放强度降低值 kgCO2/(m2·a)", "5.00 (目标值:7)"],
        ]
    )
    for old, new in edits:
        assert old in body
        body = body.replace(old, new, 1)
    heading = "建筑碳排放报告书 建筑运行碳排放指标不满足 仅用于软件回归测试 " * 6
    xml = f'<w:document xmlns:w="{content._W[1:-1]}"><w:body><w:p><w:r><w:t>{heading}</w:t></w:r></w:p>{body}</w:body></w:document>'
    with ZipFile(path, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("word/document.xml", xml)
        z.writestr("word/media/", b"")
        z.writestr("word/media/empty", b"")


class CEEB(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = root = Path(temp.name).resolve()
        self.enterContext(
            patch.multiple(b, BASE=root, CASES=root / "cases", BUS=root / "exchange")
        )
        self.enterContext(
            patch.dict(
                b.CAT,
                {"CEEB": {"actions": {calc.CALC: "碳排计算", calc.REPORT: "报 告 书"}}},
            )
        )
        self.enterContext(patch.object(native_params, "ROOT", root / "studies"))
        self.enterContext(patch.object(content, "SUITE", root / "suite"))
        self.enterContext(patch.object(artifact_tools, "ROOT", root / "studies"))
        self.dwg = b.CASES / "CEEB" / "test" / "office.dwg"
        self.dwg.parent.mkdir(parents=True)
        self.dwg.write_bytes(b"only tests")
        self.folder = data.folder(self.dwg)
        self.run = "7" * 32
        self.job = root / "studies" / self.run
        self.job.mkdir(parents=True)
        self.docx = self.job / "CEEB.docx"
        self.since = time.time() - 1
        self.rec = {
            "run": self.run,
            "module": "CEEB",
            "calculate": True,
            "host": {},
            "report_phase": "carbon_start",
            "drawing": str(self.dwg),
            "drawing_sha256": h.digest(self.dwg),
            "command": calc.REPORT,
            "stages": [calc.CALC, calc.REPORT],
            "carbon_started": self.since,
            "time": self.since,
        }
        self.esr = self.folder / "a_CEEB.esr"
        self.nr = self.esr.with_suffix(".nr")
        self.ref = self.folder / "a_CEEB_REF.esr"

    def pair(self, room="工作室"):
        self.folder.mkdir(parents=True, exist_ok=True)
        for p, carbon in ((self.esr, "1000.2"), (self.ref, "1250")):
            p.write_text(
                f"<Root><Area>1000</Area><HLI>1</HLI><CLI>1</CLI><E_TolCarbon>{carbon}</E_TolCarbon><E_Li>1</E_Li></Root>",
                encoding="utf8",
            )
            months = "1," * 12
            p.with_suffix(".nr").write_bytes(
                f'<ResRoot><LightEx><rmtp name="{room}" SpCount="1" TolArea="1000" EnPerArea="12" MonthEnPerArea="{months}"/></LightEx></ResRoot>'.encode(
                    "gb18030"
                )
            )
        return data.read_pair(self.dwg, self.since)

    def generated(self, **kw):
        pair = self.pair(kw.get("room", "工作室"))
        word(self.docx, **kw)
        evidence = report.verify(self.docx, "CEEB")
        self.rec.update(
            state="exported",
            ended=time.time(),
            report=evidence,
            export_verified=True,
            carbon_sources=pair["sources"],
            carbon_summary=data.project(pair, 1000, 50),
        )
        data.confirm_report(self.dwg, self.rec, evidence)
        self.save()
        return pair

    def save(self):
        b.save(self.job / "report.json", self.rec)

    def test_real_precision_and_two_bases(self):
        self.generated()
        d = analysis.analysis(self.run)
        self.assertEqual(d["native_conclusion"], "不满足")
        self.assertEqual(d["word_percent"], 20.0)
        self.assertEqual(d["word_percent_basis"], "printed_intensities")
        self.assertAlmostEqual(d["reduction_percent"], 19.984)
        self.assertEqual(d["target_percent"], 40)
        self.assertEqual(d["target_reduction_kgco2_m2_a"], 7)
        self.assertEqual(len(d["parts"]), 6)
        self.assertFalse(d["simulation_verified"])
        self.assertFalse((self.root / "exports").exists())
        self.assertEqual(self.rec["report"]["images"], 0)
        self.generated(goal="19.98")
        self.assertEqual(
            analysis.analysis(self.run)["word_percent_basis"], "source_intensities"
        )

    def test_data_extensions_and_monthly_match(self):
        self.pair()
        for file in (self.esr, self.nr, self.ref, self.ref.with_suffix(".nr")):
            data.check_file(file)
        res = self.esr.with_suffix(".beecres")
        res.write_text(
            "<Root><AreaLights>2</AreaLights><SpaceHeat>1</SpaceHeat><SpaceCool>1</SpaceCool><Tolal>4</Tolal></Root>",
            encoding="utf8",
        )
        data.check_file(res)
        res.write_text("<Root/>", encoding="utf8")
        with self.assertRaises(ValueError):
            data.check_file(res)
        self.nr.write_bytes(
            self.nr.read_bytes().replace(b'EnPerArea="12"', b'EnPerArea="14"')
        )
        with self.assertRaisesRegex(ValueError, "分月"):
            data.check_file(self.nr)

    def test_forbid_non_numeric_and_inconsistent_geometry(self):
        pair = self.pair()
        for x in (None, "NaN", "0", "-2", "1e9", "inf", "1\\n2", "4.1."):
            with self.subTest(x=x), self.assertRaises(ValueError):
                data.number(x, True)
        for a, y in [
            (1002, 50),
            (1000, 0),
            (1000, True),
            (float("nan"), 50),
            (1000, 50.0),
        ]:
            with self.subTest(a=a, y=y), self.assertRaises(ValueError):
                data.project(pair, a, y)

    def test_mixed_pair_or_duplicate_rejected(self):
        self.pair()
        other = self.folder / "other_CEEB.esr"
        other.write_bytes(self.esr.read_bytes())
        with self.assertRaisesRegex(ValueError, "唯一"):
            data.read_pair(self.dwg)
        other.unlink()
        self.ref.rename(self.folder / "other_CEEB_REF.esr")
        with self.assertRaisesRegex(ValueError, "缺少"):
            data.read_pair(self.dwg)
        with self.assertRaisesRegex(ValueError, "旧结果"):
            data.require_empty(self.dwg)

    def test_old_clock_and_invalid_xml_rejected(self):
        self.pair()
        old = time.time() - 120
        os.utime(self.esr, (old, old))
        with self.assertRaisesRegex(ValueError, "早于"):
            data.read_pair(self.dwg, self.since)
        self.esr.write_bytes(b"<!DOCTYPE x><Root/>")
        with self.assertRaises(ValueError):
            data.read_pair(self.dwg)

    def test_partial_or_wrong_results_rejected(self):
        for fn, a, c in [
            (self.ref, b"<Area>1000", b"<Area>1001"),
            (self.esr, b"<HLI>1", b"<HLI>1</HLI><HLI>1"),
            (self.esr, b"1000.2", b"0"),
            (self.esr, b"<E_Li>1", b"<E_Li>0"),
            (self.nr, b'SpCount="1"', b'SpCount="2"'),
            (self.nr, b'TolArea="1000"', b'TolArea="1001"'),
            (self.nr, b"1,1,1,", b"1,1,"),
            (self.nr, b'EnPerArea="12"', b'EnPerArea="13"'),
        ]:
            with self.subTest(file=fn, change=c):
                self.pair()
                fn.write_bytes(fn.read_bytes().replace(a, c, 1))
                with self.assertRaises(ValueError):
                    data.read_pair(self.dwg)

    def test_bad_report_sections_not_exported(self):
        for old, new in [
            ("10.004", "10.018"),
            ("12000", "12005"),
            ("供冷(Ec)", "供热(Ec)"),
            ("供暖系统", "供冷系统"),
            ("6.00 燃料", "5.99 燃料X8"),
            ("地上1000", "地上3000"),
            ("目标值:7", "目标值:五"),
            ("20.00 (目标", "20.18 (目标"),
            ("5.00 (目标值:7", "6.00 (目标值:7"),
            ("寿命(年)", "寿命(天)"),
        ]:
            with self.subTest(part=old):
                self.generated(edits=[(old, new)])
                with self.assertRaises(ValueError):
                    analysis.analysis(self.run, export_csv=True)
        self.assertFalse((self.root / "exports").exists())

    def test_pair_and_report_bound_when_dispatch_finishes(self):
        self.generated()
        self.assertTrue(report.status(self.run)["carbon_sources_current"])
        self.nr.write_bytes(self.nr.read_bytes() + b"\n")
        result = report.status(self.run)
        self.assertFalse(result["carbon_sources_current"])
        self.assertTrue(result["export_verified"])
        self.assertIn("暂停归档", result["monitor"]["next_step"])
        for fn in [
            lambda: analysis.analysis(self.run),
            lambda: delivery_sources.collect([self.run]),
        ]:
            with self.assertRaisesRegex(ValueError, "已变化"):
                fn()
        self.assertNotIn("carbon_sources_current", b.read(self.job / "report.json"))

    def test_missing_drawing_or_wrong_receipt(self):
        self.generated()
        self.rec["carbon_summary"]["life_years"] = 55
        self.save()
        with self.assertRaisesRegex(ValueError, "回执"):
            analysis.analysis(self.run)
        self.generated()
        self.dwg.write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "图纸"):
            analysis.analysis(self.run)
        self.assertFalse(report.status(self.run)["carbon_sources_current"])

    def test_native_document_must_match_checked_job(self):
        with self.assertRaisesRegex(ValueError, "不符"):
            self.generated(reference="29.17")
        self.generated()
        self.rec.update(calculate=False)
        self.save()
        with self.assertRaisesRegex(ValueError, "联合计算"):
            analysis.analysis(self.run)
        self.generated()
        word(self.docx, reference="0")
        self.assertEqual(report.status(self.run)["state"], "evidence_changed")
        with self.assertRaises(ValueError):
            analysis.analysis(self.run)

    def test_uncomputed_report_not_a_delivery_source(self):
        word(self.docx, reference="0")
        self.rec.update(
            state="exported",
            calculate=False,
            stages=[calc.REPORT],
            report=report.verify(self.docx, "CEEB"),
            export_verified=True,
        )
        self.assertTrue(self.rec["report"]["carbon_totals"]["review_reference"])
        self.save()
        self.assertIn("参照强度非正", report.status(self.run)["monitor"]["next_step"])
        with self.assertRaisesRegex(ValueError, "参照强度非正"):
            delivery_sources.collect([self.run])
        from report_source import word_source

        with self.assertRaisesRegex(ValueError, "参照强度非正"):
            word_source(self.run, delivery_sources.Collector())

    def test_unlinked_pdf_cannot_hide_empty_reference(self):
        run = "8" * 32
        dest = self.root / "exports" / run
        dest.mkdir(parents=True)
        original = self.dwg.with_suffix(".docx")
        word(original, reference="0")
        b.save(
            dest / "pdf.json",
            {
                "run": run,
                "module": "CEEB",
                "drawing": str(self.dwg),
                "report_run": "",
                "source": str(original),
                "source_sha256": h.digest(original),
                "state": "exported",
                "origin": "wps_conversion",
                "export_verified": True,
            },
        )
        with self.assertRaisesRegex(ValueError, "参照强度非正"):
            delivery_sources.collect([run])

    def test_export_csv_only_and_escape_room(self):
        self.generated(room="=1+1")
        out = analysis.analysis(self.run, export_csv=True)
        self.assertEqual(len(out["outputs"]), 3)
        self.assertFalse(out["include_native_data"])
        p = Path(out["summary"]).parent
        rows = list(
            csv.reader(io.StringIO((p / "carbon_lighting.csv").read_text("utf-8-sig")))
        )
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[1][1], "'=1+1")
        self.assertEqual(len(rows[1]), 17)
        self.assertEqual(len(list(p.glob("*.nr"))), 0)
        self.assertEqual(len(delivery_sources.collect([out["export_id"]]).items), 3)

    def test_raw_export_pairs_and_revalidate_every_source(self):
        self.generated()
        out = analysis.analysis(self.run, export_csv=True, include_native_data=True)
        self.assertEqual(len(out["outputs"]), 7)
        self.assertEqual(
            len(delivery_sources.collect([self.run, out["export_id"]]).items), 8
        )
        pin = delivery_sources.collect([out["export_id"]])
        stored = Path(out["summary"]).with_name("carbon_design.esr")
        raw = stored.read_bytes()
        self.assertEqual(raw, self.esr.read_bytes())
        stored.write_bytes(raw + b" ")
        with self.assertRaisesRegex(ValueError, "摘要"):
            pin.recheck()
        with self.assertRaises(ValueError):
            delivery_sources.collect([out["export_id"]])
        stored.write_bytes(raw)
        csv_path = stored.with_name("carbon_comparison.csv")
        csv_path.write_bytes(csv_path.read_bytes() + b"\n")
        with self.assertRaises(ValueError):
            delivery_sources.collect([out["export_id"]])

    def test_no_partial_export_on_failure(self):
        self.generated()
        with (
            patch("carbon_board.render", side_effect=ValueError("test")),
            self.assertRaisesRegex(ValueError, "test"),
        ):
            analysis.analysis(self.run, export_csv=True, export_board=True)
        self.assertEqual(list((self.root / "exports").iterdir()), [])

    def test_calculate_dispatch_once_only_and_required_empty(self):
        doc = Mock()
        with patch.object(native_tasks, "idle_document", return_value=doc):
            self.assertEqual(report.config("CEEB", True), calc.REPORT)
            calc.send(self.job, self.rec)
            with self.assertRaises(FileExistsError):
                calc.send(self.job, self.rec)
            self.pair()
            with self.assertRaisesRegex(ValueError, "旧结果"):
                calc.send(self.job, self.rec)
            with self.assertRaisesRegex(ValueError, "未获确认"):
                calc.send(self.job, {**self.rec, "calculate": False})
        doc.SendCommand.assert_called_once_with("LJ_TPJS\n")

    def test_dispatch_word_requires_all_markers_and_once(self):
        self.generated()
        self.rec["state"] = "dispatching"
        doc = Mock()
        doc.GetVariable.return_value = "OK"
        with (
            patch.object(native_tasks, "idle_document", return_value=doc),
            patch.object(report, "read", return_value=self.rec),
        ):
            for key in ("send", "load", "energy", "result"):
                with self.assertRaisesRegex(ValueError, "不完整"):
                    report.main("dispatch", self.run)
                (self.job / ("ceeb-" + key + ".once")).touch(exist_ok=False)
            doc.SendCommand.assert_not_called()
            report.main("dispatch", self.run)
            with self.assertRaises(FileExistsError):
                report.main("dispatch", self.run)
        doc.SendCommand.assert_called_once_with("LJ_TPBG\n")

    def test_probe_resume_time_and_identity_restrictions(self):
        rec = {
            **self.rec,
            "command": calc.CALC,
            "state": "worker_interrupted",
            "last_state": "dispatching",
            "sent": self.since,
        }
        with (
            patch.object(artifact_tools, "status", return_value=rec) as get,
            patch.object(calc, "result_window") as window,
        ):
            for edits in (
                {"command": calc.REPORT},
                {"module": "BPV"},
                {"sent": time.time() - 910},
                {"sent": time.time() + 100},
                {"last_state": "done"},
                {"state": "blocked", "reason": "其他"},
            ):
                get.return_value = {**rec, **edits}
                with self.assertRaisesRegex(ValueError, "15 分钟"):
                    calc.resume_result(self.run, True)
            window.assert_not_called()
            (self.job / "ceeb-result.once").touch()
            get.return_value = rec
            with self.assertRaisesRegex(ValueError, "重复"):
                calc.resume_result(self.run, True)
            window.assert_not_called()

    def test_probe_resume_preview_no_ack_or_redispatch(self):
        from contextlib import nullcontext

        self.pair()
        rec = {
            **self.rec,
            "command": calc.CALC,
            "state": "blocked",
            "reason": "操作等待超时",
            "sent": self.since,
        }
        with (
            patch.object(artifact_tools, "status", return_value=rec),
            patch.object(calc, "result_window") as window,
            patch.object(calc, "leave_result") as leave,
            patch.object(calc, "send") as send,
            patch.object(native_tasks, "cad_lock", return_value=nullcontext()),
        ):
            window.return_value = None
            with self.assertRaisesRegex(ValueError, "未关闭"):
                calc.resume_result(self.run, True)
            window.return_value = (1, 2, 1000, 50)
            self.assertEqual(calc.resume_result(self.run)["state"], "preview")
            leave.assert_not_called()
            self.assertFalse(calc.resume_result(self.run, True)["command_resent"])
            leave.assert_called_once()
            send.assert_not_called()

    def test_calculate_stops_on_network_loss_without_next_action(self):
        client = Mock()
        client.__enter__ = Mock(return_value=client)
        client.__exit__ = Mock(return_value=None)
        client.poll.return_value = None
        (self.job / "ceeb-send.once").touch()
        rec = {**self.rec, "steps": [], "host": {"pid": 111, "hwnd": 222}}
        with (
            patch("subprocess.Popen", return_value=client),
            patch("time.sleep"),
            patch(
                "cad_runtime.window_state",
                return_value={"license_disconnected": True, "main_hwnd": 222},
            ),
            patch.object(native_tasks, "same_host"),
            patch.object(native_tasks, "stop_client") as stop,
            patch.object(calc, "_load_question") as form,
        ):
            with self.assertRaisesRegex(ValueError, "宿主状态"):
                calc.calculate(self.job, rec, Mock(), self.root / "source.py")
            form.assert_not_called()
            stop.assert_called_once()
