"""Exercise the polling loop separately from ZWCAD and WPS."""

import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import bridge as b
import handoff as h
import native_report as reports
import report_progress as progress


class ReportStatus(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        self.enterContext(patch.multiple(b, BASE=base, CASES=base / "cases"))
        self.enterContext(patch.object(reports.n, "ROOT", base / "studies"))
        self.dwg = b.CASES / "CEEB" / "项目" / "base.dwg"
        self.dwg.parent.mkdir(parents=True)
        self.dwg.write_bytes(b"immutable")
        self.folder = reports.n.ROOT / ("a" * 32)
        self.folder.mkdir(parents=True)
        self.rec = {
            "module": "CEEB",
            "run": self.folder.name,
            "drawing": str(self.dwg),
            "drawing_sha256": h.digest(self.dwg),
            "command": "LJ_BSBB",
            "time": time.time() - 480,
            "ended": time.time(),
            "state": "blocked",
            "format": "word",
            "calculate": False,
            "timeout_s": 480,
            "steps": ["选择模版 / 确定"],
            "export_verified": False,
            "host": {},
        }
        self.receipt = self.folder / "report.json"
        b.save(self.receipt, self.rec)

    def test_heartbeat_sparsity_and_unexpected_phase(self):
        rec = {}
        save = MagicMock()
        with patch.object(progress.time, "time", side_effect=(1, 2, 16, 17, 18)):
            progress.mark(rec, "command", save)
            progress.mark(rec, "command", save)
            self.assertEqual(save.call_count, 1)
            progress.mark(rec, "command", save)
            self.assertEqual(save.call_count, 2)
            progress.mark(rec, "dialog", save)
            progress.mark(rec, "dialog", save, force=True)
            self.assertEqual(save.call_count, 4)
            self.assertEqual(rec["phase_started"], 17)
        with self.assertRaises(ValueError):
            progress.mark(rec, "arbitrary", save)

    def test_stalled_client_is_not_a_failed_model(self):
        info = progress.describe(
            {**self.rec, "state": "working", "last_poll": time.time() - 61, "report_phase": "command"}
        )
        self.assertTrue(info["poll_delayed"] and info["active"])
        self.assertFalse(info["simulation_verified"])
        self.assertEqual(info["poll_after_s"], 10)

    def test_no_auto_adoption_or_writes_even_after_timeout(self):
        before = self.receipt.read_bytes()
        late = self.dwg.parent / "new.docx"
        late.write_bytes(b"not a document")
        unrelated = self.dwg.parent / "old.docx"
        unrelated.write_bytes(b"old")
        os.utime(unrelated, (1000000000, 1000000000))
        (self.dwg.parent / "~$temporary.docx").touch()
        (self.dwg.parent / "ignore.xlsx").touch()
        (self.folder / "CEEB.docx").write_bytes(b"unconfirmed")
        with (
            patch.object(reports, "office", side_effect=AssertionError),
            patch.object(b, "save", side_effect=AssertionError),
        ):
            res = reports.status(self.folder.name, True)
        self.assertEqual(res["state"], "blocked")
        self.assertIn("已处理碳排放", res["monitor"]["next_step"])
        self.assertEqual(res["file_check"]["case_documents"], 2)
        self.assertEqual(res["file_check"]["modified_since_start"], 1)
        self.assertEqual(res["file_check"]["task_documents"], 1)
        self.assertFalse(res["file_check"]["adopted"] or res["export_verified"])
        self.assertEqual(self.receipt.read_bytes(), before)

    def test_work_copy_change_disables_file_count(self):
        self.dwg.write_bytes(b"different file")
        res = reports.status(self.folder.name, True)
        self.assertEqual(res["file_check"]["state"], "drawing_changed")
        self.assertNotIn("case_documents", res["file_check"])
        self.assertNotIn("file_check", reports.status(self.folder.name))

    def test_old_interrupted_record_never_ages_like_a_running_task(self):
        rec = {**self.rec, "state": "queued", "updated": self.rec["time"] + 19}
        del rec["ended"]
        b.save(self.receipt, rec)
        value = reports.status(self.folder.name)
        self.assertEqual(value["state"], "worker_interrupted")
        self.assertEqual(value["monitor"]["elapsed_s"], 19)
        self.assertNotIn("poll_after_s", value["monitor"])

    def test_running_does_not_scan_documents(self):
        with patch.object(reports, "document_files", side_effect=AssertionError):
            result = progress.inspect_files({**self.rec, "state": "dispatching"}, reports.n.ROOT)
        self.assertEqual(result["state"], "running")

    def test_native_loop_marks_phases_and_dispatches_once(self):
        class Clock:
            elapsed = 0

            def advance(self, seconds):
                self.elapsed += seconds

        clock = Clock()
        proc = MagicMock()
        proc.__enter__.return_value = proc
        proc.poll.side_effect = lambda: None if clock.elapsed < 1 else 0
        stages = []
        save = b.save

        def observe(path, value):
            stages.append(value["report_phase"])
            save(path, value)

        def capture(*args, **kwargs):
            doc = self.folder / "CEEB.docx"
            doc.write_bytes(b"mock")
            return {"path": str(doc), "bytes": 4, "sha256": h.digest(doc)}

        rec = {**self.rec, "state": "starting", "time": time.time()}
        del rec["ended"]
        with (
            patch.object(reports.time, "sleep", clock.advance),
            patch.object(reports.time, "monotonic", side_effect=lambda: clock.elapsed),
            patch.object(reports.tasks, "same_host"),
            patch.object(reports, "config", return_value=rec["command"]),
            patch.object(reports, "office", return_value={}),
            patch.object(reports, "step", return_value="选择模版 / 确定"),
            patch.object(reports, "capture", side_effect=capture),
            patch.object(reports.subprocess, "Popen", return_value=proc) as start,
            patch.object(b, "save", side_effect=observe),
            patch.object(reports.subprocess, "CREATE_NO_WINDOW", 0, create=True),
        ):
            reports._run_bound(self.folder, rec)
        self.assertEqual(
            stages, ["preparing", "command", "dialog", "document", "office", "checking", "exported"]
        )
        start.assert_called_once()
        result = reports.status(self.folder.name)
        self.assertEqual(result["monitor"]["phase"], "exported")
        self.assertFalse(result["monitor"]["simulation_verified"])
        (self.folder / "CEEB.docx").write_bytes(b"changed")
        result = reports.status(self.folder.name)
        self.assertEqual(result["state"], "evidence_changed")
        self.assertFalse(result["export_verified"])
        self.assertNotEqual(result["monitor"]["phase"], "exported")
