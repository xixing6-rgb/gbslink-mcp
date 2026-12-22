"""Strict read-only interpretation of the recognized VENT residualControl block."""

from __future__ import annotations

import csv
import hashlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import wind_quality as qa
import wind_reference as ref

GOOD = b"""
/* text in a comment: SIMPLE { residualControl { U 1; } } */
SIMPLE
{
    pRefCell 0;
    residualControl
    {
       U 1e-2;
       p 0.1;  // p 1;
       "(k|epsilon|omega)" 0.05;
    }
}
"""


class ControlTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.file = self.root / "system/fvSolution"
        self.file.parent.mkdir()
        self.file.write_bytes(GOOD)
        self.hash = {"system/fvSolution": hashlib.sha256(GOOD).hexdigest()}
        self.data = {q: [1e-9] * 55 for q in ("Ux", "Uy", "Uz", "p", "k", "omega")}
        self.data["Uz"] = [0.009] * 4 + [0.01, 0.01] + [0.014] * 49

    def test_exact_group_and_quoted_name(self):
        limits = ref.references(GOOD, self.data)
        self.assertEqual(limits, {"Ux": 0.01, "Uy": 0.01, "Uz": 0.01, "p": 0.1, "k": 0.05, "omega": 0.05})
        self.assertEqual(ref.references(GOOD, ["epsilon"]), {"epsilon": 0.05})

    def test_unknown_or_ambiguous_dictionaries_get_no_default(self):
        for raw in (
            GOOD + GOOD,
            GOOD.replace(b"U 1e-2;", b"U 2; U 1;"),
            b"#include external\n" + GOOD,
            GOOD.replace(b"U 1e-2;", b"U $x;"),
            GOOD.replace(b"1e-2", b"1e999"),
            GOOD.replace(b"1e-2", b"0"),
            GOOD.replace(b"1e-2", b"-1"),
            GOOD.replace(b"SIMPLE", b"PISO"),
            GOOD.replace(b"(k|epsilon|omega)", b"(.*)"),
            GOOD.replace(b"U 1e-2;", b""),
            GOOD.replace(b"U 1e-2;", b"U 1e-2; Uy 0.4;"),
            b"",
        ):
            with self.subTest(sample=raw):
                self.assertIsNone(ref.references(raw, self.data))

    def test_window_never_sets_convergence_and_includes_exact_cutoff(self):
        values = ref.compare(self.root, self.hash, self.data)
        self.assertEqual((values["start"], values["end"]), (6, 55))
        self.assertEqual(values["fields"]["Uz"]["at_or_above"], 50)
        self.assertEqual(values["fields"]["Uz"]["median"], 0.014)
        self.assertEqual(values["fields"]["k"]["at_or_above"], 0)
        self.assertNotIn("solver_reported_convergence", values)
        self.assertNotEqual(ref.shade(0.99), ref.shade(1))

    def test_short_history_no_leading_padding(self):
        values = ref.compare(self.root, self.hash, {k: v[:3] for k, v in self.data.items()})
        self.assertEqual((values["start"], values["end"]), (1, 3))
        self.assertEqual(values["fields"]["Ux"]["first_initial"], [1e-9] * 3)
        self.assertIsNone(ref.compare(self.root, self.hash, {**self.data, "Uy": [0.2]}))

    def test_csv_and_svg_keep_exact_season_and_logged_outcome(self):
        info = {
            "case": "2612123456A",
            "season": "过渡季",
            "solver_reported_convergence": False,
            "solver_files": self.hash,
            "residual_reference": ref.compare(self.root, self.hash, self.data),
        }
        files = ref.export(self.root, [info], 400, True, True)
        csvfile = self.root / "wind_reference_limit_400.csv"
        self.assertIn(csvfile, files)
        raw = csvfile.read_bytes()
        self.assertEqual(raw, ref.csv_bytes([info]))
        rows = list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))))
        self.assertEqual(len(rows), 300)
        self.assertEqual(rows[0]["season"], "过渡季")
        self.assertEqual(rows[-1]["iteration"], "55")
        self.assertTrue(all(r["solver_reported_convergence"] == "False" for r in rows))
        svg = ET.parse(self.root / "wind_reference_limit_400.svg").getroot()
        self.assertIn("未声明收敛", "".join(svg.itertext()))
        self.assertEqual(ref.export(self.root, [info, {}], 0, True, True), [])

    def test_digest_checked_before_parsing(self):
        self.file.write_bytes(GOOD.replace(b"0.1", b"0.3"))
        with self.assertRaisesRegex(ValueError, "复跑证据"):
            ref.compare(self.root, self.hash, self.data)

    def test_checkpoint_needs_both_fields_at_same_step(self):
        folder = self.root / "4"
        folder.mkdir()
        original = {"4/" + k: hashlib.sha256(k.encode()).hexdigest() for k in ("U", "p")}
        self.assertIsNone(qa.checkpoint(self.root, 4, original)["match"])
        (folder / "U").write_bytes(b"U")
        self.assertIsNone(qa.checkpoint(self.root, 4, original)["match"])
        (folder / "p").write_bytes(b"p")
        self.assertTrue(qa.checkpoint(self.root, 4, original)["match"])
        (folder / "U").write_bytes(b"U2")
        self.assertFalse(qa.checkpoint(self.root, 4, original)["match"])
