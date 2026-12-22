"""Identity, non-replay and drawing evidence. Never attach to a user's CAD session."""

from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
import os
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import psutil
import bridge as b
import cad_runtime as rt
import native_params as params
import native_tasks as tasks
from handoff import digest


class Runtime(unittest.TestCase):
    def test_install_checks_version_ranges_and_platform_markers(self):
        import diagnose

        (self.root / "requirements.txt").write_text(
            "# core\nnumpy>=2.1,<3\nmatplotlib==3.11.2\nother==1; python_version < '2.0'\npypdf==7.4.2\n",
            encoding="utf8",
        )

        def versions(name):
            if name == "pypdf":
                raise diagnose.metadata.PackageNotFoundError(name)
            return {"numpy": "2.5.5", "matplotlib": "3.11.1"}[name]

        with patch.object(diagnose.metadata, "version", side_effect=versions):
            actual = {row["package"]: row["matches"] for row in diagnose.dependencies()}
        self.assertEqual(actual, {"numpy": True, "matplotlib": False, "pypdf": False})

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        mocks = patch.multiple(
            b,
            BASE=self.root,
            CASES=self.root / "cases",
            BUS=self.root / "exchange",
            JOBS=self.root / "jobs",
            CAT={**b.CAT, "BPV": dict(installed=True, actions={})},
        )
        mocks.start()
        self.addCleanup(mocks.stop)
        self.path = b.CASES / "BPV" / "项目 甲.dwg"
        self.path.parent.mkdir(parents=True)
        b.BUS.mkdir()
        self.path.write_bytes(b"AC1027" + bytes(40))
        self.run = "d" * 32
        self.pid = os.getpid()
        self.born = psutil.Process().create_time()

    def test_profile_must_be_exact(self):
        self.assertEqual(rt.profile_of(["/P", "bpv2025", "/nologo"]), "BPV")
        for args in ([], ["BPV2025"], ["/p"], ["/p", "BPV20250"], ["/p", "BPV2025", "/p", "VENT2025"]):
            self.assertIsNone(rt.profile_of(args))

    def test_preflight_order(self):
        self.assertEqual(rt.classify(False, [], {}, []), "not_installed")
        self.assertEqual(rt.classify(True, [], {}, []), "not_running")
        self.assertEqual(rt.classify(True, [1, 1], {}, []), "host_not_unique")

        def state(**kw):
            return rt.classify(True, [1], dict(main_hwnd=8, **kw), [], ready=True)

        self.assertEqual(state(login=True, modal=True, protected=True), "waiting_login")
        self.assertEqual(state(login=True, license_missing=True, modal=True), "license_missing")
        self.assertEqual(state(protected=True, missing_shx=True), "operator_required")
        self.assertEqual(state(title_match=False), "another_drawing_active")
        self.assertEqual(state(missing_shx=True, modal=True), "missing_shx")
        self.assertEqual(state(modal=True), "dialog_open")
        self.assertEqual(state(), "ready")
        for kwargs, outcome in (({"busy": True}, "busy"), ({"conflict": True}, "different_plugin_loaded")):
            self.assertEqual(rt.classify(True, [1], {"main_hwnd": 1}, [], ready=True, **kwargs), outcome)
        self.assertEqual(rt.classify(True, [1], {"main_hwnd": 1}, ["swr_Sunlight.zrx"]), "module_not_ready")

    def test_license_prompt_must_match_only_the_vendor_error(self):
        for msg in ("找不到该产品授权信息!", "找不到该产品授权信息！", " 找不到该产品授权信息。 "):
            self.assertTrue(rt.license_notice(msg))
        for msg in ("授权", "账号或口令错误", "网络版登入", "找不到该产品授权信息！其他提示", ""):
            self.assertFalse(rt.license_notice(msg))
        with (
            patch.object(rt, "doctor", return_value={"modules": [{"state": "license_missing"}]}),
            patch.object(rt, "launch") as launch,
            patch.object(tasks, "cad_lock", return_value=nullcontext()),
            patch.object(params, "ROOT", self.root),
        ):
            result = params.prepare("BPV", str(self.path), True)
            self.assertEqual(result["state"], "license_missing")
            launch.assert_not_called()

    def test_binding_needs_same_pid_birth_and_profile(self):
        target = b.BUS / (self.run + ".session")
        text = "BPV\t" + str(self.path) + "\tready\t\t2026-01-01"
        target.write_text(text, encoding="utf8")
        self.assertEqual(b.sessions()[0]["state"], "upgrade_required")
        with self.assertRaises(ValueError):
            b.submit(self.run, "PING", True)

        def write(ts):
            stamp = round(ts * 10_000_000) + 116444736000000000
            target.write_text(text + f"\t{self.pid}\t{stamp}", encoding="utf8")

        with patch.object(rt, "host_ids", return_value={"BPV": [self.pid]}):
            write(self.born - 20)
            self.assertEqual(b.sessions()[0]["state"], "host_changed")
            write(self.born)
            self.assertTrue(b.submit(self.run, "PING")["preview"])
            self.assertFalse((b.BUS / (self.run + ".req")).exists())
            os.utime(target, (1, 1))
            self.assertEqual(b.sessions()[0]["state"], "stale")
        write(self.born)
        with patch.object(rt, "host_ids", return_value={"SUN": [self.pid]}):
            self.assertEqual(b.sessions()[0]["state"], "host_changed")

    def test_disconnected_worker_never_replayed(self):
        f = self.root / self.run / "report.json"
        f.parent.mkdir()
        b.save(f, dict(run=self.run, state="queued", time=time.time() - 80))
        read = lambda: tasks.read_state(self.root, self.run, f.name)
        self.assertEqual(read()["state"], "worker_interrupted")
        self.assertEqual(b.read(f)["state"], "queued")
        b.save(f, dict(run=self.run, state="waiting_document", time=0, pid=self.pid, born=self.born))
        self.assertEqual(read()["state"], "waiting_document")
        b.save(f, dict(run=self.run, state="waiting_document", time=0, pid=self.pid, born=self.born - 5))
        self.assertEqual(read()["last_state"], "waiting_document")
        b.save(f, dict(run=self.run, state="queued", time=time.time()))
        (f.parent / "started").touch()
        with patch.object(tasks, "watch") as dispatch:
            tasks.supervise(self.root, self.run, f.name, __file__, 10)
            dispatch.assert_not_called()
        b.save(f, dict(run="c" * 32, state="exported"))
        self.assertRaises(ValueError, read)

    @unittest.skipUnless(os.name == "nt", "Windows CAD lease")
    def test_mutual_exclusion(self):
        with tasks.cad_lock(self.root):
            with self.assertRaises(tasks.Busy):
                with tasks.cad_lock(self.root):
                    self.fail()
        with tasks.cad_lock(self.root):
            pass

    @unittest.skipUnless(os.name == "nt", "COM retry on Windows")
    def test_blank_open_once_even_if_rot_was_late(self):
        app = SimpleNamespace(Documents=SimpleNamespace(Count=1))
        doc = SimpleNamespace(
            FullName=str(self.path), ReadOnly=False, Application=app, GetVariable=lambda k: "BPV2025"
        )
        app.ActiveDocument = doc
        blank = SimpleNamespace(
            FullName="",
            Name="Drawing1.dwg",
            Application=app,
            GetVariable=lambda k: "BPV2025" if k == "CPROFILE" else 0,
        )
        with (
            patch.object(
                params, "_active_document", side_effect=[ValueError("COM 指向另一模块，不派发"), blank]
            ),
            patch.object(params, "_open_copy") as op,
            patch.object(time, "sleep"),
        ):
            self.assertIs(params.document("BPV", self.path, True), doc)
            op.assert_called_once()
        with (
            patch.object(params, "_active_document", return_value=blank),
            patch.object(params, "_open_copy") as op,
        ):
            op.side_effect = ValueError("已请求打开")
            self.assertRaisesRegex(ValueError, "已请求打开", params.document, "BPV", self.path, True)
            op.assert_called_once()
        with (
            patch.object(params, "_active_document", return_value=blank),
            patch.object(params, "_open_copy") as op,
        ):
            self.assertRaises(ValueError, params.document, "VENT", self.path, True)
            op.assert_not_called()

    def test_changed_active_document(self):
        doc = Mock()
        doc.Application.HWND = 10
        doc.Application.ActiveDocument.FullName = str(self.path)
        doc.GetVariable.return_value = 0
        with patch.object(tasks, "same_host"), patch.object(params, "document", return_value=doc):
            self.assertIs(tasks.idle_document({"hwnd": 10}, "BPV", self.path), doc)
            doc.GetVariable.return_value = 1
            self.assertRaises(ValueError, tasks.idle_document, {"hwnd": 10}, "BPV", self.path)
            doc.GetVariable.return_value = 0
            doc.Application.ActiveDocument.FullName = str(self.path.with_name("else.dwg"))
            self.assertRaises(ValueError, tasks.idle_document, {"hwnd": 10}, "BPV", self.path)
            doc.SendCommand.assert_not_called()

    def test_isolated_worker_only(self):
        file = b.BASE / "native_report.py"
        args = ["python.exe", "-X", "utf8", str(file), "dispatch", self.run]
        self.assertTrue(tasks.owned_client(args, self.run, file))
        for replacement, index in (
            ("ZWCAD.exe", 0),
            ("wps.exe", 0),
            ("unknown", -2),
            ("7" * 32, -1),
            (str(b.BASE / "something_else.py"), -3),
        ):
            other = list(args)
            other[index] = replacement
            self.assertFalse(tasks.owned_client(other, self.run, file))

    def test_real_dxf_reader_and_dwg_proof(self):
        import ezdxf

        f = b.BUS / (self.run + ".drawing")
        direct = self.path.with_name(self.path.stem + ".gbs-" + self.run + ".dwg")
        direct.write_bytes(self.path.read_bytes())
        check = lambda code: b.drawing_proof(self.run, code, self.path)
        self.assertRaises(ValueError, check, "GBSDWG")
        for bad in ("0\t0", "1\t-1", "8\t9", "x\tx"):
            f.write_text("GBSDWG\t" + bad + "\t" + digest(direct))
            self.assertRaises(ValueError, check, "GBSDWG")
        f.write_text("GBSDWG\t8\t8\t" + digest(direct))
        self.assertTrue(check("GBSDWG")["cad_reopened"])
        direct.write_bytes(direct.read_bytes() + b"change")
        self.assertRaisesRegex(ValueError, "变化", check, "GBSDWG")
        dxf = direct.with_suffix(".dxf")
        doc = ezdxf.new("R2013")
        doc.modelspace().add_line((0, 0), (2, 1))
        doc.saveas(dxf)
        f.write_text("GBSDXF\t2\t-1\t" + digest(dxf))
        self.assertRaisesRegex(ValueError, "数量", check, "GBSDXF")
        f.write_text("GBSDXF\t1\t-1\t" + digest(dxf))
        state = check("GBSDXF")
        self.assertFalse(state["cad_reopened"])
        self.assertEqual(state["reopened_entities"], 1)
        self.assertEqual(state["reader"], "ezdxf")
        self.assertFalse(state["simulation_verified"])


if __name__ == "__main__":
    unittest.main()
