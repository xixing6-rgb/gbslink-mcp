"""Analytic two-cell cross section. No proprietary examples, CAD windows or external solvers."""

import csv
import math
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bridge as b
import vent_native as v
import wind_delivery as delivery
import wind_delta as delta
import wind_maps as maps
import wind_sections as w


def foam(path, rows, dimensions=""):
    head = f"FoamFile\n{{\n format ascii;\n class {w.CLASSES[path.name]};\n object {path.name};\n}}\n"
    if dimensions:
        kind = "vector" if path.name == "U" else "scalar"
        head += f"dimensions [{dimensions}];\ninternalField nonuniform List<{kind}> \n"
    head += f"{len(rows)}\n(\n"
    path.write_bytes((head + "\n".join(rows) + "\n)\n;\n").encode("ascii"))


class HorizontalTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        setup = patch.object(b, "BASE", self.root)
        setup.start()
        self.addCleanup(setup.stop)
        self.case = "2612212328S"
        self.run = "3" * 32
        self.folder = v.recovery_path(self.run, self.case)
        self.mesh = self.folder / "constant/polyMesh"
        self.mesh.mkdir(parents=True)
        for rel in ("system/fvSolution", "system/controlDict", "solver.log"):
            (self.folder / rel).parent.mkdir(exist_ok=True)
            (self.folder / rel).write_bytes(b"test")
        points = [(x, y, z) for x in [0, 1, 3] for y, z in [(0, 0), (1, 0), (1, 2), (0, 2)]]
        foam(self.mesh / "points", [f"({x} {y} {z})" for x, y, z in points])
        faces = [(4, 5, 6, 7), (0, 1, 2, 3), (8, 9, 10, 11)]
        for i in (0, 4):
            for j in range(4):
                a = i + j
                c = i + (j + 1) % 4
                faces.append((a, c, c + 4, a + 4))
        foam(self.mesh / "faces", ["4(" + " ".join(map(str, face)) + ")" for face in faces])
        foam(self.mesh / "owner", list("00100001111"))
        foam(self.mesh / "neighbour", ["1"] + ["-1"] * 10)
        (self.mesh / "boundary").write_bytes(
            b"2\n(\nfirst\n{\nnFaces 2;\nstartFace 1;\n}\nsecond\n{\nnFaces 8;\nstartFace 3;\n}\n)\n"
        )
        self.step = self.folder / "8"
        self.step.mkdir()
        foam(self.step / "U", ["(3 4 0)", "(0 0 2)"], "0 1 -1 0 0 0 0")
        foam(self.step / "p", ["-1", "2"], "0 2 -2 0 0 0 0")
        self.info = {
            "case": self.case,
            "iteration": 8,
            "cells": 2,
            "season": "夏季",
            "wind_speed_m_s": 4,
            "direction_deg": 270,
            "solver_reported_convergence": False,
        }
        self.bind()

    def bind(self):
        rec = v.inspect(self.folder)
        self.info.update(
            solver_files=v.evidence_hashes(self.folder, rec),
            field_velocity=rec["velocity"],
            field_pressure=rec["pressure"],
        )

    def test_cut_and_area_weights(self):
        cells = w.section(self.run, self.info, 1.5)
        self.assertEqual([r[2] for r in cells], [1, 2])
        self.assertEqual([r[6] for r in cells], [5, 2])
        self.assertEqual(w.stats(cells)["speed_m_s"]["area_mean"], 3)
        self.assertEqual(w.stats(cells)["kinematic_pressure_m2_s2"]["area_mean"], 1)
        self.assertEqual(w.stats(cells)["xy_bounds_m"], [0, 0, 3, 1])
        foam(self.mesh / "neighbour", ["1"])
        self.bind()
        self.assertEqual(w.section(self.run, self.info, 0.25), cells)

    def test_section_exports_with_explicit_nonconvergence_label(self):
        out = w.emit(self.root, self.run, [self.info], 1.5, True, True)
        self.assertTrue(all(p.is_file() for p in out))
        with out[0].open(encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual(len(rows), 2)
        self.assertTrue(rows[1]["polygon_xy_m"].startswith("POLYGON (("))
        self.assertEqual(rows[0]["solver_reported_convergence"], "False")
        for name in ("wind_speed", "wind_pressure"):
            labels = "".join(ET.parse(self.root / (name + ".svg")).getroot().itertext())
            self.assertIn("未声明收敛", labels)
        for key in ("speed_m_s", "kinematic_pressure_m2_s2"):
            self.assertAlmostEqual(sum(self.info["section"][key]["legend"]["area_share_percent"]), 100)

    def prepare_comparison(self):
        import shutil

        new = v.recovery_path(self.run, self.case, 12)
        shutil.copytree(self.folder, new)
        (self.folder / "8").rename(self.folder / "4")
        foam(self.folder / "4/U", ["(1 0 0)", "(0 0 4)"], "0 1 -1 0 0 0 0")
        rec = v.inspect(self.folder)
        rec.update(case=self.case, run=self.run, folder=str(self.folder))
        rec.update(solver_files=v.evidence_hashes(self.folder, rec))
        b.save(self.folder / "state.json", rec)
        self.info.update(
            baseline_u_sha256=rec["velocity"]["sha256"],
            iteration_cap=12,
            baseline_iteration=4,
            baseline_residuals_match=True,
        )

    def test_matched_area_change_can_cancel_in_signed_mean(self):
        self.prepare_comparison()
        out = w.emit(self.root, self.run, [self.info], 1.5, True, True)
        data = self.info["section"]["speed_change"]
        self.assertAlmostEqual(data["baseline_mean_m_s"], 3)
        self.assertAlmostEqual(data["signed_mean_m_s"], 0)
        self.assertAlmostEqual(data["mean_absolute_m_s"], 8 / 3)
        self.assertEqual(data["max_absolute_m_s"], 4)
        self.assertAlmostEqual(sum(data["area_share_percent"]), 100)
        self.assertAlmostEqual(data["area_share_percent"][0], 200 / 3)
        self.assertAlmostEqual(data["area_share_percent"][-1], 100 / 3)
        svg = self.root / "wind_delta_limit_12.svg"
        self.assertIn(svg, out)
        self.assertIn("2.6667", "".join(ET.parse(svg).getroot().itertext()))
        delivery.check_section(out[0], self.info, 12, self.run)
        with out[0].open(encoding="utf-8-sig") as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual([float(r["delta_speed_m_s"]) for r in rows], [4, -2])
        out[0].write_bytes(out[0].read_bytes().replace(b",-2.0", b",2.0"))
        with self.assertRaisesRegex(ValueError, "截面 CSV"):
            delivery.check_section(out[0], self.info, 12, self.run)

    def test_different_mesh_prevents_speed_difference(self):
        self.prepare_comparison()
        self.info["solver_files"]["constant/polyMesh/owner"] = "a" * 64
        with self.assertRaisesRegex(ValueError, "同网格"):
            delta.original_velocity(self.run, self.info)

    def test_baseline_field_changed_since_comparison(self):
        self.prepare_comparison()
        (self.folder / "4/U").write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "同网格"):
            w.emit(self.root, self.run, [self.info], 1.5, True, False)

    def test_empty_or_nonfinite_change_is_not_a_zero(self):
        for rows in ([], [(0, 1, 1)], [(1, math.nan, 1)], [(1, 0, math.inf)]):
            with self.assertRaises(ValueError):
                delta.summarise(rows)

    def test_wrong_units_and_malformed_neighbours_are_blocked(self):
        for invalid in (["1", "-1"], ["-1"] * 11, ["1"] + ["0"] * 10):
            foam(self.mesh / "neighbour", invalid)
            self.bind()
            with self.assertRaises(ValueError):
                w.section(self.run, self.info, 1.5)
        foam(self.mesh / "neighbour", ["1"])
        foam(self.step / "p", ["-1", "2"], "1 -1 -2 0 0 0 0")
        self.bind()
        with self.assertRaisesRegex(ValueError, "量纲"):
            w.section(self.run, self.info, 1.5)

    def test_no_extrapolation_and_no_implicit_data_repair(self):
        for height in (-1, 0, 2, math.inf, math.nan, True):
            with self.assertRaises(ValueError):
                w.emit(self.root, self.run, [self.info], height, False, False)
        with self.assertRaises(ValueError):
            w.polygon([(0, 1), (1, 2)], {0: (0, 0), 1: (1, 0), 2: (1, 1)})
        with self.assertRaises(ValueError):
            w.edges(
                np.zeros((3, 3)), np.array([3]), np.array([0, -1, 2]), np.array([0]), np.array([], int), 1
            )
        (self.step / "p").write_bytes(b"other")
        with self.assertRaisesRegex(ValueError, "变动"):
            w.section(self.run, self.info, 1.5)

    def test_chunk_splits_preserve_vertices_fields_and_cell_ids(self):
        reference = w.section(self.run, self.info, 1.5)
        for size in (1, 5, 22, 56, 123):
            with self.subTest(size=size), patch.object(w, "CHUNK_BYTES", size):
                self.assertEqual(w.section(self.run, self.info, 1.5), reference)

    def test_equal_aggregate_size_can_hide_a_broken_row(self):
        import hashlib

        for key, rows in (
            ("faces", ["4(1 2 3)", "3(0 1 2 3)"]),
            ("faces", ["3(1( 2 3)", "3(0 1 2)"]),
            ("points", ["(1 2)", "(0 1 2 3)"]),
            ("points", ["(1 2 3)", "0 1 2"]),
            ("owner", ["0 1", " ", "2"]),
            ("neighbour", ["0_1", "1"]),
        ):
            file = self.root / key
            foam(file, rows)
            with self.subTest(key=key, rows=rows), self.assertRaises(ValueError):
                w.load(file, hashlib.sha256(file.read_bytes()).hexdigest())

    def test_common_colour_bins_with_matching_zero_point(self):
        sample = w.stats(w.section(self.run, self.info, 1))
        series = [({"section": sample}, [])]
        bins = maps.chart_scale(series, True)
        self.assertEqual(bins[6], 0)
        self.assertAlmostEqual(bins[-1], -bins[0])
        self.assertGreaterEqual(bins[-1], 2)
        self.assertEqual(maps.colour_index(bins, bins[-1]), 11)
        self.assertEqual(maps.colour_index(bins, 0), 6)


if __name__ == "__main__":
    unittest.main()
