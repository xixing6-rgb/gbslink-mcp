"""Local VENT fixtures. No CAD command, Windows executable, vendor file or network is needed."""

from __future__ import annotations

import csv
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import test_wind_quality as fixtures

import bridge as b
import delivery_sources as delivery
import handoff as h
import native_history as history
import vent_native as v
import vent_runtime as rt
import wind_audit as audit
import wind_batch as batch
import wind_delivery as wd
import wind_quality as qa


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.enterContext(patch.multiple(b, BASE=self.root, SUITE=self.root / "vendor"))
        self.enterContext(
            patch.dict(os.environ, SYSTEMROOT=str(self.root / "system"), SECRET_SESSION_FIXTURE="hidden")
        )
        _, _, bin_dir, libs = rt.places()
        bin_dir.mkdir(parents=True)
        for n in rt.PROGRAMS:
            (bin_dir / (n + ".exe")).write_text(n)
        for d in libs:
            d.mkdir(parents=True, exist_ok=True)
            (d / "mock.dll").write_text(d.name)
        self.stage = self.root / "temporary"
        self.stage.mkdir()

    def test_copy_verifies_content_and_only_selected_program(self):
        inv = rt.catalog()
        rt.stage(self.stage, ["porousSimpleFoam"], inv)
        self.assertEqual({p.name for p in self.stage.iterdir()}, {"porousSimpleFoam.exe", "mock.dll"})
        self.assertEqual((self.stage / "mock.dll").read_text(), rt.places()[3][0].name)

    def test_reject_unlisted_program_and_changed_dependency(self):
        inv = rt.catalog()
        for programs in ([], ["cmd"], ["cartesianMesh", "other"]):
            with self.assertRaises(ValueError):
                rt.stage(self.stage, programs, inv)
        inv[0]["mock.dll"].write_bytes(b"changed")
        with self.assertRaises(ValueError):
            rt.stage(self.stage, rt.PROGRAMS, inv)

    def test_missing_fixed_program_is_unavailable(self):
        rt.catalog()[0]["cartesianMesh.exe"].unlink()
        with patch("subprocess.run", side_effect=AssertionError):
            self.assertEqual(rt.diagnostic(True)["state"], "unavailable")

    def test_path_is_process_local_and_has_no_user_environment(self):
        before = os.environ["PATH"]
        env = rt.environment(self.stage)
        self.assertEqual(env["PATH"].split(os.pathsep)[0], str(self.stage))
        self.assertNotIn("SECRET_SESSION_FIXTURE", env)
        self.assertEqual(os.environ["PATH"], before)

    def test_help_must_name_the_executable(self):
        self.assertTrue(rt.outcome("cartesianMesh", 0, b"Usage: cartesianMesh [OPTIONS]")["started"])
        self.assertFalse(rt.outcome("cartesianMesh", 0, b"Usage: porousSimpleFoam ")["started"])
        result = rt.outcome("cartesianMesh", -1073741515, b"")
        self.assertFalse(result["started"])
        self.assertEqual(result["exit_code"], "0xC0000135")

    def test_preview_never_executes(self):
        with patch("subprocess.run", side_effect=AssertionError):
            r = rt.diagnostic()
        self.assertEqual((r["state"], r["libraries"]), ("preview", 1))

    def test_staged_probe_timeout_is_not_a_start(self):
        (self.stage / "empty").mkdir()
        with (
            patch.object(subprocess, "CREATE_NO_WINDOW", 0, create=True),
            patch("subprocess.run", side_effect=subprocess.TimeoutExpired("help", 1)) as run,
        ):
            rows = rt.probe_entries(self.stage, rt.catalog(), True)
        self.assertTrue(all(not row["started"] for row in rows))
        self.assertEqual([c.args[0][1:] for c in run.call_args_list], [["-help"]] * 4)

    def test_direct_failure_does_not_imply_an_isolated_failure(self):
        import json

        record = {"runtime_sha256": rt.catalog()[2]}
        for name in ("installed", "isolated"):
            record[name] = [{"program": p, "started": name == "isolated"} for p in rt.PROGRAMS]

        def run():
            return SimpleNamespace(returncode=0, stdout=json.dumps(record).encode())

        with (
            patch.object(subprocess, "CREATE_NO_WINDOW", 0, create=True),
            patch("subprocess.run", side_effect=lambda *a, **k: run()),
        ):
            self.assertEqual(rt.diagnostic(True)["state"], "isolated_only")
            record["isolated"].pop()
            self.assertEqual(rt.diagnostic(True)["state"], "probe_failed")


