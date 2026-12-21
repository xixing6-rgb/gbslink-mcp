"""Offline checks. No installed CAD, queue or user desktop required."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import native_params as n
import vent_native as v


class DialogTests(unittest.TestCase):
    def test_ranges(self):
        for name, invalid in [
            (n.SUN, {"start": "8:00"}),
            (n.SUN, {"end": "24:00"}),
            (n.SUN, {"step_minutes": "0"}),
            (n.SUN, {"standard": "其他"}),
            (n.DALI, {"ceiling": "1.5"}),
            (n.DALI, {"city": "北京"}),
            (n.VENT, {"project": "a\nb"}),
            (n.WIND, {"max_m": "nan"}),
            (n.WIND, {"iterations": "1e4"}),
            (n.WIND, {"min_m": "-1"}),
            ("登录", {}),
        ]:
            with self.subTest(name=name, invalid=invalid), self.assertRaises(ValueError):
                n.validated(name, invalid)
        with self.assertRaises(ValueError):
            n.validated(n.SUN, {"start": "17:00"}, {"end": "16:00"})
        with self.assertRaises(ValueError):
            n.validated(n.WIND, {"min_m": "16"}, {"max_m": "8"})

    def test_preview(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(n.b, "CASES", Path(tmp)),
            patch.object(n, "document") as cad,
        ):
            folder = Path(tmp) / "SUN"
            folder.mkdir()
            (folder / "x.dwg").touch()
            (Path(tmp) / "outer.dwg").touch()
            n.operate(n.SUN, "x.dwg", {"step_minutes": "2"}, "preview")
            for bad in ([-1, 0, 0, 0], [0, 0, 200000, 4], [1, 2], ["0", 2, 5, 6]):
                with self.assertRaises(ValueError):
                    n.operate(n.SUN, "x.dwg", {}, "preview", region_mm=bad)
            with self.assertRaises(ValueError):
                n.operate(n.SUN, "../outer.dwg", {}, "read")
            with self.assertRaises(ValueError):
                n.operate(n.SUN, "x.dwg", {"start": "10:00"}, "read")
            with self.assertRaises(ValueError):
                n.operate(n.WIND, "x.dwg", {"iterations": "100"}, "apply")
            cad.assert_not_called()

    def test_restore_after_error_and_conflict(self):
        for change in (False, True):
            params = dict(start="08:00", end="16:00")
            record = dict(
                dialog=n.SUN, values={"start": "09:00"}, expected=params.copy(), region_mm=[0, 0, 1, 1]
            )

            def window(name, path, values, action, expect):
                before = params.copy()
                if expect is not None:
                    self.assertEqual(before, expect)
                if action == "apply":
                    params.update(values)
                return dict(before=before, readback=params.copy())

            def fail(*args):
                if change:
                    params["end"] = "18:00"
                raise RuntimeError("test failure")

            with patch.object(n, "open_read", window), patch.object(n, "sun_region", fail):
                with self.assertRaises(RuntimeError):
                    n.trial(record, None, lambda: None)
            self.assertEqual(record["restored"], not change)
            self.assertEqual(params["end"], "18:00" if change else "16:00")
            self.assertEqual(params["start"], "09:00" if change else "08:00")

    def test_missing_expected(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(n, "ROOT", Path(tmp)),
            patch.object(n, "open_read") as reader,
        ):
            p = Path(tmp) / "x.dwg"
            p.touch()
            result = n.exchange(
                dict(dialog=n.SUN, values={"step_minutes": "3"}, mode="apply", expected={}), p
            )
            self.assertEqual(result["state"], "blocked")
            reader.assert_not_called()


class WindTests(unittest.TestCase):
    def test_false_success_and_nonfinite(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp).resolve()
            (p / "log.txt").write_text("done")
            self.assertEqual(v.inspect(p)["state"], "no_mesh")
            mesh = p / "constant/polyMesh"
            mesh.mkdir(parents=True)
            for name in ("faces", "points", "owner", "neighbour"):
                (mesh / name).write_bytes(b"123")
            (p / "0").mkdir()
            self.assertEqual(v.inspect(p)["state"], "no_fields")
            d = p / "20"
            d.mkdir()
            for key, field in [("U", "(3 4 0)"), ("p", "nan"), ("p", "2")]:
                (d / key).write_text("internalField nonuniform List<scalar>\n1\n(\n" + field + "\n)\n")
                if field != "2":
                    self.assertEqual(v.inspect(p)["state"], "incomplete_fields")
            self.assertEqual(v.inspect(p)["velocity"]["maximum"], 5)

    def test_wind_settings(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp).resolve()
            (p / "paras.fcmn.ini").write_bytes(
                "[求解]\n迭代次数=200\n[风]\n季节=2\n风速=3.7\n风向=225\n".encode("gbk")
            )
            self.assertTrue(v.check(p, {"iterations": "200"})["matched"])
            self.assertFalse(v.check(p, {"iterations": "199"})["matched"])
            with self.assertRaises(ValueError):
                v.recover("a" * 32, "../x", True)


if __name__ == "__main__":
    unittest.main()
