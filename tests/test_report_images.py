"""Synthetic DOCX payloads and receipts, without Word, WPS, a desktop or a license."""

from __future__ import annotations

import sys
import unittest
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bridge as b
import delivery
import handoff as h
import report_images as media


def raster(fmt="PNG", shape=(32, 20)):
    stream = BytesIO()
    Image.new("RGB", shape, "#336699").save(stream, fmt)
    return stream.getvalue()


class ReportImages(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        base = Path(folder.name).resolve()
        local = patch.multiple(b, BASE=base, CASES=base / "cases", BUS=base / "exchange")
        local.start()
        self.addCleanup(local.stop)
        self.run = "f" * 32
        self.dwg = b.CASES / "SUN" / "样例 1" / "测试.dwg"
        self.dwg.parent.mkdir(parents=True)
        self.dwg.write_bytes(b"test drawing")
        self.doc = base / "studies" / self.run / "SUN.docx"
        self.doc.parent.mkdir(parents=True)
        self.content = {
            "plot-B.png": raster(),
            "small.jpg": raster("JPEG", (8, 5)),
            "abc.bmp": raster("BMP"),
            "icon.wmf": b"unsupported",
            "unused.png": b"not referenced",
        }
        self.body = (
            '<a:blip r:embed="b"/><a:blip r:embed="c"/><v:imagedata r:id="d"/>'
            '<a:blip r:embed="b"/><a:blip r:embed="a"/><a:blip r:link="e"/>'
            '<a:blip r:embed="e"/>'
        )
        self.relations = (
            "".join(
                f'<Relationship Id="{k}" Type="{media.REL}" Target="{p}"/>'
                for k, p in (
                    ("a", "media/abc.bmp"),
                    ("b", "/word/media/plot-B.png"),
                    ("c", "media/icon.wmf"),
                    ("d", "media/small.jpg"),
                )
            )
            + f'<Relationship Id="e" Type="{media.REL}" TargetMode="External" Target="https://example.invalid/img"/>'
        )
        self.write()

    def write(self, relations=None, body=None):
        with ZipFile(self.doc, "w") as z:
            z.writestr("[Content_Types].xml", "<Types/>")
            z.writestr(
                "word/document.xml",
                f'<doc xmlns:a="{media.DRAWING[1:].split("}")[0]}" '
                f'xmlns:v="urn:schemas-microsoft-com:vml" xmlns:r="{media.R[1:-1]}">'
                "<t>日照分析" + "示意" * 80 + "</t>" + (self.body if body is None else body) + "</doc>",
            )
            z.writestr(
                "word/_rels/document.xml.rels",
                "<Relationships>" + (self.relations if relations is None else relations) + "</Relationships>",
            )
            for name, data in self.content.items():
                z.writestr("word/media/" + name, data)
        b.save(
            self.doc.parent / "report.json",
            {
                "run": self.run,
                "module": "SUN",
                "format": "word",
                "state": "exported",
                "export_verified": True,
                "drawing": str(self.dwg),
                "drawing_sha256": h.digest(self.dwg),
                "report": {
                    "path": str(self.doc),
                    "bytes": self.doc.stat().st_size,
                    "sha256": h.digest(self.doc),
                },
            },
        )

    def test_preview_tracks_actual_body_order_and_does_not_write(self):
        with patch("socket.create_connection", side_effect=AssertionError("offline")):
            row = media.export(self.run)
        self.assertFalse((b.BASE / "exports").exists())
        self.assertEqual(row["state"], "preview")
        self.assertEqual((row["references"], row["body_parts"], row["count"]), (5, 4, 3))
        self.assertEqual(row["skipped"], {"linked_or_unresolved_references": 2, "unsupported_parts": 1})
        self.assertEqual([x["number"] for x in row["images"]], [1, 3, 4])
        self.assertEqual([x["image_format"] for x in row["images"]], ["PNG", "JPEG", "BMP"])
        self.assertEqual(row["images"][0]["references"], 2)

    def test_atomic_export_original_bytes_and_offline_gallery(self):
        first = media.export(self.run, min_side_px=10)
        row = media.export(self.run, min_side_px=10, expected_word_sha256=first["word_sha256"], execute=True)
        self.assertEqual(row["skipped"]["below_minimum"], 1)
        self.assertEqual(row["images"], first["images"])
        for image in row["images"]:
            p = Path(row["folder"]) / image["file"]
            self.assertEqual(p.read_bytes(), self.content[Path(image["part"]).name])
            self.assertEqual(sha256(p.read_bytes()).hexdigest(), image["sha256"])
        pack = delivery.create([row["export_id"]], execute=True)
        self.assertTrue(delivery.check(pack["run"], pack["zip_sha256"])["verified"])
        html = Path(pack["index"]).read_text("utf8")
        self.assertEqual(html.count("<details>"), 1)
        self.assertIn("报告正文原图", html)
        self.assertEqual(html.count("<img "), 2)
        self.assertNotIn("example.invalid", html)
        self.assertNotIn("测试.dwg", html)
        p.write_bytes(raster("BMP", (25, 29)))
        with self.assertRaises(ValueError):
            delivery.create([row["export_id"]])

    def test_filter_is_explicit_and_bound_to_word(self):
        self.assertEqual(media.export(self.run, [4])["images"][0]["number"], 4)
        for args in (
            {"numbers": []},
            {"numbers": [0]},
            {"numbers": [True]},
            {"numbers": [1, 1]},
            {"numbers": [2]},
            {"numbers": [3], "min_side_px": 6},
            {"numbers": [5]},
            {"min_side_px": -1},
            {"min_side_px": True},
            {"expected_word_sha256": "0" * 64},
            {"expected_word_sha256": "xyz"},
        ):
            with self.subTest(args=args), self.assertRaises(ValueError):
                media.export(self.run, **args)
        self.doc.write_bytes(b"new file")
        with self.assertRaises(ValueError):
            media.export(self.run, execute=True)

    def test_reject_bad_relationships(self):
        cases = [
            self.relations + self.relations,
            self.relations.replace('Id="b"', 'Id="z"'),
            self.relations.replace("plot-B", "missing"),
            self.relations.replace("media/abc", "../media/abc"),
            self.relations.replace("media/abc", "media/../abc"),
            self.relations.replace(media.REL, "not/image"),
            self.relations.replace("media/abc", "https://example.invalid/abc"),
        ]
        for data in cases:
            self.write(relations=data)
            with self.subTest(name=data[:90]), self.assertRaises(ValueError):
                media.export(self.run)
        self.assertFalse((b.BASE / "exports").exists())

    def test_reject_broken_or_mislabeled_images_and_unbounded_pixels(self):
        with patch.object(media, "MAX_PIXELS", 10), self.assertRaises(ValueError):
            media.export(self.run)
        for blob in (b"", raster("JPEG"), raster()[:22], raster()[:-20]):
            self.content["plot-B.png"] = blob
            self.write()
            with self.subTest(length=len(blob)), self.assertRaises((ValueError, OSError, SyntaxError)):
                media.export(self.run, execute=True)
        self.assertFalse((b.BASE / "exports").exists())

    def test_no_renderable_picture_and_receipt_changes(self):
        self.write(body='<a:blip r:embed="c"/>')
        self.assertEqual(media.export(self.run)["count"], 0)
        with self.assertRaises(ValueError):
            media.export(self.run, execute=True)
        self.write()
        row = media.export(self.run, execute=True)
        target = Path(row["folder"]) / "images.json"
        data = b.read(target)
        data["images"][0]["references"] = 90
        b.save(target, data)
        with self.assertRaisesRegex(ValueError, "文稿引用"):
            delivery.create([row["export_id"]])

    def test_output_not_published_if_doc_changed_between_read_and_write(self):
        with (
            patch.object(media.Collector, "recheck", side_effect=[None, ValueError("changed")]),
            self.assertRaisesRegex(ValueError, "changed"),
        ):
            media.export(self.run, execute=True)
        self.assertEqual(list((b.BASE / "exports").iterdir()), [])
