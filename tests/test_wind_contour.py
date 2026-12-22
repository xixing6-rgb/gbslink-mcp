"""Two cells sharing an analytic saddle. The test uses no vendor files or windows."""

import math
import sys
import unittest
from pathlib import Path

import numpy as np
import shapely as geo

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import wind_contour as contour
import wind_sections as w


class WarpedFaceTests(unittest.TestCase):
    def section(self, order=(0, 1, 2, 3), heights=(2, -1, 2, -1)):
        corners = [(0, 0), (1, 0), (1, 1), (0, 1)]
        points = np.array(
            [(x, y, z) for z4 in (heights, [-3] * 4, [3] * 4) for (x, y), z in zip(corners, z4)], float
        )
        sides = [(i, (i + 1) % 4, k + (i + 1) % 4, k + i) for k in (4, 8) for i in range(4)]
        info = {}
        locations, segments = w.edges(
            points,
            np.full(9, 4),
            np.array([order, *sides]).ravel(),
            np.array([0] * 5 + [1] * 4),
            np.array([1]),
            0,
            info,
        )
        self.assertEqual(info, {"four_cut_faces": 1, "chord_relative_tolerance": contour.TOLERANCE})
        self.assertGreater(len(set(segments[0]) & set(segments[1])), 3)
        parts = [contour.components(segments[k], locations, w.polygon) for k in (0, 1)]
        self.assertAlmostEqual(math.fsum(x[1] for x in parts), 1, places=12)
        shapes = geo.from_wkt([contour.geometry(x[0]) for x in parts])
        self.assertTrue(geo.coverage_is_valid(shapes))
        self.assertAlmostEqual(geo.union_all(shapes).area, 1, places=11)
        self.assertTrue(all(abs(x[1] - g.area) < 1e-10 for x, g in zip(parts, shapes)))
        return parts, shapes

    def test_analytic_area_and_single_field_sample_for_two_islands(self):
        (base, islands), shapes = self.section()
        # z = (1 + 3(1-2u)(1-2v))/2. The negative region consists of two pieces.
        t = 1 / 3
        negative = (1 - t + t * math.log(t)) / 2
        self.assertAlmostEqual(negative, islands[1], delta=2e-4)
        self.assertEqual(len(contour.rings(base[0])), 1)
        self.assertIsInstance(islands[0], contour.Components)
        self.assertEqual(shapes[1].geom_type, "MultiPolygon")
        self.assertEqual(len(shapes[1].geoms), 2)
        summary = w.stats([(0, *base, 1, 0, 0, 1, 2), (1, *islands, 5, 0, 0, 5, 4)])
        self.assertEqual(summary["section_cells"], 2)
        self.assertAlmostEqual(summary["area_m2"], 1)
        self.assertAlmostEqual(summary["speed_m_s"]["area_mean"], 1 + 4 * negative, delta=8e-4)

    def test_rotation_reversal_and_height_sign_preserve_branches(self):
        _, ref = self.section()
        for order in ((1, 2, 3, 0), (2, 1, 0, 3), (3, 2, 1, 0)):
            _, xy = self.section(order)
            self.assertLess(geo.hausdorff_distance(ref[1], xy[1]), 1e-8)
        _, xy = self.section(heights=(-2, 1, -2, 1))
        self.assertLess(geo.hausdorff_distance(ref[1], xy[0]), 1e-8)

    def test_exact_and_near_tie_are_ambiguous(self):
        for z in (1, 1 + 1e-13):
            with self.assertRaisesRegex(ValueError, "鞍点"):
                self.section(heights=(z, -1, 1, -1))

    def test_flat_or_crossed_projection_rejected(self):
        for q in ((0.5, 0, 2), (-1, 0.5, 2)):
            with self.assertRaisesRegex(ValueError, "退化面"):
                contour.split_quad([(0, 0, 2), (1, 0, -1), q, (0, 1, -1)], 0, [1, 2, 3, 4], {}, 0)

    def test_open_duplicate_and_nested_rings_are_invalid(self):
        points = dict(enumerate([(0, 0), (9, 0), (0, 9), (1, 1), (2, 1), (1, 2)]))
        ring = [(0, 1), (1, 2), (2, 0)]
        for lines in (ring[:-1], ring + [ring[0]], ring + [(3, 4), (4, 5), (5, 3)]):
            with self.assertRaisesRegex(ValueError, "多段"):
                contour.components(lines, points, w.polygon)
