"""Local lifecycle with a numeric fixture engine. No software activation or CAD is needed."""

from __future__ import annotations

import contextlib
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from test_light_model import SKY

import bridge as b
import light_model as m
import light_radiance as r
import light_review as review
import light_study as study
import native_history
from delivery_sources import collect
from examples.daylight_box import create


def runtime(root):
    return {f: "a" * 64 for f in r.FILES}


class Fixture(r.Engine):
    stop = None
    leak = False

    def __init__(self, root, folder, expected):
        self.folder = folder
        self.calls = []
        self.version = self.run("rtrace", ["-version"]).decode("ascii")
        self.sky = r.sky_description(self.run("gensky", r.SKY_ARGS))

    def compile(self, d, i):
        if self.stop == i:
            raise ValueError("fixture stop")
        self.solar = None
        return super().compile(d, i)

    def sunlight(self, pts, count, lat, dec):
        self.solar = dec
        return super().sunlight(pts, count, lat, dec)

    def run(self, name, args, stdin=b""):
        if args == ["-version"]:
            raw = b"fixture"
        elif name == "gensky":
            raw = SKY
        elif name == "oconv":
            raw = b"#?RADIANCE" + b"x" * 64
        elif args == r.SIGHT:
            hit = self.leak if self.solar is None else self.solar > 0
            raw = (b"sky\n" if hit else b"p0\n") * stdin.count(b"\n")
        else:
            raw = b"100 100 100\n" + b"2 2 2\n" * (stdin.count(b"\n") - 2) + b"100 100 100\n"
        self.calls.append(
            {
                "command": [name, *args],
                "input": m.sha(stdin),
                "output": m.sha(raw),
                "stderr": m.sha(b""),
                "exit": 0,
            }
        )
        return raw


