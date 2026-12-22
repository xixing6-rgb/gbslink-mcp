"""Synthetic geometry and physical controls. No local project or installed solver required."""

import json
import math
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import light_model as m
import light_radiance as r
import light_review as review
import light_study as work
from examples.daylight_box import create

SKY = b"# installation comment removed\r\n\r\nvoid brightfunc skyfunc\r\n2 skybr skybright.cal\r\n0\r\n3 2 4.09e+001 0.00e+000\r\n"


class DataOnly(unittest.TestCase):
    def setUp(self):
        self.d = create()
        self.z = self.d["zones"][0]
        self.tri = self.d["base"]["triangles"]

    def reject(self):
        with self.assertRaises(ValueError):
            m.check_model(self.d)

    def test_room(self):
        p = m.check_model(self.d)
        self.assertEqual(p["zones"], {"课堂": 80})
        self.assertEqual(p["outdoor"], {"檐前": 60})
        self.assertEqual(p["base_triangles"], 22)
        self.assertEqual(list(p["variant_triangles"].values()), [0, 2, 2])
        self.assertEqual(p["reference_z_m"], 13.6)

    def test_indoor_only(self):
        self.d["outdoor"] = []
        self.assertFalse(m.check_model(self.d)["outdoor"])

    def test_face_repeated_on_top_of_original(self):
        _, a, b, c = self.tri[0]
        points = self.d["base"]["vertices"]
        self.d["variants"][0]["mesh"] = {
            "vertices": [points[c], points[b], points[a]],
            "triangles": [[1, 0, 1, 2]],
        }
        self.reject()

    def test_alternatives_may_reuse_faces(self):
        var = self.d["variants"]
        var[0]["mesh"] = var[1]["mesh"]
        self.assertEqual(list(m.check_model(self.d)["variant_triangles"].values()), [2, 2, 2])

    def test_duplicate_keys_and_encoding(self):
        for raw in (b'{"a":1,"a":2}', b'[{"p":"a","p":3}]', b'{"bad":', b"\xff", b""):
            with self.assertRaises(ValueError):
                m.decode(raw)

    def test_input_size(self):
        with self.assertRaises(ValueError):
            m.decode(b" " * 12_000_001)

    def test_no_paths_commands_devices(self):
        with tempfile.TemporaryDirectory() as p:
            for name in (
                "../x.json",
                r"x\foo.json",
                "c:/bad.json",
                "x.json:foo",
                "CON.json",
                "com1.json",
                "!cmd.json",
                "s.rad",
                "x.json\n",
                "demo.abc.json",
                None,
                True,
            ):
                with self.assertRaises(ValueError):
                    m.source(Path(p), name)

    def test_read_bytes_limits_and_root(self):
        with tempfile.TemporaryDirectory() as p:
            d = Path(p).resolve()
            file = d / "s.json"
            file.write_text("{}", encoding="utf8")
            self.assertEqual(m.read_bytes(file, d), b"{}")
            with self.assertRaises(ValueError):
                m.read_bytes(file, d, 1)
            with self.assertRaises(ValueError):
                m.read_bytes(file, d.parent)

    def test_no_ignored_script_field(self):
        self.d["base"]["rad"] = "!input"
        self.reject()

    def test_only_metre_units(self):
        self.d["units"] = "mm"
        self.reject()

    def test_no_formula_or_control_chars_in_labels(self):
        for name in ("=CMD()", "+4", "-1", "@a", "a,b", "a\tb", "a\nb", "!text", "x" * 13, "", False):
            self.z["name"] = name
            self.reject()

    def test_no_duplicate_names(self):
        self.d["variants"][0]["name"] = "Room"
        self.z["name"] = "room"
        self.reject()

    def test_material_types(self):
        for x in (
            ["glass", 0.99],
            ["diffuse", -0.2],
            ["diffuse", True],
            ["unknown", 0.3],
            ["glass", 0],
            ["text", "!cmd"],
        ):
            self.d["materials"][2] = x
            self.reject()

    def test_requires_used_glazing(self):
        for tri in self.tri:
            if tri[0] == 2:
                tri[0] = 0
        self.reject()

    def test_coordinates_finite_and_typed(self):
        for x in (math.nan, -math.inf, 1e8, True, False, "1.3", "!cmd"):
            self.z["points"][0][0] = x
            self.reject()

    def test_face_types(self):
        for row in ([1, -1, 3, 1], [0, 1, 2, 1000], [4, 2, 1, 3], [True, 1, 2, 3], [1, 2, 3, 4.0, 5], []):
            self.tri[0] = row
            self.reject()

    def test_degenerate(self):
        self.tri[0] = [0, 1, 1, 2]
        self.reject()

    def test_duplicate_by_coordinates_not_ids(self):
        self.d["base"]["vertices"] += self.d["base"]["vertices"][:3]
        v = len(self.d["base"]["vertices"])
        self.tri.append([1, v - 1, v - 2, v - 3])
        self.reject()

    def test_duplicate_sensor(self):
        self.d["outdoor"][0]["points"].append(self.z["points"][0])
        self.reject()

    def test_grid(self):
        for x in (0, True, -0.5, 0.67, 11):
            self.z["spacing_m"] = x
            self.reject()
        self.z["spacing_m"] = 0.5
        self.z["points"][7][2] += 0.02
        self.reject()

    def test_sensor_limit(self):
        self.z["points"] = [[i * 0.5, 0, 0.8] for i in range(1201)]
        self.reject()

    def test_no_free_solver_flags(self):
        for preset, lat, cut in [
            ("raw", 2, 5),
            ("study", 61, 5),
            ("fine", 36, False),
            ("fine", 36, 0),
            ("deep", math.nan, 5),
            ("preview", 36, math.inf),
        ]:
            with self.assertRaises(ValueError):
                m.settings(preset, lat, cut)

    def test_preview_hash(self):
        with tempfile.TemporaryDirectory() as p:
            d = Path(p).resolve()
            (d / "models").mkdir()
            raw = json.dumps(self.d).encode("ascii")
            (d / "models" / "r.json").write_bytes(raw)
            with patch.object(work.b, "BASE", d), patch("subprocess.Popen") as popen:
                result = work.submit("r.json")
                self.assertTrue(result["preview"])
                self.assertEqual(result["input_sha256"], m.sha(raw))
                self.assertFalse(result["native_verified"])
                with self.assertRaises(ValueError):
                    work.submit("r.json", execute=True, expected_sha256="0" * 64)
                with self.assertRaises(ValueError):
                    work.submit("r.json", execute=1)
                popen.assert_not_called()


