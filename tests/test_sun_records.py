"""Synthetic DWG text exports. No vendor applications are started."""

from __future__ import annotations

from pathlib import Path
import csv
import json
import sys
import tempfile
import unittest
from unittest.mock import patch
from defusedxml import ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import handoff as h
import sun_records as s


HEADER = "handle,x_mm,y_mm,z_mm,label,aci\n"
GRID = "1,0,0,0,1+,7\n2,1000.0000,0,0,2,6\n3,0,1000,0,3,8\n"
SECOND = "4,0,0,0,1+,7\n5,1000,0,0,2+,6\n6,0,1000,0,3,8\n"
THIRD = "7,0,0,0,1+,7\n8,1000,0,0,2,6\nA,0,1000,0,3,8\n"


def records(path):
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


class SunLabelData(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.path = self.root / "主图.sun-样例.csv"
        self.out = self.root / "出图"
        self.dwg = self.root / "主图.dwg"
        self.dwg.write_bytes(b"test")
        self.write(GRID + SECOND + THIRD)

    def write(self, content):
        self.path.write_text(HEADER + content, encoding="utf-8-sig")

    def test_separate_same_grids_without_counting_them_three_times(self):
        full = s.export(self.path, self.out, drawing=self.dwg)
        self.assertEqual(full["state"], "repeated_grids")
        self.assertIsNone(full["selected_group"])
        self.assertNotIn("counts", full)
        self.assertNotIn("samples", full)
        self.assertFalse(full["native_verified"])
        self.assertEqual(
            [full[k] for k in ("group_count", "total_labels", "distinct_positions", "disagreement_count")],
            [3, 9, 3, 1],
        )
        self.assertEqual(full["groups"][2]["same_labels_as"], 1)
        self.assertEqual(full["groups"][1]["different_from_first"], 1)
        self.assertEqual(full["groups"][2]["source_data_rows"], [7, 9])
        self.assertEqual(full["sha256"], h.digest(self.out / "labels.csv"))
        self.assertEqual(full["drawing_sha256"], h.digest(self.dwg))
        self.assertEqual(records(self.out / "grid_02.csv"), records(self.path)[3:6])
        self.assertEqual(records(self.out / "positions.csv")[1]["label_02"], "2+")
        self.assertEqual(len(records(self.out / "counts.csv")), 9)
        self.assertTrue(Path(full["svg"]).is_file())
        ET.parse(full["svg"])
        for item in full["outputs"]:
            self.assertEqual(item["sha256"], h.digest(Path(item["file"])))
        self.assertEqual(full, json.loads(Path(full["summary"]).read_text("utf8")))

    def test_selected_grid_is_bound_to_whole_source_and_keeps_all_rows(self):
        selected = s.export(self.path, self.out, 2, h.digest(self.path))
        self.assertEqual(selected["state"], "group_selected")
        self.assertEqual(selected["counts"], {"1+": 1, "2+": 1, "3": 1})
        self.assertEqual(selected["samples"], 3)
        self.assertEqual(selected["selected_group"], 2)
        self.assertEqual(len(records(self.out / "counts.csv")), 3)
        self.assertEqual(len(records(self.out / "labels.csv")), 9)
        self.assertIn("组 02", "".join(ET.parse(selected["svg"]).getroot().itertext()))

    def test_no_arbitrary_group_or_stale_selection(self):
        original = h.digest(self.path)
        for index, sha in [(2, ""), (0, "f" * 64), (True, original), (-1, original), (4, original)]:
            with self.subTest(index=index), self.assertRaises(ValueError):
                s.export(self.path, self.out, index, sha)
        self.write(GRID + SECOND)
        with self.assertRaises(ValueError):
            s.export(self.path, self.out, 2, original)
        self.assertFalse(self.out.exists())

    def test_ambiguous_grids_keep_only_source(self):
        for i, part in enumerate(
            [
                SECOND.splitlines()[0] + "\n",
                "\n".join(SECOND.splitlines()[::-1]) + "\n",
                SECOND.replace("1000,0,0", "900,0,0"),
                SECOND.replace(",0,1+,7", ",100,1+,7"),
                SECOND.replace("4,0,0", "7,0,0"),
                "4,1000,0,0,2+,6\n5,0,0,0,1+,7\n6,0,1000,0,3,8\n",
            ]
        ):
            self.write(GRID + part)
            with self.subTest(i=i):
                out = self.root / f"bad_{i}"
                result = s.export(self.path, out)
                self.assertEqual(result["state"], "ambiguous_grid")
                self.assertEqual(result["group_count"], 0)
                self.assertEqual(result["groups"], [])
                self.assertFalse([p for p in out.iterdir() if p.suffix not in (".json", ".csv")])
                self.assertEqual(len(result["outputs"]), 1)
                self.assertEqual(h.digest(out / "labels.csv"), h.digest(self.path))
                with self.assertRaises(ValueError):
                    s.export(self.path, self.out, 1, h.digest(self.path))

    def test_invalid_rows_and_handle_reuse(self):
        for text in [
            "",
            GRID + "2,0,0,0,1+,7\n",
            GRID.replace("0,0,0", "nan,0,0"),
            GRID.replace("1+,", "=A1,"),
            GRID.replace("3,8", "3,300"),
            GRID.replace("1+,7", "1+,7,4"),
            GRID.replace("1+,7", "-1,7"),
            GRID.replace("2,1000", "0,1000"),
        ]:
            self.write(text)
            with self.subTest(row=text), self.assertRaises(ValueError):
                s.export(self.path, self.out)
        self.path.write_text("label,x_mm,y_mm,z_mm\n1+,0,0,0\n")
        with self.assertRaises(ValueError):
            s.export(self.path, self.out)

    def test_one_grid_preserves_mixed_notation(self):
        self.write(GRID.replace(",2,6", ",02:10,6").replace(",3,8", ",2.75+,8"))
        result = s.export(self.path, self.out)
        self.assertEqual(result["counts"], {"1+": 1, "02:10": 1, "2.75+": 1})
        self.assertEqual(result["state"], "single_grid")
        self.assertEqual(result["samples"], 3)
        self.assertEqual(result["selected_group"], 1)
        self.assertNotIn("group", records(self.out / "counts.csv")[0])
        self.assertNotIn("hours", result)

    def test_multi_page_legends_and_frequencies(self):
        self.write("".join(f"{i * 2 + 1:X},0,0,0,{i},1\n{i * 2 + 2:X},1000,0,0,0+,1\n" for i in range(7)))
        result = s.export(self.path, self.out)
        self.assertEqual(len(result["svg_pages"]), 3)
        self.assertEqual(len(result["legend"]), 8)
        self.assertEqual(sum(int(r["count"]) for r in records(self.out / "counts.csv")), 14)
        for path in result["svg_pages"]:
            ET.parse(path)

    def test_source_changed_while_rendering(self):
        for target in (self.dwg, self.path):

            def render(*args):
                target.write_bytes(b"changed")
                return []

            with (
                patch("sun_board.render", side_effect=render),
                self.assertRaisesRegex(ValueError, "制图期间"),
            ):
                s.export(self.path, self.out, drawing=self.dwg)
            self.assertFalse(self.out.exists())
            self.assertFalse(list(self.root.glob(".sun-*")))


if __name__ == "__main__":
    unittest.main()