class LocalStudy(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        for d in ("models", "jobs", "exports", "studies", "exchange"):
            (self.root / d).mkdir()
        for name, x in (("BASE", self.root), ("JOBS", self.root / "jobs"), ("BUS", self.root / "exchange")):
            self.enterContext(patch.object(b, name, x))
        self.enterContext(patch.object(r, "runtime", side_effect=runtime))
        self.enterContext(patch.object(r, "Engine", Fixture))
        self.enterContext(patch.object(study.subprocess, "Popen", side_effect=self.inprocess))
        self.model = self.root / "models" / "room.json"
        self.model.write_text(json.dumps(create()), encoding="utf8")
        self.job = self.launch()

    def launch(self, **kw):
        state = study.submit("room.json", execute=True, **kw)
        return state["job"]

    def folder(self, j=None):
        return self.root / "jobs" / (j or self.job)

    def inprocess(self, cmd, **kw):
        with contextlib.chdir(kw["cwd"]), contextlib.suppress(ValueError):
            study.run(cmd[-1])
        return None

    def failed(self):
        with patch.object(Fixture, "stop", 1):
            return self.launch()

    def test_status(self):
        info = study.status(self.job)
        self.assertTrue(info["readback_verified"])
        self.assertEqual(info["state"], "done")
        self.assertFalse(info["native_verified"])
        self.assertFalse(info["simulation_verified"])
        self.assertEqual(info["totals"][0]["zones"][0]["count"], 80)
        self.assertEqual(info["totals"][1]["outdoor"][0]["winter_mean_h"], 0)
        self.assertEqual(info["totals"][1]["outdoor"][0]["summer_mean_h"], 6)
        self.assertEqual(b.status(self.job), info)

    def test_bad_first_hit_stops(self):
        with patch.object(Fixture, "leak", True):
            job = self.launch()
        state = study.status(job)
        self.assertEqual(state["state"], "error")
        self.assertIn("室内测点", state["error"])
        self.assertFalse((self.folder(job) / "result.json").exists())

    def test_no_dependency_on_original(self):
        self.model.unlink()
        self.assertTrue(study.status(self.job)["readback_verified"])

    def test_modified_sensor_invalidates(self):
        p = self.folder() / "v1.rgb"
        p.write_text("100 100 100\n", encoding="utf8")
        state = study.status(self.job)
        self.assertEqual(state["state"], "invalid_results")
        self.assertNotIn("totals", state)
        with self.assertRaises(ValueError):
            review.source(self.job)

    def test_modified_sun_invalidates(self):
        (self.folder() / "v0_winter.bin").write_bytes(b"1" * (60 * 36))
        self.assertFalse(study.status(self.job)["readback_verified"])

    def test_missing_sensor_invalidates(self):
        (self.folder() / "v2.rgb").unlink()
        self.assertEqual(study.status(self.job)["state"], "invalid_results")

    def test_result_swap(self):
        (self.folder() / "result.json").write_text("{}", encoding="utf8")
        self.assertFalse(study.status(self.job)["readback_verified"])

    def test_overwrite_summary(self):
        p = self.folder() / "state.json"
        info = b.read(p)
        info["totals"][1]["zones"][0]["mean"] = 17
        b.save(p, info)
        self.assertFalse(study.status(self.job)["readback_verified"])

    def test_redigested_trace_compared_against_scene_and_args(self):
        path = self.folder() / "result.json"
        initial = path.read_bytes()
        info = b.read(self.folder() / "state.json")
        for index, key, bad in [
            (2, "input", "0" * 64),
            (3, "input", "a" * 64),
            (4, "exit", 1),
            (5, "command", ["rtrace", "-version"]),
            (6, "input", "c" * 64),
        ]:
            result = m.decode(initial)
            result["calls"][index][key] = bad
            result["cases"][0]["calls"] = result["calls"][2:7]
            b.save(self.folder() / "v0.json", result["cases"][0])
            info["checkpoints"][0] = m.digest(self.folder() / "v0.json")
            b.save(path, result)
            info["result_sha256"] = m.digest(path)
            b.save(self.folder() / "state.json", info)
            with self.subTest(index=index):
                self.assertEqual(study.status(self.job)["state"], "invalid_results")

    def test_input_snapshot(self):
        (self.folder() / "scene.json").write_text("{}", encoding="utf8")
        self.assertEqual(study.status(self.job)["state"], "invalid_results")

    def test_diff_sky_reject(self):
        alt = self.launch(latitude=42)
        with self.assertRaises(ValueError):
            review.ready(self.job, alt)

    def test_diff_model_reject(self):
        d = create()
        d["materials"][2][1] = 0.66
        self.model.write_text(json.dumps(d), encoding="utf8")
        with self.assertRaises(ValueError):
            review.ready(self.job, self.launch())

    def test_repeat_comparison(self):
        main, other = review.ready(self.job, self.launch(preset="fine"))
        tables, checks = review.tables(main, other)
        self.assertEqual(len(checks), 3)
        self.assertTrue(all(k["max_abs"] == 0 for k in checks))
        self.assertEqual(len(tables["light_sensors.csv"].splitlines()), 3 * 80 + 1)
        self.assertEqual(len(tables["sun_visibility.csv"].splitlines()), 2 * 3 * 60 + 1)
        self.assertNotIn(str(self.root).encode("utf8"), tables["light_method.csv"])

    def test_cannot_compare_self(self):
        with self.assertRaises(ValueError):
            review.ready(self.job, self.job)

    def test_completed_no_replay(self):
        with self.assertRaises(ValueError):
            study.resume(self.job, True)

    def test_continue(self):
        j = self.failed()
        self.assertEqual(study.status(j)["state"], "error")
        prev = self.folder(j)
        plan = study.resume(j)
        self.assertEqual((plan["reused"], plan["remaining"]), (1, 2))
        self.assertEqual(len(list(b.JOBS.iterdir())), 2)
        restored = study.resume(j, True)
        self.assertEqual(restored["state"], "done")
        self.assertNotEqual(restored["job"], j)
        self.assertEqual(restored["parent_job"], j)
        self.assertFalse((prev / "v2.rgb").exists())
        self.assertEqual(study.status(restored["job"])["totals"], study.status(self.job)["totals"])

    def test_invalid_resume_progress(self):
        j = self.failed()
        (self.folder(j) / "v0.json").write_text("{}", encoding="utf8")
        with self.assertRaises(ValueError):
            study.resume(j)

    def test_invalid_resume_files(self):
        j = self.failed()
        (self.folder(j) / "v0.rgb").write_bytes(b"0 0 0\n")
        with self.assertRaises(ValueError):
            study.resume(j, True)

    def test_invalid_resume_engine(self):
        j = self.failed()
        with patch.object(r, "runtime", return_value={}), self.assertRaises(ValueError):
            study.resume(j)

    def test_worker_interruption(self):
        p = self.folder() / "state.json"
        info = b.read(p)
        info.update(pid=os.getpid(), born=time.time() + 70, state="running")
        b.save(p, info)
        self.assertEqual(study.status(self.job)["state"], "worker_interrupted")

    def test_no_replay_active(self):
        p = self.folder() / "state.json"
        info = b.read(p)
        info.update(pid=os.getpid(), born=study.psutil.Process().create_time(), state="running")
        b.save(p, info)
        with self.assertRaises(ValueError):
            study.resume(self.job)

    def test_inspect_history_and_delivery(self):
        alt = self.launch(preset="fine")
        rec = review.board(self.job, alt)
        rid = rec["export_id"]
        for source in (self.job, alt):
            rows = native_history.search("DALI", related=source)["items"]
            row = next(q for q in rows if q["id"] == rid)
            self.assertTrue(row["delivery_candidate"])
            self.assertFalse(row["native_verified"])
            self.assertEqual(row["comparison_id"], alt)
        candidate = collect([rid])
        self.assertIn(len(candidate.items), (11, 17))
        candidate.recheck()
        csv = Path(rec["folder"]) / "light_summary.csv"
        csv.write_text("zone,wrong\n", encoding="utf8")
        with self.assertRaises(ValueError):
            candidate.recheck()
        with self.assertRaises(ValueError):
            collect([rid])

    def test_failure_does_not_issue_receipt(self):
        with self.assertRaises(ValueError):
            review.board(self.failed())
        self.assertFalse(list((self.root / "exports").iterdir()))

    def test_chart_redigest_cannot_hide_an_edit(self):
        result = review.board(self.job)
        root = Path(result["folder"])
        svg = root / "light_overview.svg"
        svg.write_bytes(svg.read_bytes() + b"<!-- edited -->")
        meta = b.read(root / "daylight.json")
        meta["files"][svg.name] = m.digest(svg)
        b.save(root / "daylight.json", meta)
        with self.assertRaisesRegex(ValueError, "重新制图"):
            collect([result["export_id"]])

    def test_csv_formula_prefix_and_signed_latitude(self):
        self.assertEqual(review.to_csv([["  =test", -35.5]]).decode("utf-8-sig"), "'  =test,-35.5\r\n")
