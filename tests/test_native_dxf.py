"""Compatible copy checks and narrow, non-destructive existing-tab activation."""

import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from unittest.mock import MagicMock, patch

import ezdxf

import native_dxf as d
import native_history as history
import native_params as n


class Compat(unittest.TestCase):
    def setUp(self):
        f = TemporaryDirectory()
        self.addCleanup(f.cleanup)
        self.root = Path(f.name).resolve()
        self.run = "1" * 32
        self.job = "2" * 32
        self.orig = self.root / "a.dxf"
        self.dest = self.root / "compat.dxf"
        cad = ezdxf.new("R2013")
        cad.layers.new("MODULE_A")
        cad.modelspace().add_line((0, 0), (1, 2), dxfattribs={"layer": "MODULE_A"})
        cad.saveas(self.orig)
        self.dest.write_bytes(self.orig.read_bytes().replace(b"AC1027", b"AC1024"))
        version, sha, data = d.inspect(self.orig)
        self.assertEqual(version, "AC1027")
        self.pre = dict(
            job_id=self.job,
            module="BPV",
            source_sha256=sha,
            drawing_sha256="0" * 64,
            drawing=str(self.root / "case.dwg"),
            signature=data,
            simulation_verified=False,
        )
        self.task = dict(started=4321)
        self.rec = dict(self.pre, kind="dxf_compat", run=self.run, state="dispatching")
        (self.root / "claimed").write_bytes(d.payload(self.pre, self.task, self.run))
        self.row = ["OK", self.job, self.run, sha, "0" * 64, d.lm.digest(self.dest), "1", "1", "AC1024"]
        self.ack()

    def ack(self):
        (self.root / "reopen.txt").write_text("\t".join(self.row) + "\n", "ascii")

    def check(self):
        return d.check(self.root, self.rec, self.pre, self.task)

    def test_compat(self):
        q = self.check()
        self.assertTrue(q["export_verified"])
        self.assertEqual(q["reopened_entities"], 1)
        self.assertEqual(q["state"], "reopened_match")

    def test_no_automatic_repair(self):
        doc = ezdxf.readfile(self.dest)
        doc.modelspace().delete_all_entities()
        doc.save()
        with self.assertRaises(ValueError):
            d.inspect(self.dest)

    def test_section_limits(self):
        valid = self.orig.read_bytes()
        self.dest.write_bytes(valid + valid)
        with self.assertRaises(ValueError):
            d.inspect(self.dest)
        self.dest.write_bytes(valid.replace(b"ENTITIES", b"DROPPED"))
        with self.assertRaises(ValueError):
            d.inspect(self.dest)

    def test_ack_changed(self):
        for i in range(len(self.row)):
            with self.subTest(i=i):
                val = self.row[i]
                self.row[i] = "-"
                self.ack()
                with self.assertRaises(ValueError):
                    self.check()
                self.row[i] = val

    def test_claim_changed(self):
        self.task["started"] += 1
        with self.assertRaises(ValueError):
            self.check()

    def test_compatible_geometry_changed(self):
        doc = ezdxf.readfile(self.dest)
        list(doc.modelspace())[0].dxf.end = (3, 8)
        doc.save()
        self.row[5] = d.lm.digest(self.dest)
        self.ack()
        self.assertEqual(d.inspect(self.dest)[2]["modelspace"], 1)
        with self.assertRaises(ValueError):
            self.check()

    def test_layer_changed(self):
        doc = ezdxf.readfile(self.dest)
        doc.layers.get("MODULE_A").color = 4
        doc.save()
        v, sha, data = d.inspect(self.dest)
        self.assertNotEqual(self.pre["signature"]["layer_sha256"], data["layer_sha256"])
        self.row[5] = sha
        self.ack()
        with self.assertRaises(ValueError):
            self.check()

    def test_no_stale_preview(self):
        with (
            patch.object(d, "source", return_value=(self.pre, self.task, self.orig)),
            patch.object(d, "assert_session") as session,
        ):
            self.assertFalse(d.submit(self.job)["dispatched"])
            for execute, sha in [(True, "0" * 64), (True, ""), (1, self.pre["source_sha256"])]:
                with self.assertRaises(ValueError):
                    d.submit(self.job, execute, sha)
            session.assert_not_called()

    def test_status_waiting_has_no_effect(self):
        (self.root / "reopen.txt").unlink()
        with (
            patch.object(d, "read", return_value=(self.root, self.rec)),
            patch.object(d, "dispatch") as send,
        ):
            self.assertEqual(d.status(self.run)["state"], "unconfirmed")
            send.assert_not_called()

    def test_proof_cannot_survive_edit(self):
        r = {**self.rec, **self.check()}
        self.dest.write_bytes(self.orig.read_bytes())
        with (
            patch.object(d, "read", return_value=(self.root, r)),
            patch.object(d, "source", return_value=(self.pre, self.task, self.orig)),
        ):
            q = d.status(self.run)
            self.assertFalse(q["export_verified"])

    def test_history_timeout_is_read_only(self):
        r = {**self.rec, "to_version": "AC1024", "drawing": "", "epoch": time.time() - 180}
        reader = NS(read=lambda p: r)
        a, *_ = history._load(reader, self.run, "dxf", self.dest)
        self.assertEqual(a["state"], "unconfirmed")
        self.assertFalse(a["delivery_candidate"])
        self.assertEqual(r["state"], "dispatching")


