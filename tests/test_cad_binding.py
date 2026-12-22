"""Window and COM doubles. These tests do not require a vendor installation."""

import sys
import threading
import unittest
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import cad_binding as cb
import cad_runtime as rt
import native_params as params


class BindingTests(unittest.TestCase):
    def setUp(self):
        self.ctx = ExitStack()
        self.addCleanup(self.ctx.close)
        self.pid = 72
        self.app = SimpleNamespace(HWND=45)
        self.path = Path("cases/BPV/分组 二/Pilot.dwg").absolute()
        self.doc = SimpleNamespace(
            HWND=57,
            FullName=str(self.path),
            Application=self.app,
            ReadOnly=False,
            GetVariable=lambda k: {"CPROFILE": "BPV2025", "CMDACTIVE": 0}[k],
        )
        self.app.ActiveDocument = self.doc
        self.g = Mock()
        self.wp = SimpleNamespace(GetWindowThreadProcessId=lambda root: (1, self.pid))
        self.ctx.enter_context(patch.dict(sys.modules, win32process=self.wp, win32gui=self.g))
        self.child = self.ctx.enter_context(patch.object(cb, "active_child", return_value=self.doc.HWND))
        self.caption = self.ctx.enter_context(
            patch.object(cb, "_caption", return_value=("BPV2025云授权版 - [P~.dwg]", True))
        )

    def matches(self):
        return cb.matches("BPV", self.path, self.pid, self.app.HWND)

    def test_no_short_match_without_bound_com_document(self):
        self.assertFalse(self.matches())
        self.assertTrue(cb.abbreviated(self.caption.return_value[0]))
        for title in ("[Paper.dwg]", "[P~.dxf]", "[~.dwg]", "[P~.dwg] extra", "[C:/P~.dwg]"):
            self.assertFalse(cb.abbreviated(title))
        self.caption.return_value = (f"文件 [{self.path}*]", False)
        self.assertTrue(self.matches())

    def test_short_match_expires_even_after_error(self):
        with self.assertRaisesRegex(RuntimeError, "stop"), cb.bound("BPV", self.path, self.doc):
            self.assertTrue(self.matches())
            raise RuntimeError("stop")
        self.assertFalse(self.matches())

    def test_same_initial_is_not_an_identity(self):
        with cb.bound("BPV", self.path, self.doc):
            for module, path, pid, owner in [
                ("BPV", self.path.with_name("Paper.dwg"), 72, 45),
                ("SPON", self.path, 72, 45),
                ("BPV", self.path, 73, 45),
                ("BPV", self.path, 72, 46),
            ]:
                self.assertFalse(cb.matches(module, path, pid, owner))
            self.child.return_value = 58
            self.assertFalse(self.matches())
            self.caption.return_value = (f"[{self.path}]", False)
            self.assertFalse(self.matches())

    def test_title_and_activity_changes_stop_access(self):
        with cb.bound("BPV", self.path, self.doc):
            self.caption.return_value = ("[P~.dwg]", False)
            self.assertFalse(self.matches())
            self.caption.return_value = ("[Q~.dwg]", True)
            self.assertFalse(self.matches())
            self.caption.return_value = (f"[{self.path}]", False)
            self.assertTrue(self.matches())
            self.child.side_effect = OSError("host closed")
            self.assertFalse(self.matches())

    def test_bad_com_identity_is_rejected_before_dispatch(self):
        for field, value in [
            ("ReadOnly", True),
            ("FullName", "other.dwg"),
            ("HWND", 0),
            ("GetVariable", lambda k: "VENT2025"),
        ]:
            with (
                patch.object(self.doc, field, value),
                self.assertRaises(ValueError),
                cb.bound("BPV", self.path, self.doc),
            ):
                self.fail("dispatched")
        self.app.ActiveDocument = SimpleNamespace(FullName=str(self.path), HWND=58)
        with self.assertRaises(ValueError), cb.bound("BPV", self.path, self.doc):
            self.fail("dispatched")

    def test_only_original_blank_window_may_continue(self):
        for text, minimized, matches in [
            ("[Drawing1.dwg]", False, True),
            ("[D~.dwg]", True, True),
            ("[D~.dwg]", False, False),
            ("[D~.dwg*]", True, False),
            ("[Drawing2.dwg]", False, False),
            ("[Other.dwg]", True, False),
        ]:
            self.caption.return_value = (text, minimized)
            self.assertEqual(cb.blank_matches(72, 45, 57), matches)
            self.assertFalse(cb.blank_matches(72, 45, 58))

    def test_shx_handle_and_request_must_still_match(self):
        stop = threading.Event()
        with patch.object(params, "_shx_dialog", return_value=11):
            self.assertFalse(params._ignore_once(72, 45, 57, 12, stop))
            stop.set()
            self.assertFalse(params._ignore_once(72, 45, 57, 11, stop))
            self.g.PostMessage.assert_not_called()
            stop.clear()
            self.assertTrue(params._ignore_once(72, 45, 57, 11, stop))
            self.g.PostMessage.assert_called_once_with(11, params.WM_COMMAND, 2, self.g.GetDlgItem(11, 2))

    def test_doctor_only_confirms_path_after_positive_probe(self):
        for code in (0, 1):
            row = {"state": "loaded"}
            reply = SimpleNamespace(returncode=code, stdout=b'{"idle":true,"menu":null}')
            with patch.object(rt.subprocess, "run", return_value=reply):
                rt.busy_probe("BPV", self.path, row)
            self.assertEqual(row.get("cad_drawing_match", False), code == 0)
            self.assertEqual(row["cad_idle"], True if not code else None)
