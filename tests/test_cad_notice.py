"""Local service-loss recognition must never read credentials, launch or replay jobs."""

import ctypes as ct
import json
import sys
import tempfile
import unittest
from collections import deque
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import bridge as b
import cad_notice as notice
import cad_runtime as rt
import native_params as params
import native_tasks as tasks


class Notice(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.enterContext(
            patch.multiple(
                b,
                BUS=self.root / "exchange",
                BASE=self.root,
                CASES=self.root / "cases",
                JOBS=self.root / "jobs",
            )
        )
        self.enterContext(patch.object(notice, "_seen", deque(maxlen=64)))
        self.path = b.CASES / "CEEB" / "office.dwg"
        self.path.parent.mkdir(parents=True)
        self.path.write_bytes(b"AC1027" + bytes(12))
        self.ident = (120, 1000)

    def test_only_vendor_stop_sequences(self):
        for line in (
            "网络服务程序已经断开，请退出软件并检查网络服务程序!",
            "确定插入点：没有发现网络服务，禁止使用！",
            "没有发现网络服务,禁止使用!*取消*",
        ):
            self.assertTrue(notice.network_stop(line))
        for line in (
            "",
            None,
            1,
            "产品已授权",
            "网络版登入",
            "网络服务已断开",
            "找不到该产品授权信息!",
            "没有发现网络服务，禁止使用。其他说明",
            "取消",
        ):
            self.assertFalse(notice.network_stop(line))

    def test_target_is_in_command_bar(self):
        root = (30, 100, 1230, 1100)
        self.assertTrue(notice.in_status_area(root, (45, 1000, 1180, 1021)))
        for box in (
            (40, 125, 1200, 150),
            (40, 880, 1000, 1050),
            (40, 911, 150, 925),
            (0, 925, 1190, 945),
        ):
            self.assertFalse(notice.in_status_area(root, box))

    def test_probe_does_not_read_siblings_or_dialog_fields(self):
        # Synthetic hierarchy. Only the verified single-line bar may receive WM_GETTEXT.
        gui = Mock()
        classes = {
            1: "Afx:Main",
            2: "AfxWnd140u",
            3: "Afx:Line",
            4: "Afx:History",
            5: "Edit",
        }
        gui.IsWindowVisible.return_value = gui.IsWindowEnabled.return_value = True
        gui.IsIconic.return_value = False
        gui.GetClassName.side_effect = classes.get
        gui.GetDlgCtrlID.side_effect = {1: 0, 2: 1, 3: 2, 4: 500, 5: 2}.get
        gui.GetParent.side_effect = {2: 1, 3: 2, 4: 2, 5: 2}.get
        gui.FindWindowEx.side_effect = lambda parent, last, *_: {0: 3, 3: 4, 4: 0}[last]
        gui.GetWindowRect.side_effect = lambda k: (
            (0, 0, 900, 660) if k == 1 else (10, 607, 860, 626)
        )
        gui.GetAncestor.return_value = 1
        gui.EnumChildWindows.side_effect = lambda _, fn, arg: [
            fn(i, arg) for i in (2, 5, 3, 4)
        ]
        wp = SimpleNamespace(GetWindowThreadProcessId=lambda w: (0, 120))
        self.enterContext(patch.dict(sys.modules, win32gui=gui, win32process=wp))

        def send_text(w, msg, cap, dest, flags, ms, size):
            self.assertEqual((w, msg), (3, 13))
            self.assertLessEqual(ms, 200)
            buf = ct.create_unicode_buffer("没有发现网络服务，禁止使用！")
            ct.memmove(dest, buf, ct.sizeof(buf))
            ct.cast(size, ct.POINTER(ct.c_size_t))[0] = len(buf.value)
            return 1

        api = Mock()
        api.SendMessageTimeoutW.side_effect = send_text
        self.enterContext(patch.object(ct, "WinDLL", return_value=api, create=True))
        self.assertTrue(notice._prompt(120, 1))
        self.assertFalse(notice._prompt(121, 1))
        gui.IsIconic.return_value = True
        self.assertFalse(notice._prompt(120, 1))
        gui.IsIconic.return_value = False
        classes[2] = "#32770"
        self.assertFalse(notice._prompt(120, 1))
        classes[2] = "AfxWnd140u"
        gui.FindWindowEx.side_effect = None
        gui.FindWindowEx.return_value = 0
        self.assertFalse(notice._prompt(120, 1))
        self.assertEqual(api.SendMessageTimeoutW.call_count, 1)

    def test_probe_is_read_only_and_explicit_gate_persists_uid(self):
        with (
            patch.object(notice, "_identity", return_value=self.ident),
            patch.object(notice, "_prompt", return_value=True) as probe,
        ):
            notice.persist(120)
            self.assertFalse(b.BUS.exists())
            self.assertTrue(notice.disconnected(120, 30))
            self.assertFalse(b.BUS.exists())
            self.assertTrue(notice.disconnected(120, 30))
            probe.assert_called_once()
            notice.persist(120)
            self.assertEqual(
                b.read(notice._stop_path(self.ident)), {"pid": 120, "born_us": 1000}
            )
        notice._seen.clear()
        self.assertTrue(notice.marked(self.ident))
        self.assertFalse(notice.marked((120, 2000)))
        self.assertFalse(notice.marked((121, 1000)))

    def test_bad_marker_is_not_ignored(self):
        b.BUS.mkdir()
        path = notice._stop_path(self.ident)
        for text in (
            "",
            "{}",
            "error",
            " " * 300,
            '{"pid":120,"born_us":true}',
            '{"pid":42,"born_us":1}',
        ):
            path.write_text(text, encoding="utf8")
            with self.assertRaises(ValueError):
                notice.marked(self.ident)

    def test_process_switch_during_probe(self):
        with (
            patch.object(notice, "_identity", side_effect=[(120, 8), (120, 9)]),
            patch.object(notice, "_prompt", return_value=True),
            self.assertRaises(ValueError),
        ):
            notice.disconnected(120, 1)
        self.assertFalse(notice._seen)

    def test_runtime_blocks_even_if_plugin_was_ready(self):
        info = {"main_hwnd": 30, "license_disconnected": True}
        self.assertEqual(
            rt.classify(True, [120], info, [], ready=True), "license_disconnected"
        )
        self.assertEqual(
            rt.classify(True, [120], dict(info, license_missing=True), []),
            "license_missing",
        )
        entry = {
            "id": "1" * 32,
            "state": "ready",
            "host_verified": True,
            "module": "CEEB",
            "dwg": str(self.path),
            "pid": 120,
            "started": 22,
        }
        with (
            patch.object(rt, "window_state", return_value=info),
            patch.object(b, "sessions", return_value=[entry]),
            patch.object(notice, "persist") as save,
        ):
            result = b.submit(entry["id"], "PING", True)
            save.assert_called_once_with(120)
        self.assertEqual(result["state"], "license_disconnected")
        self.assertFalse(result["dispatched"])
        self.assertFalse(b.BUS.exists())
        self.assertFalse(b.JOBS.exists())

    def test_no_relaunch_or_background_worker(self):
        report = {
            "modules": [
                {
                    "state": "license_disconnected",
                    "pids": [120],
                    "next_step": rt.HINTS["license_disconnected"],
                }
            ]
        }
        with (
            patch.object(rt, "doctor", return_value=report),
            patch.object(notice, "persist"),
            patch.object(rt, "launch") as launch,
            patch.object(tasks, "spawn") as spawn,
            patch.object(tasks, "cad_lock", return_value=nullcontext()),
            patch.object(params, "ROOT", self.root),
        ):
            result = params.prepare("CEEB", str(self.path), True)
            self.assertFalse(result["dispatched"])
            with self.assertRaises(tasks.HostUnavailable) as cm:
                tasks.pin("CEEB", self.path, True)
            self.assertEqual(cm.exception.state, "license_disconnected")
            launch.assert_not_called()
            spawn.assert_not_called()

    def test_insertion_is_evidence_only(self):
        code = "LJ_BSBB"
        prompt = "确定插入点（左下角）或 [参考点(R)]<退出>:"
        self.assertEqual(rt.report_stage("CEEB", code, prompt), "ceeb_insertion_prompt")
        for module, menu, line in (
            ("CEEB", "LJ_TPBG", prompt),
            ("BPV", code, prompt),
            ("CEEB", code, prompt + "x"),
        ):
            self.assertIsNone(rt.report_stage(module, menu, line))
        data = {"menu": code, "idle": False, "stage": "ceeb_insertion_prompt"}
        response = SimpleNamespace(returncode=0, stdout=json.dumps(data).encode())
        with (
            patch.object(rt.subprocess, "run", return_value=response),
            patch.dict(b.CAT, CEEB={"actions": {code: ""}}),
        ):
            row = {}
            rt.busy_probe("CEEB", self.path, row)
        self.assertEqual(row["state"], "busy")
        self.assertFalse(row["cad_prompt_verified"])
        self.assertNotIn(prompt, str(row))
        self.assertIn("插入点", row["next_step"])
