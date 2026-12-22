"""Test the metadata-only task index with isolated, synthetic receipts."""

import json
import os
import tempfile
import time
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

import bridge as b
import handoff as h
import native_history as history


class NativeHistory(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = root = Path(folder.name).resolve()
        self.enterContext(patch.multiple(b, BASE=root, CASES=root / "cases", BUS=root / "exchange"))
        self.dwg = b.CASES / "BPV" / "甲 项目" / "现场.dwg"
        self.dwg.parent.mkdir(parents=True)
        self.dwg.write_bytes(b"demo")
        self.query = {"module": "BPV", "drawing": "甲 项目/现场.dwg"}
        self.r = "a" * 32
        self.d = "b" * 32
        self.i = "c" * 32
        self.c = "d" * 32

    def write(self, rid, file, data):
        if file == "cad":
            p = b.BUS / (rid + ".json")
        elif file in ("report", "parameters", "artifacts", "run", "plan"):
            p = b.BASE / "studies" / rid / (file + ".json")
        else:
            p = b.BASE / "exports" / rid / (file + ".json")
        p.parent.mkdir(parents=True, exist_ok=True)
        b.save(p, data)
        return p

    def report(self, rid=None, **add):
        rid = rid or self.r
        rec = {
            "run": rid,
            "module": "BPV",
            "drawing": str(self.dwg),
            "drawing_sha256": h.digest(self.dwg),
            "format": "word",
            "state": "exported",
            "export_verified": True,
            "reason": "不可回显 个人资料",
        }
        rec.update(add)
        return self.write(rid, "report", rec)

    def family(self):
        self.report()
        self.write(
            self.d,
            "pdf",
            {
                "run": self.d,
                "module": "BPV",
                "drawing": str(self.dwg),
                "report_run": self.r,
                "origin": "wps_conversion",
                "state": "exported",
                "export_verified": True,
                "report": {"pages": 2},
            },
        )
        self.write(
            self.i,
            "images",
            {
                "source_run": self.d,
                "module": "BPV",
                "export_id": self.i,
                "state": "exported",
                "images": [{"number": 3}],
            },
        )
        self.write(
            self.c,
            "summary",
            {
                "export_id": self.c,
                "hourly_verified": True,
                "capacity_kwp": 1,
                "summary": str(b.BASE / "exports" / self.c / "summary.json"),
                "report_run": self.r,
                "drawing_sha256": h.digest(self.dwg),
                "outputs": [{}],
            },
        )

    def test_empty_and_invalid_filters(self):
        self.assertEqual(history.search()["total"], 0)
        for args in (
            {"drawing": "现场.dwg"},
            {"limit": 0},
            {"limit": 33},
            {"limit": True},
            {"offset": -1},
            {"kind": "**"},
            {"view": "ready"},
            {"module": "abc"},
            {"related": "../file"},
            {"related": self.r},
            {"drawing": "../DALI/现场.dwg", "module": "BPV"},
        ):
            with self.subTest(args=args), self.assertRaises(ValueError):
                history.search(**args)

    def test_no_replay_or_source_data(self):
        self.family()
        before = {p: p.read_bytes() for p in self.base.rglob("*") if p.is_file()}
        with (
            patch.object(b, "sessions", side_effect=AssertionError),
            patch.object(b, "submit", side_effect=AssertionError),
            patch.object(b, "save", side_effect=AssertionError),
        ):
            x = history.search(**self.query, related=self.i)
        self.assertEqual(x["total"], 4)
        self.assertEqual({q["drawing_evidence"] for q in x["items"]}, {"path_and_hash"})
        self.assertFalse(x["simulation_verified"] or x["dispatched"])
        txt = json.dumps(x, ensure_ascii=False)
        for val in ("现场.dwg", "个人资料", str(self.base.name), "甲 项目", h.digest(self.dwg)):
            self.assertNotIn(val, txt)
        self.assertEqual(before, {p: p.read_bytes() for p in self.base.rglob("*") if p.is_file()})
        self.assertEqual(history.search(related=self.c, kind="images")["items"][0]["id"], self.i)

    def test_pagination_stable_for_equal_dates(self):
        for i in range(35):
            p = self.report(rid=f"{i:032x}")
            os.utime(p, (1000000000, 1000000000))
        one = history.search(limit=32)
        two = history.search(offset=one["next_offset"], limit=32)
        self.assertIsNone(two["next_offset"])
        self.assertEqual(
            [item["id"] for item in one["items"] + two["items"]], [f"{i:032x}" for i in reversed(range(35))]
        )

    def test_current_drawing_excludes_changed_and_equal_copy(self):
        self.family()
        twin = self.dwg.parent.parent / "乙 项目" / self.dwg.name
        twin.parent.mkdir()
        twin.write_bytes(self.dwg.read_bytes())
        self.report("1" * 32, drawing=str(twin))
        self.assertEqual(history.search(**self.query)["total"], 4)
        self.dwg.write_bytes(b"new")
        x = history.search(**self.query)
        self.assertEqual(x["total"], 0)
        self.assertEqual(x["excluded_by_drawing"], {"other_copy": 1, "changed_copy": 4})
        self.assertEqual(history.search(module="BPV")["total"], 5)

    def test_hash_only_is_not_a_path(self):
        self.write(
            self.r,
            "result",
            {
                "state": "group_selected",
                "drawing_sha256": h.digest(self.dwg),
                "total_labels": 1,
                "outputs": [{}],
            },
        )
        q = b.CASES / "SUN" / "a.dwg"
        q.parent.mkdir()
        q.write_bytes(self.dwg.read_bytes())
        self.assertEqual(history.search(module="SUN")["items"][0]["drawing_evidence"], "hash_only")
        self.assertEqual(history.search(module="SUN", drawing="a.dwg")["total"], 0)

    def test_queued_interrupted_and_recycled_workers(self):
        paused = self.report(state="queued", time=time.time() - 120)
        self.report(self.d, state="working", pid=os.getpid(), born=1, time=time.time())
        self.report(self.i, state="starting", time=time.time())
        before = paused.read_bytes()
        rows = history.search(view="attention")["items"]
        self.assertEqual(len(rows), 2)
        self.assertTrue(all(q["state"] == "worker_interrupted" for q in rows))
        self.assertEqual(history.search(view="active")["total"], 1)
        self.assertEqual(history.search(view="candidate")["total"], 0)
        self.assertEqual(paused.read_bytes(), before)
        self.assertEqual(b.read(paused)["state"], "queued")

    def test_mismatch_collision_broken_and_oversize_are_skipped(self):
        self.report()
        self.write(self.r, "summary", {})
        self.report(self.d, run=self.c)
        self.report(self.i).write_bytes(b"{")
        self.report(self.c).write_bytes(b" " * 3100)
        with patch.object(history, "_MAX_FILE", 3000):
            x = history.search()
            self.assertEqual((x["total"], x["skipped"]), (0, 4))
        with patch.object(history, "_MAX_BYTES", 1), self.assertRaises(ValueError):
            history.search()
        with patch.object(history, "_MAX_RECORDS", 2), self.assertRaises(ValueError):
            history.search()

    def test_legacy_receipts_go_to_review(self):
        self.write(
            self.r,
            "summary",
            {"module": "BECH", "hourly_verified": True, "state": "hourly_checked", "exports": [{}]},
        )
        self.write(
            self.d,
            "pdf",
            {
                "module": "BECH",
                "run": self.d,
                "drawing": str(b.CASES / "BECH" / "a.dwg"),
                "report_run": "",
                "origin": "wps_conversion",
                "state": "exported",
                "export_verified": True,
                "report": {},
            },
        )
        self.write(
            self.c,
            "parameters",
            {"module": "VENT", "run": self.c, "mode": "submit", "state": "inputs_verified"},
        )
        self.write(
            self.i,
            "summary",
            {
                "run": self.c,
                "summary": str(b.BASE / "exports" / self.i / "summary.json"),
                "recoveries": [{}],
                "convergence_declarations": 0,
                "complete": True,
                "outputs": [{}],
            },
        )
        x = history.search(view="attention")
        self.assertEqual(
            {q["review"] for q in x["items"]},
            {"chart_path_missing", "pdf_pages_missing", "iteration_cap_missing"},
        )
        self.assertFalse(history.search(view="candidate")["items"])
        self.assertEqual(history.search(kind="parameters")["items"][0]["status_tool"], "native_wind_status")

    def test_foreign_source_invalid_or_missing(self):
        self.family()
        self.write(self.r, "report", {"run": self.r, "module": "BECH", "format": "word", "state": "blocked"})
        self.assertEqual(history.search()["skipped"], 3)
        self.assertEqual(history.search(module="BPV")["total"], 0)
        with self.assertRaises(ValueError):
            history.search(related=self.i)
        (b.BASE / "studies" / self.r / "report.json").unlink()
        self.assertEqual(history.search()["total"], 0)

    def test_source_drawing_must_agree(self):
        self.family()
        p = b.BASE / "exports" / self.d / "pdf.json"
        b.save(p, {**b.read(p), "drawing": str(self.dwg.parent / "other.dwg")})
        self.assertEqual(history.search()["skipped"], 2)
        self.assertEqual(history.search()["total"], 2)
        p = b.BASE / "exports" / self.c / "summary.json"
        b.save(p, {**b.read(p), "drawing_sha256": "0" * 64})
        self.assertEqual(history.search()["total"], 1)

    def test_late_pdf_binds_same_receipt(self):
        self.report()
        rec = {
            "run": self.d,
            "module": "BPV",
            "origin": "wps_conversion",
            "drawing": str(self.dwg),
            "source": "private",
            "source_sha256": "a" * 64,
            "report_run": self.r,
        }
        self.write(self.d, "pdf", {**rec, "state": "blocked"})
        proof = {**rec, "report": {"pages": 12}, "state": "rechecked", "export_verified": True}
        self.write(self.d, "pdf-recheck", proof)
        self.assertEqual(history.search(view="candidate", kind="pdf")["items"][0]["state"], "rechecked")
        self.write(self.d, "pdf-recheck", {**proof, "source_sha256": "b" * 64})
        self.assertEqual(history.search(kind="pdf")["total"], 0)

    def test_cad_completed_not_same_as_deliverable(self):
        now = time.time()
        stamp = datetime.fromtimestamp(now, UTC).isoformat()
        for rid, code, reported in [
            (self.r, "PING", "PING"),
            (self.d, "GBSDWG", "GBSDWG"),
            (self.c, "GBSDWG", "GBSDXF"),
        ]:
            p = self.write(
                rid,
                "cad",
                {"dwg": str(self.dwg), "module": "BPV", "code": code, "submitted": now, "state": "ready"},
            )
            key = "pong" if code == "PING" else "command_ended"
            p.with_suffix(".ack").write_text(f"{key}\t{reported}\t{stamp}", "utf8")
        q = history.search(view="candidate", **self.query)
        self.assertEqual(q["total"], 1)
        row = q["items"][0]
        self.assertEqual(row["status_args"], {"job_id": self.d})
        self.assertEqual(row["drawing_evidence"], "path_only")
        self.assertEqual(history.search(view="attention")["items"][0]["state"], "invalid_receipt")

    def test_independent_solver_excluded_and_abandoned_cad_flagged(self):
        self.write(self.d, "run", {"mode": "offline_solver", "run": self.d, "state": "done"})
        self.write(
            self.r,
            "run",
            {
                "mode": "cad",
                "run": self.r,
                "state": "waiting_command",
                "updated": time.time(),
                "pid": os.getpid(),
                "born": 1,
            },
        )
        self.write(
            self.r,
            "plan",
            {"mode": "cad", "module": "BPV", "drawing": str(self.dwg), "drawing_sha256": h.digest(self.dwg)},
        )
        rows = history.search(**self.query)["items"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["status_tool"], "workflow_status")
        self.assertEqual(rows[0]["state"], "worker_interrupted")

    def test_nested_receipt_outside_root_and_unknown_state(self):
        self.report(drawing=str(b.CASES / "BPV" / ".." / "other.dwg"))
        self.report(self.c, state="account_secret")
        self.write(
            self.d,
            "images",
            {"module": "BPV", "source_run": "abcdef", "state": "exported", "export_id": self.d},
        )
        v = history.search(view="attention")
        self.assertEqual(v["skipped"], 2)
        self.assertEqual(v["items"][0]["state"], "unknown")
        self.assertNotIn("account_secret", json.dumps(v))

    def test_changed_during_index(self):
        self.report()
        with (
            patch.object(history.h, "digest", side_effect=("e" * 64, "f" * 64)),
            self.assertRaises(ValueError),
        ):
            history.search(**self.query)

    def test_multi_module_package_never_becomes_input(self):
        self.write(
            self.d, "delivery", {"run": self.d, "format": "GBSLink.local-delivery/1", "state": "created"}
        )
        self.assertEqual(history.search(kind="delivery")["items"][0]["status_tool"], "native_delivery_check")
        self.assertEqual(history.search(module="BPV")["total"], 0)
        self.assertEqual(history.search(view="candidate")["total"], 0)
