"""BECH hourly reader and report provenance, without any installed CAD license."""

import calendar
import csv
import datetime as dt
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from openpyxl import Workbook

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import native_excel as x
import native_report as r

EPOCH = dt.datetime(1899, 12, 30)


def hourly(year=2025):
    yield x.HEADERS
    start = dt.date(year, 1, 1)
    for i in range(8784 if calendar.isleap(year) else 8760):
        yield (
            start + dt.timedelta(days=i // 24),
            (i % 24) / 24,
            7 if i == 5 else 1,
            0,
            9 if i == 31 else 2,
            0,
            0,
            3,
            4,
        )


class Annual(unittest.TestCase):
    def test_regular_and_leap_years(self):
        for year, n in ((2024, 8784), (2025, 8760)):
            rows = x.parse_rows(hourly(year), EPOCH)
            report = x.statistics("overall", rows)
            self.assertEqual(len(rows), n)
            self.assertEqual(report["monthly"][1]["hours"], n - 8088)
            self.assertEqual(report["annual"]["heat_kwh"], 3 * n)
            self.assertEqual(report["annual"]["cool_kwh"], 4 * n)
            self.assertEqual(report["annual"]["heat_peak_kw"], 7)
            self.assertEqual(report["annual"]["cool_peak_kw"], 9)
            self.assertEqual(report["annual"]["cool_peak_at"], str(year) + "-01-02T07:00:00")
            self.assertEqual(sum(m["hours"] for m in report["monthly"]), n)

    def test_excel_epochs(self):
        date = dt.datetime(2025, 7, 15)
        for epoch in (EPOCH, dt.datetime(1904, 1, 1)):
            self.assertEqual(x.timestamp((date - epoch).days, 4 / 24, epoch), date.replace(hour=4))
        self.assertEqual(x.timestamp(date, dt.time(23), EPOCH), date.replace(hour=23))
        for time in (1, 0.555, dt.time(12, 1), float("nan")):
            with self.assertRaises(ValueError):
                x.timestamp(date, time, EPOCH)

    def test_wrong_unit_formula_blank_duplicate_missing_and_zero(self):
        rows = list(hourly())
        bad = list(x.HEADERS)
        bad[2] = "热负荷(W)"
        self.assertFalse(x.headers_match(bad))
        self.assertIsNone(x.parse_rows([bad, *rows[1:4]], EPOCH))
        for item in (None, "=A2", float("inf"), True, "NaN"):
            row = (*rows[1][:2], item, *rows[1][3:])
            with self.subTest(value=item), self.assertRaises(ValueError):
                x.parse_rows([x.HEADERS, row], EPOCH)
        for source in (
            rows[:-1],
            rows[:5] + rows[6:],
            rows[:9] + rows[8:],
            [x.HEADERS],
            [x.HEADERS] + [(*data[:2], *([0] * 7)) for data in rows[1:]],
        ):
            with self.assertRaises(ValueError):
                x.parse_rows(source, EPOCH)

    def test_workbook_report_and_csv(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            src = root / "cases/BECH/项目"
            src.mkdir(parents=True)
            dwg = src / "副本.dwg"
            dwg.write_bytes(b"fixture")
            report_run = "a" * 32
            folder = root / "studies" / report_run
            folder.mkdir(parents=True)
            book = Workbook(write_only=True)
            sheet = book.create_sheet("设计建筑")
            sheet.append(["全年负荷"])
            for row in hourly():
                sheet.append(row)
            file = folder / "BECH.xlsx"
            book.save(file)
            book.close()
            item = r.verify(file, "BECH")
            self.assertTrue(item["hourly_verified"])
            with self.assertRaises(ValueError):
                r.verify(file, "SUN")
            rec = dict(
                state="exported",
                run=report_run,
                report=item,
                module="BECH",
                drawing=str(dwg),
                drawing_sha256=x.h.digest(dwg),
                export_verified=True,
            )
            x.b.save(folder / "report.json", rec)
            with (
                patch.multiple(x.b, BASE=root, CASES=root / "cases"),
                patch.object(r.n, "ROOT", root / "studies"),
            ):
                annual = x.annual(str(dwg), report_run=report_run, export_csv=True, export_board=True)
                self.assertEqual(annual["annual"]["hours"], 8760)
                svg = Path(annual["board"][0]["file"])
                self.assertEqual(svg.suffix, ".svg")
                self.assertEqual(r.ET.parse(svg).getroot().tag.split("}")[-1], "svg")
                self.assertIn("全年逐时分布", svg.read_text(encoding="utf8"))
                self.assertEqual(annual["board"][0]["sha256"], x.h.digest(svg))
                for name, count in (("hourly", 8761), ("monthly", 13)):
                    path = next((root / "exports").rglob(name + ".csv"))
                    with path.open(encoding="utf-8-sig", newline="") as source:
                        self.assertEqual(len(list(csv.reader(source))), count)
                for filename in ("../other.xlsx", "x.xlsx:extra.xlsx", "~temp.xlsx", "invalid.xlsm"):
                    with self.assertRaises(ValueError):
                        x.source(str(dwg), filename, "")
                dwg.write_bytes(b"changed")
                with self.assertRaisesRegex(ValueError, "图纸"):
                    x.source(str(dwg), "", report_run)
                file.write_bytes(b"not the original")
                self.assertEqual(r.read(report_run)["state"], "evidence_changed")
                self.assertFalse(r.read(report_run)["export_verified"])

    def test_reject_matching_text_in_wrong_document(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "r.docx"
            with zipfile.ZipFile(file, "w") as z:
                z.writestr("[Content_Types].xml", "<Types/>")
                z.writestr("word/document.xml", "<document><t>日照分析" + "数据" * 80 + "</t></document>")
            self.assertEqual(r.verify(file, "SUN")["marker"], "日照分析")
            with self.assertRaisesRegex(ValueError, "标题"):
                r.verify(file, "BECH")


if __name__ == "__main__":
    unittest.main()
