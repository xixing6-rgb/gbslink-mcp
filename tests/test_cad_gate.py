"""Test sign-in and ambiguous licence notices without inspecting a real desktop."""

import os
import subprocess
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import psutil

import cad_runtime as rt
import native_tasks as tasks


class Probe(unittest.TestCase):
    def inspect(self, outcome):
        args = {"side_effect": outcome} if isinstance(outcome, Exception) else {"return_value": outcome}
        row = {"state": "loaded", "cad_idle": True, "cad_drawing_match": True, "cad_stage": "stale"}
        with patch.object(rt.subprocess, "run", **args) as call:
            rt.busy_probe("CEEB", Path("test.dwg"), row)
        self.assertEqual(call.call_count, 1)
        self.assertEqual(call.call_args.kwargs["timeout"], row["cad_probe_timeout_s"])
        self.assertGreaterEqual(row["cad_probe_elapsed_s"], 0)
        self.assertNotIn("stale", str(row))
        self.assertNotIn("private", str(row))
        return row

    def test_timeout_no_duplicate(self):
        row = self.inspect(subprocess.TimeoutExpired("private", 30))
        self.assertEqual(row["cad_probe"], "timeout")
        self.assertIsNone(row["cad_idle"])
        self.assertNotIn("cad_drawing_match", row)

    def test_probe_unavailable(self):
        for value in (SimpleNamespace(returncode=1, stdout=b"private"), OSError("private")):
            row = self.inspect(value)
            self.assertEqual(row["cad_probe"], "unavailable")
            self.assertIsNone(row["cad_idle"])

    def test_no_fallback_from_invalid_response(self):
        for value in (b"private", b"{}", b'{"idle":1,"menu":null}'):
            row = self.inspect(SimpleNamespace(returncode=0, stdout=value))
            self.assertEqual(row["cad_probe"], "invalid_response")
            self.assertIsNone(row["cad_idle"])

    def test_genuine_busy_and_idle(self):
        for active in (True, False):
            reply = b'{"idle":false,"menu":null}' if active else b'{"idle":true,"menu":null}'
            row = self.inspect(SimpleNamespace(returncode=0, stdout=reply))
            self.assertIs(row["cad_idle"], not active)
            self.assertEqual(row["cad_probe"], "busy" if active else "idle")


class AccessNotice(unittest.TestCase):
    def test_review_is_not_a_diagnosis(self):
        self.assertEqual(rt.notice_kind("模块授权不可用，授权到期或网络异常"), "license_review")
        self.assertIsNone(rt.notice_kind("网络模块授权尚未到期"))
        self.assertIsNone(rt.notice_kind("网络版登入"))
        self.assertIsNone(rt.notice_kind("模块计算已完成"))
        self.assertIsNone(rt.notice_kind("网络正常，试用到期"))
        self.assertIsNone(rt.notice_kind("网络模块授权到期" + "X" * 170))

    def test_vendor_disconnected_and_missing(self):
        self.assertEqual(rt.notice_kind("找不到该产品授权信息!"), "license_missing")
        self.assertEqual(
            rt.notice_kind("网络服务程序已经断开，请退出软件并检查网络服务程序"), "license_disconnected"
        )

    def test_priority_before_plugin(self):
        w = {"license_review": True, "protected": True, "modal": True, "login": True}
        self.assertEqual(rt.classify(True, [100], w, [], ready=True), "license_review")
        self.assertEqual(rt.classify(True, [100, 101], w, []), "host_not_unique")
        with patch.object(rt, "window_state", return_value=w):
            self.assertEqual(rt.check_session(100, Path("x.dwg")), "license_review")
        self.assertEqual(rt.access_state({"login": True, "modal": True}), "waiting_login")
        self.assertIsNone(rt.access_state({"modal": True}))

    def test_gate_in_running_report(self):
        pid = os.getpid()
        host = {"pid": pid, "hwnd": 10, "born": psutil.Process().create_time()}
        with (
            patch("cad_connect.hosts", return_value=[pid]),
            patch.object(
                rt, "window_state", return_value={"main_hwnd": 10, "license_review": True, "protected": True}
            ),
        ):
            with self.assertRaises(tasks.HostUnavailable) as err:
                tasks.same_host(host, "SUN")
        self.assertEqual(err.exception.state, "license_review")
        self.assertFalse(err.exception.result({})["dispatched"])

    def test_hwnd_change(self):
        pid = os.getpid()
        host = {"pid": pid, "hwnd": 10, "born": psutil.Process().create_time()}
        with (
            patch("cad_connect.hosts", return_value=[pid]),
            patch.object(rt, "window_state", return_value={"main_hwnd": 20}),
            self.assertRaises(ValueError),
        ):
            tasks.same_host(host, "SPON")
