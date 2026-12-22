"""Create work copies from local synthetic fixtures, including hostile names and stale previews."""

from __future__ import annotations

import hashlib
import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import bridge
from native_case import freeze
from native_params import prepare_interruption


class Copies(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        m = patch.object(bridge, "CASES", self.root)
        m.start()
        self.addCleanup(m.stop)
        self.folder = self.root / "CEEB" / "sample"
        self.folder.mkdir(parents=True)
        self.src = self.folder / "方案.dwg"
        self.src.write_bytes(b"AC1027" + "测试图".encode())
        self.buddy = self.folder / "input.ies"
        self.buddy.write_text("input", encoding="ascii")
        self.args = {
            "module": "CEEB",
            "drawing": "sample/方案.dwg",
            "case_id": "Run1",
            "companions": ["input.ies"],
        }

    def preview(self, **opts):
        return freeze(**(self.args | opts))

    def confirm(self, plan, **opts):
        return self.preview(execute=True, expected_plan_sha256=plan["plan_sha256"], **opts)

    def test_preview_read_only(self):
        with patch("subprocess.run", side_effect=AssertionError):
            a = self.preview()
            self.assertEqual(a, self.preview())
            self.assertEqual(a["state"], "preview")
            self.assertFalse((self.folder.parent / "work").exists())
            self.assertEqual(a["drawing_sha256"], hashlib.sha256(self.src.read_bytes()).hexdigest())

    def test_copy_and_no_overwrite(self):
        pre = self.preview()
        q = self.confirm(pre)
        dst = self.folder.parent / q["drawing"]
        self.assertEqual(q["state"], "copied")
        self.assertFalse(q["opened"])
        self.assertEqual(dst.name, "Run1.dwg")
        self.assertEqual(dst.read_bytes(), self.src.read_bytes())
        self.assertEqual((dst.parent / "input.ies").read_bytes(), self.buddy.read_bytes())
        self.assertEqual(
            json.loads((self.folder.parent / q["receipt"]).read_text("utf8"))["plan_sha256"],
            pre["plan_sha256"],
        )
        dst.write_bytes(b"separate")
        self.assertRaises(ValueError, self.confirm, pre)
        self.assertEqual(dst.read_bytes(), b"separate")
        self.assertTrue(self.src.read_bytes().startswith(b"AC1027"))

    def test_preserve_name(self):
        a = self.preview(preserve_name=True)
        self.assertEqual(self.confirm(a, preserve_name=True)["drawing"], "work/Run1/方案.dwg")

    def test_ignore_unlisted_results_and_locks(self):
        for f in ("old.docx", "side.ies", "test.dwl", "data.esr", "note.txt"):
            (self.folder / f).write_bytes(b"hello")
        q = self.confirm(self.preview())
        self.assertEqual(
            {p.name for p in (self.folder.parent / q["drawing"]).parent.iterdir()},
            {"Run1.dwg", "input.ies", "copy.json"},
        )

    def test_change_names_inputs_or_confirmations(self):
        pre = self.preview()
        for kw in ({"case_id": "Test2"}, {"preserve_name": True}, {"companions": []}):
            with self.assertRaises(ValueError):
                self.confirm(pre, **kw)
        with self.assertRaises(ValueError):
            self.preview(execute=True)
        self.buddy.write_bytes(b"changed")
        self.assertRaises(ValueError, self.confirm, pre)
        fresh = self.preview()
        self.src.write_bytes(b"AC1027other")
        self.assertRaises(ValueError, self.confirm, fresh)
        self.assertFalse((self.folder.parent / "work").exists())

    def test_dwg_and_companions(self):
        for b in (b"AC10", b"", b"not a DWG"):
            self.src.write_bytes(b)
            self.assertRaises(ValueError, self.preview)

    def test_bad_paths(self):
        for f in (
            "../BESI/sample/x.dwg",
            str(self.root / "elsewhere.dwg"),
            "sample/../sample/方案.dwg",
            "sample/方案.dwg:data",
            "sample/untrusted.dll",
            "sample/方案.dwg:foo.dwg",
        ):
            self.assertRaises(ValueError, self.preview, drawing=f)
        for allowed in (
            ["..\\input.ies"],
            ["1.scr"],
            ["test.dwg"],
            ["input.ies", "INPUT.IES"],
            ["input.ies:swap.txt"],
            ["CON.csv"],
            ["unseen.txt"],
            [".gbs/data.txt"],
            "input.ies",
            [True],
        ):
            self.assertRaises(ValueError, self.preview, companions=allowed)

    def test_id_is_one_component(self):
        for id_ in (
            "",
            "..",
            "-x",
            "_x",
            "com1",
            "PRN",
            "CoN",
            "lpt0.txt",
            "new/part",
            "abc.",
            "a " * 5,
            "中",
            "a" * 33,
        ):
            self.assertRaises(ValueError, self.preview, case_id=id_)

    def test_unexpected_hardlink(self):
        try:
            os.link(self.src, self.root / "alias.dwg")
        except OSError:
            self.skipTest("hardlinks not supported")
        self.assertRaises(ValueError, self.preview)

    def test_error_half_way_never_publishes(self):
        a = self.preview()
        with patch("shutil.copyfileobj", side_effect=OSError("simulated")):
            self.assertRaises(OSError, self.confirm, a)
        self.assertFalse((self.folder.parent / a["drawing"]).parent.exists())
        self.assertTrue(self.buddy.is_file())


class Failure(unittest.TestCase):
    before = {"pids": [20], "window": {"main_hwnd": 5}}

    def reason(self, next):
        return prepare_interruption({"module": "CEEB"}, self.before, next)

    def test_exit_no_assumed_licence_error(self):
        result = self.reason({"pids": [], "state": "not_running"})
        self.assertEqual(result["state"], "host_exited")
        self.assertFalse(result["open_verified"] or result["retried"])
        self.assertNotIn("授权", result["reason"])

    def test_replaced_or_ambiguous(self):
        for obj in ({"pids": [21]}, {"pids": [20, 21]}, {"pids": [20], "window": {"main_hwnd": 6}}):
            self.assertEqual(self.reason(obj)["state"], "host_changed")

    def test_same_pid_login(self):
        self.assertEqual(self.reason({"pids": [20], "state": "waiting_login"})["state"], "waiting_login")
        self.assertIsNone(self.reason({"pids": [20], "state": "loaded"}))