class BlankTab(unittest.TestCase):
    def setUp(self):
        self.path = Path("test.dwg").resolve()
        self.host = dict(pid=24, hwnd=42)
        self.db = dict(DBMOD=0, CMDACTIVE=0, SDI=0, CPROFILE="BPV2025")
        self.app = NS(HWND=42)
        self.blank = NS(
            HWND=3, Name="Drawing1.dwg", FullName="", Application=self.app, GetVariable=self.db.get
        )
        self.target = NS(
            HWND=4,
            FullName=str(self.path),
            Application=self.app,
            ReadOnly=False,
            Activate=MagicMock(),
            GetVariable=lambda name: 1,
        )
        self.app.ActiveDocument = self.blank
        self.app.Documents = NS(Count=2, Item=[self.blank, self.target].__getitem__)
        for key, val in (
            ("native_tasks.pin", self.host),
            ("native_tasks.same_host", None),
            ("native_tasks.idle_document", self.target),
            ("native_params._active_document", self.blank),
            ("cad_binding.blank_matches", True),
            ("handoff.case_path", self.path),
            ("handoff.digest", "c" * 64),
        ):
            q = patch(key, return_value=val)
            q.start()
            self.addCleanup(q.stop)

    def activate(self):
        notices = []
        n.existing_tab("BPV", self.path, "c" * 64, notices)
        return notices

    def test_preview_requires_matching_sha(self):
        self.assertEqual(n.prepare("BPV", "a.dwg", activate_existing=True)["drawing_sha256"], "c" * 64)
        for kw in [
            dict(execute=True),
            dict(after_report="0" * 32),
            dict(expected_sha256="0" * 64),
            dict(ignore_missing_shx=True),
        ]:
            with self.assertRaises(ValueError):
                n.prepare("BPV", "a.dwg", activate_existing=True, **kw)
        self.target.Activate.assert_not_called()

    def test_switched_once_preserves_edits(self):
        self.assertEqual(self.activate(), ["activated", "target_modified"])
        self.target.Activate.assert_called_once_with()

    def test_never_activate_if_user_drawing_or_busy(self):
        for key, x in {"DBMOD": 1, "CMDACTIVE": 7, "SDI": 1, "CPROFILE": "SUN2025"}.items():
            old = self.db[key]
            self.db[key] = x
            with self.assertRaises(ValueError):
                self.activate()
            self.db[key] = old
        self.target.Activate.assert_not_called()

    def test_closed_readonly_or_extra_tabs(self):
        for obj, name, value in [
            (self.blank, "FullName", "user.dwg"),
            (self.target, "ReadOnly", True),
            (self.target, "FullName", "wrong.dwg"),
            (self.app.Documents, "Count", 3),
            (self.target, "HWND", 3),
            (self.app, "HWND", 5),
        ]:
            with patch.object(obj, name, value), self.assertRaises(ValueError):
                self.activate()
        self.target.Activate.assert_not_called()