class Physics(unittest.TestCase):
    def test_normal_transmission(self):
        rho = ((1.52 - 1) / (1.52 + 1)) ** 2
        for value in (0.01, 0.45, 0.65, 0.88, 0.91):
            k = r.normal(value)
            self.assertLessEqual(k, 1)
            self.assertAlmostEqual(value, (1 - rho) ** 2 * k / (1 - (rho * k) ** 2), 12)

    def test_two_references(self):
        refs, v = r.parse_rgb(b"100 100 100\n3 3 3\n99.9 99.9 99.9\n", 1)
        self.assertEqual(refs, [100, 99.9])
        self.assertEqual(v, [3])

    def test_reject_malformed_and_no_reference(self):
        for s in ("0 0 0", "nan 0 0", "100 100", "100 100 99", "-1 -1 -1", "101 101 101\n102 102 102"):
            with self.assertRaises(ValueError):
                r.parse_rgb(("100 100 100\n2 2 2\n" + s + "\n").encode(), 1)

    def test_first_hits(self):
        self.assertEqual(r.hits(b"sky\t\np0\np31\n", 3, 32), [1, 0, 0])
        for v in (b"*", b"Sky", b"p32", b"p1 p2", b"p-1", b"p0x1"):
            with self.assertRaises(ValueError):
                r.hits(v, 1, 32)

    def test_audit_directions(self):
        a = list(r.audit_vectors())
        self.assertEqual(len(a), r.DIAGNOSTIC)
        for u in a:
            self.assertAlmostEqual(math.hypot(*u), 1)
            self.assertGreater(u[2], 0)
        self.assertEqual(r.diagnostics(b"p0 " * 127 + b"sky " + b"p1 " * 128, 2, 2), [1, 0])

    def test_generated_sky_only(self):
        s = r.sky_description(SKY)
        self.assertNotIn("installation comment", s)
        self.assertIn("skybright.cal", s)
        for src in (
            SKY + b"!cmd",
            SKY.replace(b"skybright", b"other"),
            SKY.replace(b"3 2", b"3 1"),
            SKY.replace(b"4.09e+001", b"NaN"),
        ):
            with self.assertRaises(ValueError):
                r.sky_description(src)

    def test_numeric_scene(self):
        src = "".join(r.scene(create(), 0, r.sky_description(SKY)))
        self.assertNotIn("!", src)
        self.assertNotIn("课堂", src)
        self.assertEqual(src.count(" polygon "), 22)
        self.assertIn("void glass", src)

    def test_north_and_solar_time(self):
        self.assertEqual((len(r.CLOCK), r.CLOCK[0], r.CLOCK[-1]), (36, "T0905", "T1455"))
        dec = dict(r.SEASONS)
        w = list(r.sun_vectors(36, dec["winter"]))
        summ = list(r.sun_vectors(36, dec["summer"]))
        self.assertGreater(w[0][0], 0)
        self.assertLess(w[-1][0], 0)
        self.assertLess(w[17][1], 0)
        self.assertAlmostEqual(w[0][0], -w[-1][0])
        self.assertAlmostEqual(w[0][2], w[-1][2])
        self.assertGreater(summ[17][2], w[17][2])
        for v in w + summ:
            self.assertAlmostEqual(math.hypot(*v), 1)

    def test_below_horizon(self):
        def sky(pts, vecs):
            return b"sky " * len(pts) * len(vecs)

        engine = object.__new__(r.Engine)
        engine.visible = sky
        vals = engine.sunlight([(0, 0, 0)] * 2, 1, 60, -23.44)
        self.assertEqual(vals[0], 48)
        self.assertEqual(vals[17], 49)
        self.assertEqual(vals[:36], vals[36:])

    def test_denominator_both_references(self):
        d = create()
        d["outdoor"] = []
        stats = work.stats(d, 0, [99.5, 100], [1.995] * 79 + [1.994], {}, 2)
        self.assertEqual(stats["zones"][0]["count"], 79)

    def test_cross_both_directions(self):
        change = review.sensitivity([2, 1, 3], [1, 2, 3], 2)
        self.assertEqual(change["mean_shift"], 0)
        self.assertEqual(change["up"], change["down"])
        self.assertEqual(change["up"], 1)
        self.assertAlmostEqual(change["mae"], 2 / 3)
