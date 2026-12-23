import importlib.util
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np

import bridge as b
import light_model as lm
import wind_prism_fields as f
import wind_prism_grid as g
import wind_prism_inputs as inp
import wind_prism_job as job
import wind_prism_model as m

EXAMPLE = Path(__file__).resolve().parents[1] / "examples/wind_court.json"


def sample():
    return json.loads(EXAMPLE.read_bytes())


def settings():
    return m.settings("E", 4, "screen", 750, -1.3)


def small():
    return {
        "schema": m.SCHEMA,
        "units": "m",
        "prisms": [[0, 2.4, [[1, 1], [3, 1], [3, 3], [1, 3]]]],
        "plates": [[3, [[0, 0], [2, 0], [2, 2], [0, 2]]]],
        "walls": [],
        "terrain": [],
        "variants": [{"name": "A", "walls": []}, {"name": "B", "walls": [[0, -2, 0, 1, 0.6, 1.8]]}],
        "zones": [{"name": "庭院", "points": [[-1.5, 0.5, 1.5], [-1.3, 0.6, 1.5], [-0.5, 0.5, 1.5]]}],
    }


def tiny(*_):
    return np.arange(-4.0, 5.0), np.arange(-4.0, 5.0), np.linspace(0.0, 4.8, 9)


class ProjectWind(unittest.TestCase):
    def test_example(self):
        plan = m.check_model(sample())
        self.assertEqual(plan["total_probes"], 15)
        self.assertEqual(list(plan["variants"].values()), [0, 2])
        self.assertIs(m.FLAGS["native_verified"], False)

    def test_filenames_and_duplicate_keys(self):
        for name in ("AUX.json", "/escape.json", "../a.json", "a.json:evil", "a\\b.json"):
            with self.assertRaises(ValueError):
                m.source(EXAMPLE.parent, name)
        with self.assertRaises(ValueError):
            lm.decode(b'{"x":0,"x":1}')

    def test_ranges(self):
        for pos, bad in enumerate(("X", float("nan"), "fine", True, 63)):
            a = ["W", 4, "screen", 100, 0.2]
            a[pos] = bad
            with self.assertRaises(ValueError):
                m.settings(*a)
        for speed in (0, 13, True, -1, float("inf")):
            with self.assertRaises(ValueError):
                m.settings("W", speed, "screen", 50, 0)

    def test_model_errors(self):
        for key, val in [
            ("units", "mm"),
            ("script", "x"),
            ("prisms", []),
            ("plates", [[0, []]]),
            ("terrain", [[-0.24, [[0, 0], [1, 0], [1, 1]]]]),
            ("walls", [[1, 0, 1, 0, 0, 3]]),
            ("zones", [{"name": "bad", "points": [[0, 0, 1], [0, 0, 1]]}]),
            ("zones", [{"name": "=1+1", "points": [[0, 0, 1]]}]),
            ("variants", [{"name": "bad", "walls": [[0, 0, 1, 1, 0.5, 3]]}]),
            ("variants", [{"name": "A", "walls": []}, {"name": "b", "walls": []}]),
        ]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                m.check_model({**small(), key: val})

    def test_bad_polygons(self):
        for poly in ([[0, 0], [1, 0], [0, 0]], [[0, 0], [2, 2], [2, 0], [0, 2]], [[0, 0], [1, 0], [0, 70]]):
            with self.assertRaises(ValueError):
                m.polygon(poly)

    def test_all_cardinal_inputs(self):
        for direction, vec in [("W", "(2 0 0)"), ("E", "(-2 0 0)"), ("S", "(0 2 0)"), ("N", "(0 -2 0)")]:
            d = inp.inputs(b.BASE, direction, 2, 587)
            self.assertEqual(d["0/U"].count(vec.encode()), 4)
            self.assertIn(b"fixedValue; value uniform 0.06", d["0/k"])
            self.assertIn(b"fixedValue; value uniform 0.0025", d["0/epsilon"])
            self.assertIn(b"endTime 587;", d["system/controlDict"])
            self.assertIn(b"writeInterval 587;", d["system/controlDict"])
            self.assertIn(b"p 1e-4;", d["system/fvSolution"])

    def test_changed_template(self):
        with patch.object(inp, "read_bytes", return_value=b"#include other"), self.assertRaises(ValueError):
            inp.inputs(b.BASE, "W", 4, 20)

    def test_common_geometry_anchors(self):
        v = sample()["variants"]
        v[1]["walls"][1][3] = 6.99
        for key in m.PITCHES:
            for direction in m.DIRECTIONS:
                x, y, z = g.knots(key, direction, v)
                self.assertTrue(all(q in y for q in (6.99, 1.3, -1.3, -6.5)))
                self.assertIn(-10.4, x)
                self.assertIn(0.6, z)
                self.assertEqual(max(x.max(), y.max()), 312)
                self.assertEqual(min(x.max(), y.max()), 168)
                self.assertTrue(all(np.all(np.diff(a) > 0) for a in (x, y, z)))
        with self.assertRaises(ValueError):
            g.align(np.arange(10), {2.0, 2.02}, 1.0)

    def test_pin_and_hash_required(self):
        with (
            patch.object(b, "BASE", EXAMPLE.parent.parent),
            patch.object(m, "source", return_value=(EXAMPLE.read_bytes(), {})),
        ):
            for bad in ("", "0" * 64):
                with self.assertRaisesRegex(ValueError, "摘要"):
                    job.submit("a.json", execute=True, expected_sha256=bad)

    def test_status_flags_missing_worker_and_changed_receipt(self):
        with TemporaryDirectory() as root, patch.object(b, "JOBS", Path(root).resolve()):
            key = "a" * 32
            d = b.JOBS / key
            d.mkdir()
            info = dict(
                **m.FLAGS,
                kind=m.ROLE,
                job=key,
                model="test.json",
                state="running",
                pid=323,
                born=0,
                epoch=0,
            )
            b.save(d / "wind.json", info)
            with patch.object(job, "alive", return_value=False):
                self.assertEqual(b.status(key)["state"], "worker_interrupted")
                b.save(d / "wind.json", dict(info, meshes=[{}, {}, {}, {}], completed=1, remaining=4))
                self.assertEqual(job.status(key)["remaining"], 3)
                self.assertEqual(job.read_state(key)[1]["remaining"], 4)
            b.save(d / "wind.json", dict(info, state="done"))
            self.assertEqual(job.status(key)["state"], "invalid_results")
            b.save(d / "wind.json", dict(info, native_verified=True))
            with self.assertRaises(ValueError):
                job.status(key)

    def test_against_running(self):
        with patch.object(job, "status", return_value={"state": "running"}), patch.object(job, "job_dir"):
            with self.assertRaisesRegex(ValueError, "续算"):
                job.resume("a" * 32)

    def test_resume_wrong_input_pin(self):
        with patch.object(job, "status", return_value={"state": "error", "input_sha256": "b" * 64}):
            with self.assertRaisesRegex(ValueError, "摘要"):
                job.resume("a" * 32, True, "c" * 64)


