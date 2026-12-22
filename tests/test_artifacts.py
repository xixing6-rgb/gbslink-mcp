"""Synthetic fixtures only. No Office, CAD, external network or real working folders."""

from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch, MagicMock
import zipfile

from PIL import Image
from openpyxl import Workbook
from pypdf import PdfWriter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import artifact_tools as a
import native_report as report


class ArtifactTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.folder = self.root / "cases/BECH/示例"
        self.folder.mkdir(parents=True)
        for p in [
            patch.multiple(
                a.b,
                BASE=self.root,
                CASES=self.root / "cases",
                CAT={"BECH": dict(installed=True, actions={"LJ_FHLL": "负荷浏览"})},
            ),
            patch.object(a, "ROOT", self.root / "studies"),
            patch.object(report.n, "ROOT", self.root / "studies"),
        ]:
            p.start()
            self.addCleanup(p.stop)
        self.dwg = self.make(".dwg", b"AC1032" + b"\0" * 40)

    def make(self, suffix, data):
        p = self.folder / ("x" + suffix)
        p.write_bytes(data)
        return p

    def test_formats(self):
        for ext, data in [(".csv", b"a,b\n1,2\n"), (".dat", b"\1\2"), (".dxf", b"0\nSECTION\n")]:
            with self.subTest(ext=ext):
                self.assertTrue(a.validate_file(self.make(ext, data))["valid"])
        writer = PdfWriter()
        writer.add_blank_page(width=500, height=350)
        writer.add_blank_page(width=550, height=340)
        doc = self.folder / "report.pdf"
        writer.write(doc)
        self.assertEqual(a.validate_file(doc)["pages"], 2)
        for ext in [".png", ".bmp", ".jpg"]:
            p = self.folder / ("test" + ext)
            Image.new("RGB", (18, 27)).save(p)
            x = a.validate_file(p)
            self.assertEqual((x["validation"], x["width"], x["height"]), ("decoded", 18, 27))

    def test_only_known_bpv_picture_accepts_disguised_bmp(self):
        pics = self.folder / "ReportPics"
        pics.mkdir()
        image = pics / "遮挡分析图.jpg"
        Image.new("RGB", (17, 5)).save(image, format="BMP")
        original = image.read_bytes()
        meta = a.validate_file(image, "BPV")
        self.assertEqual((meta["image_format"], meta["extension_mismatch"]), ("BMP", True))
        self.assertEqual(image.read_bytes(), original)
        with self.assertRaises((ValueError, OSError)):
            a.validate_file(image, "BECH")
        for other in (pics / "其他.jpg", self.folder / image.name):
            other.write_bytes(original)
            with self.assertRaises((ValueError, OSError)):
                a.validate_file(other, "BPV")
        image.write_bytes(original[:-1])
        with self.assertRaises(ValueError):
            a.validate_file(image, "BPV")

    def test_rejects_truncated(self):
        for ext, data in [
            (".png", b"\x89PNG\r\n\x1a\n" + b"\0" * 16),
            (".bmp", b"BM" + b"\0" * 30),
            (".pdf", b"%PDF-1.7\nbody\n%%EOF"),
            (".pdf", b"bad"),
            (".txt", b"\0"),
        ]:
            with self.subTest(ext=ext), self.assertRaises((ValueError, OSError)):
                a.validate_file(self.make(ext, data))
        with self.assertRaises(ValueError):
            a.validate_file(self.folder / "missing.dwg")

    def test_office_formats(self):
        p = self.folder / "book.xlsx"
        with zipfile.ZipFile(p, "w") as z:
            z.writestr("[Content_Types].xml", "<Types/>")
            z.writestr("xl/workbook.xml", "<workbook/>")
        with self.assertRaisesRegex(ValueError, "工作表"):
            a.validate_file(p, "BECH")
        book = Workbook()
        book.save(p)
        book.close()
        x = a.validate_file(p, "BECH")
        self.assertTrue(x["valid"])
        self.assertFalse(x["office_verified"])
        with zipfile.ZipFile(p, "a") as z:
            z.writestr("xl/vbaProject.bin", b"x")
        with self.assertRaisesRegex(ValueError, "含宏"):
            a.validate_file(p, "BECH")

    def test_preview_and_real_queue_path(self):
        p = self.make(".log", b"old")
        preview = a.start("BECH", str(self.dwg))
        self.assertEqual(preview["state"], "preview")
        self.assertEqual(preview["existing_count"], 2)
        dwg = next(i for i in preview["existing"] if i["input_drawing"])
        self.assertEqual(dwg["kind"], "cad")
        with (
            patch.object(a.tasks, "pin", return_value={"pid": 23}),
            patch.object(a.tasks, "spawn", side_effect=lambda file, record, script: record) as launch,
        ):
            with self.assertRaises(ValueError):
                a.start("BECH", str(self.dwg), command="NOT_A_MENU", execute=True)
            with self.assertRaises(ValueError):
                a.start("BECH", str(self.dwg), execute=True)
            launch.assert_not_called()
            job = a.start("BECH", str(self.dwg), command="LJ_FHLL", execute=True)
            launch.assert_called_once()
            self.assertEqual(job["state"], "queued")
            self.assertFalse(job["native_verified"])
            self.assertTrue(p.is_file())

    def test_late_capture_without_replay(self):
        old = self.make(".dat", b"same")
        run = "c" * 32
        out = a.ROOT / run
        out.mkdir(parents=True)
        record = dict(
            run=run,
            state="no_new_artifact",
            module="BECH",
            drawing=str(self.dwg),
            kinds="all",
            sent=time.time(),
            before={str(old): a.h.digest(old)},
            signatures=a.snapshot(self.dwg, "all"),
            drawing_sha256=a.h.digest(self.dwg),
        )
        a.b.save(out / "artifacts.json", record)
        self.assertNotIn(str(self.dwg), record["signatures"])
        # Stale content under an updated file timestamp must never count.
        old.write_bytes(b"same")
        first = a.snapshot(self.dwg, "all")
        target = self.make(".csv", b"metric\n1\n")
        self.make(".png", b"broken")
        now = a.snapshot(self.dwg, "all")
        self.assertEqual(a.collect_changed(record, self.dwg, first, now), [])
        with patch.object(a.time, "sleep"), patch.object(a.tasks, "idle_document") as cad:
            confirmed = a.recollect(run)
        cad.assert_not_called()
        self.assertEqual([i["name"] for i in confirmed["changed"]], [target.name])
        self.assertTrue(confirmed["drawing_unchanged"])
        self.assertFalse(confirmed["dispatched"])
        self.assertFalse(confirmed["simulation_verified"])
        self.assertEqual(a.status(run)["state"], "no_new_artifact")

    def test_pdf_late_completion_preserves_original_and_rechecks_digest(self):
        run = "d" * 32
        folder = self.root / "exports" / run
        folder.mkdir(parents=True)
        (folder / "started").touch()
        source = self.make(".docx", b"fixture")
        job = dict(
            run=run,
            module="BECH",
            state="blocked",
            drawing=str(self.dwg),
            origin="wps_conversion",
            report_run="",
            source=str(source),
            source_sha256=a.h.digest(source),
        )
        a.b.save(folder / "pdf.json", job)
        pdf = folder / "x.pdf"
        with (
            patch.object(a.time, "sleep"),
            patch.object(a, "pdf_sources", return_value=[source]),
            patch.object(a, "convert_pdf") as convert,
        ):
            self.assertRaisesRegex(ValueError, "未发现", a.recollect, run)
            writer = PdfWriter()
            writer.add_blank_page(width=500, height=700)
            writer.write(pdf)
            result = a.recollect(run)
            self.assertEqual(result["report"]["pages"], 1)
            self.assertFalse(result["dispatched"])
            self.assertEqual(a.b.read(folder / "pdf.json"), job)
            self.assertTrue((folder / "pdf-recheck.json").is_file())
            writer.add_blank_page(width=400, height=500)
            writer.write(pdf)
            self.assertRaisesRegex(ValueError, "内容已变化", a.recollect, run)
            convert.assert_not_called()

    def test_actual_worker_replay_and_input_exclusion(self):
        run = "9" * 32
        out = a.ROOT / run
        out.mkdir(parents=True)
        file = out / "artifacts.json"
        rec = dict(
            run=run,
            state="starting",
            module="BECH",
            drawing=str(self.dwg),
            kinds="all",
            time=time.time(),
            drawing_sha256=a.h.digest(self.dwg),
            command="LJ_FHLL",
            host={"pid": 12},
            timeout_s=10,
        )
        a.b.save(file, rec)
        doc = MagicMock()
        doc.Application.ActiveDocument.FullName = str(self.dwg)
        doc.GetVariable.side_effect = lambda k: 0 if k == "CMDACTIVE" else ""
        doc.SendCommand.side_effect = lambda cmd: self.make(".csv", b"a,b\n2,3")
        with (
            patch.object(a.tasks, "idle_document", return_value=doc),
            patch.object(a.tasks, "same_host"),
            patch.object(a.time, "sleep"),
        ):
            a._run(run)
            stored = a.status(run)
            self.assertEqual(stored["state"], "files_captured")
            self.assertFalse(stored["native_verified"])
            self.assertEqual([f["name"] for f in stored["changed"]], ["x.csv"])
            with self.assertRaises(ValueError):
                a._run(run)
        doc.SendCommand.assert_called_once_with("LJ_FHLL\n")


if __name__ == "__main__":
    unittest.main()
