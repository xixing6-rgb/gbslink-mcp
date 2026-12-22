"""Only synthetic receipt trees. These checks do not need access to a desktop or vendor license."""

from __future__ import annotations

import hashlib
from html.parser import HTMLParser
from pathlib import Path
import sys
import tempfile
import unittest
import shutil
import subprocess
from unittest.mock import patch
from zipfile import ZipFile

from pypdf import PdfWriter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import artifact_tools as a
import bridge as b
import delivery as pack
import handoff as h
import sun_records as sun
import verify_package


class LocalLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.paths = []
        self.tags = []

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)
        self.paths.extend(v for key, v in attrs if key in ("href", "src") and not v.startswith("#"))


class BundleTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = self.base = Path(tmp.name).resolve()
        ctx = patch.multiple(b, BASE=base, CASES=base / "cases", BUS=base / "exchange")
        ctx.start()
        self.addCleanup(ctx.stop)
        self.rid = "a" * 32
        self.dir = base / "studies" / self.rid
        self.dir.mkdir(parents=True)
        self.drawing = b.CASES / "SUN" / "案例 01" / "主图.dwg"
        self.drawing.parent.mkdir(parents=True)
        self.drawing.write_bytes(b"test only")
        self.word = self.dir / "SUN.docx"
        with ZipFile(self.word, "w") as z:
            z.writestr("[Content_Types].xml", "<Types/>")
            z.writestr("word/document.xml", "<doc><t>日照分析" + "样例" * 100 + "</t></doc>")
        self.report = dict(
            run=self.rid,
            state="exported",
            export_verified=True,
            module="SUN",
            drawing=str(self.drawing),
            drawing_sha256=h.digest(self.drawing),
            format="word",
            report=dict(path=str(self.word), bytes=self.word.stat().st_size, sha256=h.digest(self.word)),
        )
        b.save(self.dir / "report.json", self.report)
        self.exports = base / "exports"

    def pdf(self, late=False):
        rid = "b" * 32
        d = self.exports / rid
        d.mkdir(parents=True)
        pdf = d / "SUN.pdf"
        writer = PdfWriter()
        writer.add_blank_page(width=300, height=400)
        writer.write(pdf)
        body = dict(
            run=rid,
            module="SUN",
            state="exported",
            export_verified=True,
            drawing=str(self.drawing),
            report_run=self.rid,
            origin="wps_conversion",
            source=str(self.word),
            source_sha256=h.digest(self.word),
            report=a.validate_file(pdf, "SUN"),
        )
        if late:
            b.save(d / "pdf.json", dict(body, export_verified=False, state="blocked"))
            b.save(d / "pdf-recheck.json", dict(body, state="rechecked"))
        else:
            b.save(d / "pdf.json", body)
        return rid

    def chart(self):
        rid = "c" * 32
        p = self.drawing.with_suffix(".sun-" + "0" * 32 + ".csv")
        p.write_text("handle,x_mm,y_mm,z_mm,label,aci\n1,0,0,0,1+,7\n2,1000,0,0,0,8\n")
        return sun.export(p, self.exports / rid, drawing=self.drawing)

    def test_preview_never_writes_or_sends_and_create_is_repeatable(self):
        opts = dict(runs=[self.rid], title="样例 <日照> & 比选")
        with patch("subprocess.Popen", side_effect=AssertionError("no process")):
            preview = pack.create(**opts)
            self.assertEqual(preview["state"], "preview")
            self.assertFalse(self.exports.exists())
            with self.assertRaises(ValueError):
                pack.create(**opts, execute=True, expected_plan_sha256="a" * 64)
            self.assertFalse(self.exports.exists())
            run = pack.create(**opts, execute=True, expected_plan_sha256=preview["plan_sha256"])
            again = pack.create(**opts, execute=True)
        self.assertNotEqual(again["run"], run["run"])
        self.assertEqual(run["zip_sha256"], again["zip_sha256"])
        self.assertTrue(pack.check(run["run"], run["zip_sha256"])["verified"])
        self.assertFalse(pack.check(run["run"], "f" * 64)["verified"])
        self.assertIn("&lt;日照&gt; &amp;", Path(run["index"]).read_text("utf8"))
        self.assertFalse(run["simulation_verified"])

    def test_combined_report_pdf_and_chart_links_and_checksums(self):
        chart = self.chart()
        result = pack.create([self.pdf(True), chart["export_id"]], execute=True)
        self.assertEqual(result["counts"]["pdf_pages"], 1)
        self.assertEqual(result["counts"]["files"], 2 + len(chart["outputs"]))
        with ZipFile(result["archive"]) as z:
            self.assertIsNone(z.testzip())
            html = z.read(pack.PREFIX + "index.html").decode("utf8")
            self.assertIn("迟到", html)
            links = LocalLinks()
            links.feed(html)
            self.assertNotIn("script", links.tags)
            self.assertNotIn(str(self.base), html)
            self.assertNotIn("主图", html)
            contents = set(z.namelist())
            self.assertEqual({pack.PREFIX + p for p in links.paths}, contents - {pack.PREFIX + "index.html"})
            for line in z.read(pack.PREFIX + "SHA256SUMS.txt").decode().splitlines():
                sha, name = line.split("  ", 1)
                self.assertEqual(hashlib.sha256(z.read(pack.PREFIX + name)).hexdigest(), sha)
        self.word.write_bytes(b"later edit")
        self.assertTrue(pack.check(result["run"])["verified"])
        with self.assertRaises(ValueError):
            pack.create(["b" * 32], execute=True)

    def test_wrong_module_and_edited_drawing_block_reports(self):
        b.save(self.dir / "report.json", dict(self.report, module="BPV"))
        with self.assertRaises(ValueError):
            pack.create([self.rid])
        b.save(self.dir / "report.json", self.report)
        self.drawing.write_bytes(b"edited")
        with self.assertRaises(ValueError):
            pack.create([self.rid])
        self.assertFalse(self.exports.exists())

    def test_recheck_must_belong_to_the_failed_pdf(self):
        rid = self.pdf(True)
        record = self.exports / rid / "pdf-recheck.json"
        b.save(record, dict(b.read(record), source_sha256="c" * 64))
        with self.assertRaisesRegex(ValueError, "迟到"):
            pack.create([rid])

    def test_forbidden_paths_empty_list_and_duplicate_tasks(self):
        for ids in ([], ["../x"], [self.rid, self.rid], ["c" * 32], ["0" * 32] * 33):
            with self.subTest(ids=ids), self.assertRaises(ValueError):
                pack.create(ids, execute=True)
        data = dict(self.report)
        outside = self.base / "outside.docx"
        outside.write_bytes(self.word.read_bytes())
        data["report"] = dict(data["report"], path=str(outside))
        b.save(self.dir / "report.json", data)
        with self.assertRaises(ValueError):
            pack.create([self.rid], execute=True)
        self.assertFalse(self.exports.exists())

    def test_candidate_files_dont_include_input_or_log(self):
        rid = "e" * 32
        output = self.base / "studies" / rid
        output.mkdir()
        csv = self.drawing.with_suffix(".csv")
        csv.write_text("one,two\n1,2\n")
        row = a.validate_file(csv, "SUN")
        record = dict(
            run=rid,
            module="SUN",
            state="files_captured",
            drawing=str(self.drawing),
            drawing_sha256=h.digest(self.drawing),
            changed=[dict(row, fresh=True, input_drawing=False)],
        )
        b.save(output / "artifacts.json", record)
        self.assertIn("候选", str(pack.create([rid])["items"]))
        for bad in (dict(row, fresh=False), dict(row, fresh=True, input_drawing=True)):
            b.save(output / "artifacts.json", dict(record, changed=[bad]))
            with self.assertRaises(ValueError):
                pack.create([rid])
        log = csv.with_suffix(".log")
        log.write_bytes(csv.read_bytes())
        b.save(output / "artifacts.json", dict(record, changed=[dict(row, path=str(log), fresh=True)]))
        with self.assertRaises(ValueError):
            pack.create([rid])

    def test_changed_export_and_untrusted_svg_stop_publication(self):
        r = self.chart()
        target = Path(r["svg"])
        target.write_text('<svg xmlns="http://www.w3.org/2000/svg"><script/></svg>', encoding="utf8")
        with self.assertRaises(ValueError):
            pack.create([r["export_id"]], execute=True)
        for item in r["outputs"]:
            if item["file"] == str(target):
                item["sha256"] = h.digest(target)
        b.save(Path(r["summary"]), r)
        with self.assertRaisesRegex(ValueError, "非静态"):
            pack.create([r["export_id"]], execute=True)
        self.assertEqual(len(list(self.exports.iterdir())), 1)

    def test_change_during_copy_does_not_publish_anything(self):
        old = pack.write_zip

        def change(*args):
            old(*args)
            self.word.write_bytes(b"changed during copy")

        with patch.object(pack, "write_zip", side_effect=change):
            with self.assertRaisesRegex(ValueError, "摘要"):
                pack.create([self.rid], execute=True)
        self.assertEqual(list(self.exports.iterdir()), [])

    def test_edited_files_archive_and_unlisted_file_are_detected(self):
        result = pack.create([self.rid], execute=True)
        home = Path(result["index"]).parent
        for file in [
            home / "manifest.json",
            home / "SHA256SUMS.txt",
            home / "index.html",
            next((home / "files").iterdir()),
            Path(result["archive"]),
        ]:
            with self.subTest(file=file.name):
                old = file.read_bytes()
                file.write_bytes(bytes([old[0] ^ 1]) + old[1:])
                self.assertFalse(pack.check(result["run"])["verified"])
                file.write_bytes(old)
                self.assertTrue(pack.check(result["run"])["verified"])
        (home / "extra.txt").write_text("unlisted")
        self.assertFalse(pack.check(result["run"])["verified"])

    def test_receive_is_portable_and_needs_no_vendor_modules(self):
        result = pack.create([self.rid], execute=True)
        incoming = self.base / "incoming"
        incoming.mkdir()
        archive = incoming / "异机 调试.zip"
        shutil.copyfile(result["archive"], archive)
        check = pack.check(received_zip=archive.name, expected_sha256=result["zip_sha256"])
        self.assertTrue(check["expected_digest_checked"])
        self.assertEqual(check["files"], 1)
        self.assertFalse(pack.check(received_zip=archive.name, expected_sha256="f" * 64)["verified"])
        command = [
            sys.executable,
            "-I",
            "-S",
            "-X",
            "utf8",
            str(Path(verify_package.__file__).resolve()),
            str(archive),
        ]
        ok = subprocess.run(command, capture_output=True, cwd=incoming, timeout=30)
        self.assertEqual(ok.returncode, 0, ok.stderr)
        self.assertIn(result["zip_sha256"].encode(), ok.stdout)
        self.assertEqual(list(incoming.iterdir()), [archive])
        self.assertEqual(verify_package.ALLOWED, a.ALL_EXTS - {".txt", ".log"})

    def test_receiving_requires_a_single_package_basename(self):
        for path in ("x.zip/../a.zip", "../a.zip", r"C:\a.zip", "*.zip", "a.xlsx", ".zip"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                pack.check(received_zip=path)
        with self.assertRaises(ValueError):
            pack.check(self.rid, received_zip="x.zip")
        self.assertFalse(pack.check(received_zip="missing.zip")["verified"])

    def test_invalid_archive_members_even_with_updated_external_receipt(self):
        result = pack.create([self.rid], execute=True)
        archive = Path(result["archive"])
        with ZipFile(archive, "a") as z:
            z.writestr("../unlisted", "bad")
        sidecar = archive.parent / "delivery.json"
        b.save(sidecar, dict(b.read(sidecar), zip_bytes=archive.stat().st_size, zip_sha256=h.digest(archive)))
        self.assertFalse(pack.check(result["run"])["verified"])
        self.assertFalse((archive.parent / "unlisted").exists())


if __name__ == "__main__":
    unittest.main()