@unittest.skipUnless(importlib.util.find_spec("scipy"), "需要 02-solvers.cmd 的 SciPy")
class Mesh(unittest.TestCase):
    def pre(self):
        with patch.object(g, "knots", side_effect=tiny):
            return g.preflight(small(), settings())

    def test_equal_air_and_different_faces(self):
        a, c = self.pre()
        self.assertEqual(a["cells"], c["cells"])
        self.assertEqual(a["active_plates"], 1)
        self.assertEqual(a["plate_mesh_area_m2"], 4.0)
        self.assertEqual(c["screen_interface_area_m2"], 3.6)
        self.assertEqual(a["probes"]["庭院"]["distinct_cells"], 2)
        self.assertNotEqual(a["screen_sha256"], c["screen_sha256"])

    def test_blocked_point(self):
        scene = small()
        scene["zones"][0]["points"][0] = [1.5, 1.5, 1.5]
        with patch.object(g, "knots", side_effect=tiny), self.assertRaisesRegex(ValueError, "测点"):
            g.preflight(scene, settings())

    def test_unresolved_screen(self):
        scene = small()
        scene["variants"][1]["walls"] = [[1, 1, 1, 2, 0, 1.8]]
        with patch.object(g, "knots", side_effect=tiny), self.assertRaisesRegex(ValueError, "挡片"):
            g.preflight(scene, settings())

    def test_same_grid_effect_rejected(self):
        scene = small()
        scene["variants"].append({"name": "C", "walls": [[0, -2, 0, 1, 0.61, 1.79]]})
        with patch.object(g, "knots", side_effect=tiny), self.assertRaisesRegex(ValueError, "相同"):
            g.preflight(scene, settings())

    def test_pair_normals_and_six_faces(self):
        with patch.object(g, "knots", side_effect=tiny):
            grid, ids, blocks, meta = g.geometry(small(), 1, "screen", "W")
        air = np.array(np.nonzero(ids >= 0))[::-1].T
        centre = np.column_stack([g.middle(a)[ix] for a, ix in zip(grid, air.T)])
        for direction in m.DIRECTIONS:
            owner, other, faces, sizes = g.poly(ids, blocks, direction)
            self.assertEqual(len(owner) + len(other), meta["cells"] * 6)
            self.assertEqual(sizes["inlet"], 64)
            self.assertEqual(sizes["outlet"], 64)
            k, j, i = np.unravel_index(faces, tuple(len(a) for a in grid[::-1]))
            pts = np.stack((grid[0][i], grid[1][j], grid[2][k]), axis=-1)
            normal = np.cross(pts[:, 1] - pts[:, 0], pts[:, 2] - pts[:, 0])
            middle = pts.mean(axis=1)
            self.assertTrue(np.all(np.sum(normal * (middle - centre[owner]), axis=1) > 0))
            self.assertTrue(
                np.all(np.sum(normal[: len(other)] * (middle[: len(other)] - centre[other]), axis=1) < 0)
            )
            facesets = collections_count(faces[len(other) :])
            self.assertEqual(sum(c == 2 for c in facesets.values()), 10)
            start = len(other)
            axis = m.DIRECTIONS[direction]
            self.assertTrue((normal[start : start + 64, :2] @ axis < 0).all())

    def test_air_pocket_removed(self):
        air = np.zeros((3, 3, 3), bool)
        air[0, 0, 0] = True
        air[-1, :, :] = True
        blocked = [np.zeros(t, bool) for t in [(3, 3, 4), (3, 4, 3), (4, 3, 3)]]
        self.assertEqual(g.linked(air, blocked), (1, 1))
        self.assertFalse(air[0, 0, 0])

    def test_write_read_tables(self):
        spec = small()
        with patch.object(g, "knots", side_effect=tiny), TemporaryDirectory() as folder:
            a = g.geometry(spec, 0, "screen", "N")
            g.monitor(a, spec)
            meta = g.save(Path(folder) / "constant/polyMesh", a, "N")
            self.assertEqual(len(job.hashset(Path(folder), job.MESH)), 5)
            n = meta["cells"]
            result = dict(U=np.tile([1.0, 2.0, 2.0], (n, 1)), p=np.zeros(n), residuals={}, continuity=[])
            summaries, planes = f.result_data(a, spec, settings(), result)
            self.assertEqual(summaries[0]["mean_m_s"], 3.0)
            self.assertEqual(summaries[0]["peak_ratio"], 0.75)
            self.assertEqual(planes["plan"]["cell"].shape, (8, 8))
            self.assertTrue(planes["section"]["fixed"] < 0)


def collections_count(faces):
    from collections import Counter

    return Counter(tuple(sorted(row)) for row in faces)