PRE = b"""--> FOAM Warning : Mesh has 4 unconnected regions
Iteration 1. Number of bad faces is 9
Mesh Information  cells:1  faces:6  points:8
End
--> FOAM Warning :
  From function face
  at line 6
  6 faces with severe warpage detected
Iteration 0. Number of bad faces is 0
Writing mesh
End
"""


class BatchTests(unittest.TestCase):
    def setUp(self):
        fixtures.RecoveryTests.setUp(self)
        self.enterContext(patch.object(b, "BUS", self.root / "exchange"))
        self.enterContext(patch.object(rt, "catalog", return_value=({}, {}, "e" * 64)))
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("no new process")))
        ini = self.src / "paras.fcmn.ini"
        ini.write_bytes(
            ini.read_bytes() + "地面粗糙度=0.28\n[网格划分]\n最小网格尺寸=4\n最大网格尺寸=16\n".encode("gbk")
        )
        meta = b.read(self.record)
        meta.update(
            mode="submit",
            inputs_verified=True,
            dwg_sha256=h.digest(self.dwg),
            cases=[v.check(self.src, meta["values"])],
        )
        b.save(self.record, meta)
        for name in ("faces", "owner", "points", "neighbour"):
            n = 8 if name == "points" else 6
            (self.work / "constant/polyMesh" / name).write_bytes(
                f"FoamFile\n{{object {name}; }}\n// test\n{n}\n(\n".encode()
            )
        self.log.write_bytes(PRE + fixtures.sample())
        self.bind()

    def bind(self):
        file = self.work / "state.json"
        rec = b.read(file)
        rec.update(solver_files=v.evidence_hashes(self.work, rec))
        b.save(file, rec)

    def simulate(self, **kw):
        def run(file, rec, script):
            self.file = file

            def save(**fields):
                rec.update(**fields)
                b.save(file, rec)

            batch.process(rec, save)
            return batch.status(rec["run"])

        args = dict(export_csv=True, export_board=False, **kw)
        with patch.object(batch.tasks, "spawn", side_effect=run) as spawn:
            r = batch.batch(self.run, True, **args)
            self.assertEqual(spawn.call_count, 1)
            self.assertEqual(batch.batch(self.run, True, **args)["run"], r["run"])
            self.assertEqual(spawn.call_count, 1)
        self.assertEqual(r["state"], "exported")
        self.assertTrue(r["sources_current"])
        return r

    def test_duplicate_reuses_checked_fields_and_can_find_receipt(self):
        r = self.simulate()
        self.assertTrue(r["steps"][0]["reused"])
        self.assertFalse(r["simulation_verified"])
        self.assertEqual(r["convergence_declarations"], 0)
        link = history.search(module="VENT", kind="wind_batch", related=self.run)["items"]
        self.assertEqual(link[0]["status_tool"], "native_wind_batch_status")
        self.assertEqual(link[0]["status_args"], {"run": r["run"]})
        self.assertFalse(link[0]["delivery_candidate"])

    def test_mesh_csv_matches_header_and_last_check(self):
        r = self.simulate()
        file = self.root / "exports" / r["export_id"] / "wind_checks.csv"
        with file.open("r", encoding="utf-8-sig") as stream:
            row = next(csv.DictReader(stream))
        self.assertEqual(
            [
                row[k]
                for k in ["queue_cells", "cells", "points", "faces", "foam_warning_count", "last_bad_faces"]
            ],
            ["0", "1", "8", "6", "2", "0"],
        )
        self.assertEqual(row["warning_warpage"], "1")
        self.assertEqual(row["warning_connectivity"], "1")

    def test_delivery_rechecks_mesh_hash(self):
        r = self.simulate()
        c = delivery.Collector()
        c.collect(r["export_id"])
        c.recheck()
        (self.work / "constant/polyMesh/faces").write_text("changed")
        with self.assertRaises(ValueError):
            delivery.Collector().collect(r["export_id"])
        self.assertEqual(batch.status(r["run"])["state"], "evidence_changed")

    def test_inconsistent_csv_stopped_even_if_its_hash_is_updated(self):
        r = self.simulate()
        file = self.root / "exports" / r["export_id"] / "summary.json"
        meta = b.read(file)
        entry = next(x for x in meta["outputs"] if x["file"].endswith("wind_checks.csv"))
        p = Path(entry["file"])
        p.write_bytes(p.read_bytes().replace(b"0.28", b"0.99"))
        entry["sha256"] = h.digest(p)
        b.save(file, meta)
        with self.assertRaises(ValueError):
            delivery.Collector().collect(r["export_id"])

    def test_missing_bad_face_check_is_unknown(self):
        self.log.write_bytes(PRE.replace(b"Iteration 0. Number of bad faces is 0", b"") + fixtures.sample())
        self.bind()
        mesh = qa.diagnose(self.run)["recovery_diagnostics"]["recoveries"][0]["mesh_audit"]
        self.assertIsNone(mesh["last_bad_faces"])

    def test_nonzero_bad_face_count_is_kept(self):
        self.log.write_bytes(PRE.replace(b"is 0", b"is 3") + fixtures.sample())
        self.bind()
        mesh = qa.diagnose(self.run)["recovery_diagnostics"]["recoveries"][0]["mesh_audit"]
        self.assertEqual(mesh["last_bad_faces"], 3)
        self.assertEqual(mesh["bad_face_checks"], 2)

    def test_no_plot_on_inconsistent_mesh_count(self):
        for change in (PRE.replace(b"cells:1", b"cells:2"), PRE.replace(b"points:8", b"points:6"), PRE + PRE):
            self.log.write_bytes(change + fixtures.sample())
            self.bind()
            with self.assertRaisesRegex(ValueError, "网格记录"):
                qa.diagnose(self.run, True, True)
        self.assertFalse((self.root / "exports").exists())

    def test_wrong_mesh_object_rejected(self):
        path = self.work / "constant/polyMesh/points"
        path.write_bytes(path.read_bytes().replace(b"object points", b"object owner"))
        with self.assertRaises(ValueError):
            audit.header_count(self.work, "points")

    def test_bad_queue_and_missing_dwg_do_not_recover(self):
        p = self.src / "log.txt.StaInfo"
        raw = p.read_bytes()
        for value in ("已经结束=0\n网格数=0", "已经结束=1\n网格数=3"):
            p.write_bytes(("[统计信息]\n" + value).encode("gbk"))
            with self.assertRaisesRegex(ValueError, "零网格"):
                batch.batch(self.run)
        p.write_bytes(raw)
        self.dwg.write_bytes(b"new")
        with self.assertRaisesRegex(ValueError, "已改变"):
            batch.batch(self.run)

    def test_formula_changed_between_preview_and_execute(self):
        key = batch.batch(self.run)["plan_sha256"]
        with self.assertRaisesRegex(ValueError, "预览不一致"):
            batch.batch(self.run, True, section_z_m=1.5, expected_plan_sha256=key)

    def test_same_batch_rejects_modified_step_summary(self):
        r = self.simulate()
        for field, value in [
            ("iteration", 77),
            ("cells", 3),
            ("convergence_declared", True),
            ("case", "2612212328A"),
            ("runtime_sha256", "x"),
        ]:
            before = b.read(self.file)
            original = before["steps"][0][field]
            before["steps"][0][field] = value
            b.save(self.file, before)
            self.assertEqual(batch.status(r["run"])["state"], "evidence_changed")
            before["steps"][0][field] = original
            b.save(self.file, before)
        self.assertTrue(batch.status(r["run"])["sources_current"])

    def test_changed_published_output_stops_receipt(self):
        r = self.simulate()
        file = self.root / "exports" / r["export_id"] / "wind_residuals.csv"
        file.write_text("other")
        self.assertFalse(batch.status(r["run"])["sources_current"])

    def test_invalid_options_cannot_start(self):
        for option in (
            {"iteration_cap": True},
            {"iteration_cap": 2001},
            {"section_z_m": float("nan")},
            {"export_csv": 1},
        ):
            with self.assertRaises(ValueError):
                batch.batch(self.run, True, **option)

    def test_partial_diagnosis_only_takes_an_explicit_case(self):
        case2 = self.case[:-1] + "W"
        other = self.src.parent / case2
        shutil.copytree(self.src, other)
        p = other / "paras.fcmn.ini"
        p.write_bytes(p.read_bytes().replace(b"=1\n", b"=0\n"))
        record = b.read(self.record)
        record["cases"].append(v.check(other, record["values"]))
        record["inputs"][case2] = v.manifest(other)
        b.save(self.record, record)
        full = qa.diagnose(self.run, True)["recovery_diagnostics"]
        self.assertIn("export_blocked", full)
        selected = qa.diagnose(self.run, True, selected_case=self.case)["recovery_diagnostics"]
        self.assertEqual((selected["source_cases"], selected["diagnosed"]), (2, 1))
        c = delivery.Collector()
        c.collect(selected["export_id"])
        self.assertIn("仅选", c.entry["detail"])
        with self.assertRaisesRegex(ValueError, "工况编号"):
            qa.diagnose(self.run, True, selected_case="../fake")

    def test_dwg_revision_stops_diagnostic(self):
        self.dwg.write_bytes(b"other project")
        with self.assertRaisesRegex(ValueError, "工作图发生变化"):
            qa.diagnose(self.run, True)

    def test_fresh_worker_blocks_on_unavailable_runtime(self):
        shutil.rmtree(self.work)
        r = batch.batch(self.run)
        self.assertEqual(r["actions"][0]["action"], "solve")
        r.update(run=r["plan_sha256"][:32], steps=[])
        with (
            patch.object(rt, "diagnostic", return_value={"state": "unavailable"}),
            self.assertRaisesRegex(ValueError, "运行库"),
        ):
            batch.process(r, lambda **kw: None)
        self.assertFalse(self.work.exists())

    def test_source_provenance_changed_after_export(self):
        r = self.simulate()
        file = self.src / "0/U"
        file.write_text("changed")
        self.assertEqual(batch.status(r["run"])["state"], "evidence_changed")
        with self.assertRaises(ValueError):
            delivery.Collector().collect(r["export_id"])


