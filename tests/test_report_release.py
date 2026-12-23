"""WPS lifecycle guards. These tests use synthetic documents only."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import report_release as rr


class ReportRelease(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(TemporaryDirectory())).resolve()
        f = base / "BPV.docx"
        f.write_bytes(b"example")
        self.path = f
        self.doc = SimpleNamespace(
            FullName=str(f),
            ReadOnly=False,
            SaveFormat=12,
            Saved=True,
            Close=MagicMock(),
            Application=SimpleNamespace(Documents=SimpleNamespace(Count=1)),
            Windows=SimpleNamespace(Count=1),
            ActiveWindow=SimpleNamespace(Hwnd=4),
        )
        self.jobs = ["a" * 32]
        self.row = dict(run=self.jobs[0], module="BPV", sha256=rr.lm.digest(f), start=1, end=5)
        self.docs = {str(f): self.doc}
        self.ident = self.enterContext(patch.object(rr, "process_info", return_value=(10, 3)))
        self.locate = self.enterContext(patch.object(rr, "locate", return_value=self.docs))

    def operate(self, pin=""):
        with patch.object(rr, "candidates", return_value={str(self.path): self.row}):
            return rr.operate(self.jobs, bool(pin), pin)

    def test_preview_is_read_only_and_close_has_no_discard_flag(self):
        result = self.operate()
        self.assertEqual(result["state"], "preview")
        self.doc.Close.assert_not_called()
        self.locate.side_effect = [self.docs, {}]
        result = self.operate(result["plan_sha256"])
        self.assertEqual(result["closed"], self.jobs)
        self.doc.Close.assert_called_once_with()

    def test_foreground_or_gone_is_kept(self):
        self.ident.side_effect = ValueError("foreground")
        self.assertEqual(self.operate()["kept"], self.jobs)
        self.locate.return_value = {}
        self.assertEqual(self.operate()["kept"], self.jobs)
        self.doc.Close.assert_not_called()

    def test_edited_shared_or_readonly_document(self):
        for item, name, changed in [
            (self.doc, "Saved", False),
            (self.doc, "FullName", "other"),
            (self.doc, "ReadOnly", True),
            (self.doc, "SaveFormat", 0),
            (self.doc.Windows, "Count", 2),
            (self.doc.Application.Documents, "Count", 2),
        ]:
            with self.subTest(name=name), patch.object(item, name, changed):
                self.assertEqual(self.operate()["kept"], self.jobs)
        self.doc.Close.assert_not_called()

    def test_changed_since_preview(self):
        key = self.operate()["plan_sha256"]
        self.ident.return_value = (11, 3)
        with self.assertRaises(ValueError):
            self.operate(key)
        self.ident.return_value = (10, 3)
        self.path.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            self.operate(key)
        self.doc.Close.assert_not_called()

    def test_confirmed_twice_before_close(self):
        key = self.operate()["plan_sha256"]
        self.ident.side_effect = [(10, 3), (10, 4)]
        result = self.operate(key)
        self.assertEqual(result["kept"], self.jobs)
        self.assertEqual(result["state"], "partial")
        self.doc.Close.assert_not_called()

    def test_existing_process_or_reopened_doc(self):
        for born in (0, 6):
            self.ident.return_value = (10, born)
            self.assertEqual(self.operate()["kept"], self.jobs)
        self.doc.Close.assert_not_called()

    def test_not_confirmed_never_retries_close(self):
        key = self.operate()["plan_sha256"]
        with patch.object(rr.time, "sleep"):
            self.assertEqual(self.operate(key)["unconfirmed"], self.jobs)
        self.doc.Close.assert_called_once_with()

    def test_reject_bad_selection_before_document_access(self):
        for runs in ([], self.jobs * 2, [None], ["a", "b"] * 5, "a" * 32):
            with self.assertRaises(ValueError):
                rr.candidates(runs)
        self.locate.assert_not_called()
