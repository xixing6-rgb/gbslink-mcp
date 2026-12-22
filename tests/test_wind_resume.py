"""Interruption and record contention regression checks. All files and processes are fixtures."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import test_wind_batch as cases

import bridge as b
import handoff as h
import vent_native as vent
import wind_batch as batch
import wind_resume as resume


class AtomicReceipts(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "test.json"
        b.save(self.path, {"generation": 1})

    def test_retry_keeps_last_complete_state_visible(self):
        replaced = []
        original = Path.replace

        def busy(src, dst):
            replaced.append(src)
            self.assertEqual(b.read(dst), {"generation": 1})
            self.assertEqual(b.read(src), {"generation": 2})
            if len(replaced) < 4:
                raise PermissionError
            return original(src, dst)

        with patch.object(Path, "replace", busy), patch("time.sleep") as pause:
            b.save(self.path, {"generation": 2})
        self.assertEqual(len(set(replaced)), 1)
        self.assertEqual(pause.call_count, 3)
        self.assertEqual(b.read(self.path), {"generation": 2})
        self.assertEqual(list(self.path.parent.glob("*.tmp")), [])

    def test_persistent_error_keeps_existing_and_staged_receipt(self):
        with patch.object(Path, "replace", side_effect=PermissionError), patch("time.sleep") as pause:
            with self.assertRaises(PermissionError):
                b.save(self.path, {"generation": 2})
        self.assertEqual(pause.call_count, 7)
        self.assertEqual(b.read(self.path), {"generation": 1})
        backups = list(self.path.parent.glob("*.tmp"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(b.read(backups[0]), {"generation": 2})

    def test_nonsharing_error_is_not_retried(self):
        with patch.object(Path, "replace", side_effect=FileNotFoundError), patch("time.sleep") as pause:
            with self.assertRaises(FileNotFoundError):
                b.save(self.path, {"generation": 3})
        pause.assert_not_called()


class ResumeTests(unittest.TestCase):
    bind = cases.BatchTests.bind

    def setUp(self):
        cases.BatchTests.setUp(self)
        self.enterContext(patch.object(resume.psutil, "pid_exists", return_value=False))
        self.enterContext(patch.object(resume.psutil, "process_iter", return_value=[]))
        self.enterContext(patch.object(resume.psutil, "Process", side_effect=resume.psutil.NoSuchProcess(71)))
        self.orig = batch.batch(self.run)
        self.bid = self.orig["plan_sha256"][:32]
        self.file = self.root / "studies" / self.bid / batch.RECORD
        self.file.parent.mkdir()
        self.orig.update(run=self.bid, state="working", pid=71, born=1, time=1, steps=[])
        b.save(self.file, self.orig)
        self.state = self.work / "state.json"
        shutil.rmtree(self.work / "2")
        old = b.read(self.state)
        old.update(state="running", pid=72, started=1, process_time=1, step="porousSimpleFoam")
        b.save(self.state, old)
        self.freeze()

    def freeze(self):
        t = time.time() - 110
        for p in self.log, self.state:
            os.utime(p, (t, t))

    def test_resume_preserves_previous_logs_and_uses_new_directory(self):
        raw = self.log.read_bytes()
        prev = h.digest(self.state)
        p = resume.resume(self.bid)
        self.assertEqual(p["actions"][0]["action"], "restart_in_new_folder")
        restart = p["options"]["resume"]["restart"][self.case]
        self.assertEqual(restart["last_observed_iteration"], 2)
        self.assertEqual(restart["receipt_sha256"], prev)
        with patch.object(subprocess, "CREATE_NO_WINDOW", 0, create=True), patch("subprocess.Popen") as start:
            result = vent.recover(self.run, self.case, True, restart=restart)
            start.assert_called_once()
        self.assertTrue(result["folder"].endswith("-resume-1"))
        self.assertEqual(vent.recover(self.run, self.case)["state"], "queued")
        self.assertEqual(h.digest(self.state), prev)
        self.assertEqual(self.log.read_bytes(), raw)
        self.assertEqual(b.read(self.file), self.orig)

        restored = {"options": p["options"], "parameter_run": self.run}
        batch.verify_interruption(restored)
        self.log.write_bytes(b"different log")
        with self.assertRaisesRegex(ValueError, "已改变"):
            batch.verify_interruption(restored)

    def test_changed_log_invalidates_preview(self):
        p = resume.resume(self.bid)
        self.log.write_bytes(self.log.read_bytes() + b"\n")
        self.freeze()
        with self.assertRaisesRegex(ValueError, "现场已发生变化"):
            resume.resume(self.bid, True, p["plan_sha256"])

    def test_execute_requires_explicit_preview_hash(self):
        with self.assertRaisesRegex(ValueError, "先预览"):
            resume.resume(self.bid, True)

    def test_duplicate_resume_keeps_one_receipt(self):
        p = resume.resume(self.bid)

        def fake(file, rec, program):
            b.save(file, rec)
            return rec

        with patch.object(batch.tasks, "spawn", side_effect=fake) as start:
            first = resume.resume(self.bid, True, p["plan_sha256"])
            second = resume.resume(self.bid, True, p["plan_sha256"])
            start.assert_called_once()
            self.assertEqual(first["run"], second["run"])
            self.assertNotEqual(first["run"], self.bid)

    def test_writing_a_field_requires_inspection(self):
        (self.work / "50").mkdir()
        with self.assertRaisesRegex(ValueError, "正迭代步"):
            resume.resume(self.bid)

    def test_active_process_is_not_restarted(self):
        with (
            patch.object(resume.psutil, "pid_exists", return_value=True),
            self.assertRaisesRegex(ValueError, "进程已退出"),
        ):
            resume.resume(self.bid)

    def test_active_orphan_solver_is_not_restarted(self):
        from types import SimpleNamespace

        solver = SimpleNamespace(info={"name": "porousSimpleFoam.exe"}, cwd=lambda: str(self.work))
        with (
            patch.object(resume.psutil, "process_iter", return_value=[solver]),
            self.assertRaisesRegex(ValueError, "仍在运行"),
        ):
            resume.resume(self.bid)

    def test_recent_progress_is_not_restarted(self):
        self.log.touch()
        with self.assertRaisesRegex(ValueError, "尚未稳定"):
            resume.resume(self.bid)

    def test_changed_source_invalidates_resumption(self):
        self.dwg.write_bytes(b"other")
        with self.assertRaisesRegex(ValueError, "已改变"):
            resume.resume(self.bid)


class ExportRecoveryTests(unittest.TestCase):
    bind = cases.BatchTests.bind

    def setUp(self):
        cases.BatchTests.setUp(self)
        self.enterContext(patch.object(resume.psutil, "pid_exists", return_value=False))
        self.orig = batch.batch(self.run, export_csv=True, export_board=False)
        self.bid = self.orig["plan_sha256"][:32]
        self.orig.update(run=self.bid, steps=[], pid=85, born=1, time=1)
        self.file = self.root / "studies" / self.bid / batch.RECORD
        self.file.parent.mkdir()
        with (
            patch.object(batch.qa, "diagnose", side_effect=ValueError("cut")),
            self.assertRaisesRegex(ValueError, "cut"),
        ):
            batch.process(self.orig, lambda **kw: self.orig.update(**kw))
        self.assertEqual(self.orig["phase"], "export")
        self.orig.update(state="blocked")
        b.save(self.file, self.orig)

    def test_export_retries_only_with_evidence_and_without_solving(self):
        p = resume.resume(self.bid)
        self.assertEqual([a["action"] for a in p["actions"]], ["check_existing"])
        self.assertEqual(p["options"]["resume"]["reuse"], {self.case: self.orig["steps"][0]["evidence"]})

        def fake(file, rec, script):
            def save(**kw):
                rec.update(**kw)
                b.save(file, rec)

            batch.process(rec, save)
            return batch.status(rec["run"])

        with (
            patch.object(batch.tasks, "spawn", side_effect=fake),
            patch.object(batch.vent_runtime, "diagnostic", side_effect=AssertionError),
        ):
            r = resume.resume(self.bid, True, p["plan_sha256"])
        self.assertEqual(r["state"], "exported")
        self.assertTrue(r["steps"][0]["reused"])
        self.assertEqual(b.read(self.file), self.orig)
        self.orig["time"] += 1
        b.save(self.file, self.orig)
        self.assertEqual(batch.status(r["run"])["state"], "evidence_changed")

    def test_partial_or_unrelated_failure_is_not_an_export_retry(self):
        for kw in (
            {"steps": []},
            {"phase": "checking"},
            {"current_case": self.case},
            {"export_id": "x" * 32},
            {"state": "exported"},
        ):
            b.save(self.file, dict(self.orig, **kw))
            with self.assertRaises(ValueError):
                resume.resume(self.bid)

    def test_verified_field_cannot_turn_into_a_new_solve(self):
        p = resume.resume(self.bid)
        rec = dict(p, run=p["plan_sha256"][:32], steps=[])
        with (
            patch.object(resume, "preview", return_value=p),
            patch.object(vent, "recover", return_value={"state": "preview"}) as read,
        ):
            with self.assertRaisesRegex(ValueError, "已改变"):
                batch.process(rec, lambda **kw: rec.update(**kw))
        read.assert_called_once()
        self.assertNotIn("execute", read.call_args.kwargs)

    def test_cyclic_resume_reference_is_rejected(self):
        p = resume.resume(self.bid)
        with self.assertRaisesRegex(ValueError, "已改变"):
            batch.verify_interruption(p, frozenset([self.bid]))

    def test_modified_step_does_not_fall_back_to_first_run(self):
        self.orig["steps"][0]["cells"] += 1
        b.save(self.file, self.orig)
        with self.assertRaises(ValueError):
            resume.resume(self.bid)