class Checks(unittest.TestCase):
    def test_section_csv_uses_area_and_matches_velocity(self):
        item = {
            "section": {
                "z_m": 1.5,
                "section_cells": 1,
                "area_m2": 6,
                "speed_m_s": {"area_mean": 5, "minimum": 5, "maximum": 5},
                "kinematic_pressure_m2_s2": {"area_mean": -2, "minimum": -2, "maximum": -2},
            },
            "cells": 9,
            "case": "x",
            "iteration": 9,
            "solver_reported_convergence": False,
        }
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "one.csv"
            raw = 'case,iteration,cap,solver_reported_convergence,cell_id,z_m,area_m2,Ux_m_s,Uy_m_s,Uz_m_s,speed_m_s,p_m2_s2,polygon_xy_m\nx,9,original,False,2,1.5,6,3,4,0,5,-2,"POLYGON ((0 0, 3 0, 3 2, 0 2, 0 0))"\n'
            path.write_text(raw)
            wd.check_section(path, item, 0)
            for s in (
                raw.replace("3,4,0", "4,4,0"),
                raw.replace("1.5", "2.5"),
                raw.replace("False", "True"),
                raw.replace("6,3", "5,3"),
                raw.replace("3 2", "2 2"),
                raw.replace("0 2, 0 0", "0 2, 0 1"),
                raw.replace("3 0, 3 2", "3 2, 3 0"),
            ):
                path.write_text(s)
                with self.assertRaises(ValueError):
                    wd.check_section(path, item, 0)

    def test_duplicate_cells_cannot_pass_an_area_sum(self):
        a = "POLYGON ((0 0, 1 0, 1 1, 0 1, 0 0))"
        b = "POLYGON ((1 0, 2 0, 2 1, 1 1, 1 0))"
        rec = {"section": {"section_cells": 2}}
        wd.check_shapes([a, b], [1, 1], rec)
        for shapes in ([a, a], [a, b.replace("1 1", "1 2")], [a, "POLYGON ((inf 5))"]):
            with self.assertRaises(ValueError):
                wd.check_shapes(shapes, [1, 1], rec)

    def test_multipart_count_and_extent_are_checked(self):
        a = "MULTIPOLYGON (((0 0,1 0,1 1,0 0)),((2 0,3 0,3 1,2 0)))"
        rec = {"section": {"section_cells": 1, "xy_bounds_m": [0, 0, 3, 1]}}
        with self.assertRaises(ValueError):
            wd.check_shapes([a], [1], rec)
        rec["contour"] = {"multi_part_cells": 1}
        wd.check_shapes([a], [1], rec)
        rec["section"]["xy_bounds_m"] = [0, 0, 4, 1]
        with self.assertRaises(ValueError):
            wd.check_shapes([a], [1], rec)
