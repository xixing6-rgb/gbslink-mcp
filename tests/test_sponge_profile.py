"""Only synthetic project facts and fake controls. No live dialog interaction."""

import ctypes as ct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import bridge as b
import handoff as h
import native_params as n
import native_report as nr
import native_tasks as tasks
import sponge_profile as sp


class SpongeTests(unittest.TestCase):
    def setUp(self):
        self.sample = {
            "address": "试验地址",
            "land_use": "办公用地",
            "building_use": "办公",
            "floor_area_m2": "1000.4",
            "green_percent": "40",
            "standard": "试验依据",
        }
        self.empty = {k: "" for k in self.sample}
        self.record = {}
        self.controls = {k: v[0] for k, v in sp.FIELDS.items()}

    def test_no_assumed_site_data(self):
        with self.assertRaisesRegex(ValueError, "总建筑面积"):
            sp.plan(self.empty, {"address": "确认地点"}, "", self.record)
        self.assertEqual(set(self.record["missing_inputs"]), (set(self.empty) - {"address"}) | {"zone"})
        self.assertNotIn("确认地点", str(self.record))

    def test_do_not_replace_or_reapply(self):
        self.assertEqual(sp.plan(self.sample, self.sample, "区域", self.record), {})
        with self.assertRaisesRegex(ValueError, "未覆盖"):
            sp.plan(self.sample, {"green_percent": "20"}, "区域", self.record)
        with self.assertRaisesRegex(ValueError, "未覆盖"):
            sp.plan(dict(self.sample, floor_area_m2="0"), {}, "区域", self.record)
        self.assertEqual(
            sp.plan(dict(self.sample, building_use=""), self.sample, "区域", self.record),
            {"building_use": "办公"},
        )

    def test_bad_inputs_stop_before_writing(self):
        for field, value in (
            ("address", " "),
            ("standard", "A\nB"),
            ("building_use", "a" * 121),
            ("address", "请输入密码"),
            ("standard", "ToKen=example"),
            ("green_percent", "100.1"),
            ("floor_area_m2", "0"),
            ("green_percent", 45),
            ("green_percent", "-1"),
            ("floor_area_m2", "NaN"),
            ("zone", "I区"),
        ):
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                sp.validate("SPON", {field: value})
        with self.assertRaises(ValueError):
            sp.validate("BPV", self.sample)
        self.assertTrue(sp.valid("green_percent", "0"))
        self.assertTrue(sp.valid("green_percent", "100.0"))

    def test_all_empty_writes_verified_and_repeat_is_read_only(self):
        values = dict.fromkeys(self.controls.values(), "")

        def set_text(ctrl, action, wp, lp):
            self.assertEqual(action, n.WM_SETTEXT)
            self.assertFalse(values[ctrl])
            values[ctrl] = ct.wstring_at(lp)
            return 1

        with (
            patch.object(n, "read_text", side_effect=values.get),
            patch.object(n, "api", side_effect=set_text) as send,
        ):
            for i in (6, 0):
                self.assertEqual(
                    sp.fill(self.controls, lambda: None, self.sample, "区", self.record), self.sample
                )
                self.assertEqual(len(self.record["overview_filled"]), i)
            self.assertEqual(send.call_count, 6)

    def test_decline_partial_edit_and_stop_after_first_readback_error(self):
        with patch.object(n, "read_text", return_value=""), patch.object(n, "api", return_value=1) as send:
            with self.assertRaises(ValueError):
                sp.fill(self.controls, lambda: None, {"address": "A"}, "区", self.record)
            send.assert_not_called()
            with self.assertRaisesRegex(ValueError, "回读"):
                sp.fill(self.controls, lambda: None, self.sample, "区", {})
            send.assert_called_once()

    def test_next_case_requires_complete_receipt_and_different_name(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(b, "CASES", Path(tmp)):
            r = Path(tmp) / "SPON"
            prev = r / "old" / "Office.dwg"
            next_file = r / "new" / "Plan.dwg"
            for p in (prev, next_file):
                p.parent.mkdir(parents=True)
                p.write_bytes(b"case")
            old = {
                "module": "SPON",
                "state": "blocked",
                "ended": 1,
                "host": {"pid": 42},
                "drawing": str(prev),
                "drawing_sha256": h.digest(prev),
            }
            with patch.object(tasks, "read_state", return_value=old):
                self.assertEqual(n.prior_report("SPON", next_file, "x")[1], prev)
                for path in (prev.with_name("Plan.dwg"), next_file.with_name("OFFICE.dwg")):
                    with self.assertRaises(ValueError):
                        n.prior_report("SPON", path, "x")
                old["state"] = "working"
                self.assertRaises(ValueError, n.prior_report, "SPON", next_file, "x")
                old["state"] = "exported"
                prev.write_bytes(b"changed")
                self.assertRaises(ValueError, n.prior_report, "SPON", next_file, "x")

    def test_preview_includes_only_the_requested_fields(self):
        with (
            patch.object(h, "case_path", return_value=Path("work.dwg")),
            patch.object(nr, "config", return_value="LJ_SC_HMZP"),
        ):
            r = nr.start("SPON", "work.dwg", sponge_overview={"green_percent": "30"})
            self.assertEqual(r["state"], "preview")
            self.assertEqual(r["sponge_overview"], {"green_percent": "30"})
            self.assertEqual(set(r["overview_fields"]), set(self.sample))
