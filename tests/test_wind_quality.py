"""Synthetic local VENT logs only. No CAD sessions, executable launches or external data."""

import csv
import shutil
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bridge as b
import handoff as h
import vent_native as v
import wind_quality as q

CONTROL = (
    b"application simpleFoam;\r\r\nstartFrom latestTime;\nstartTime 0;\n"
    b"stopAt endTime;\ndeltaT 1;\r\nendTime   2;\r\r\n"
    b"writeInterval 2;\nwriteControl timeStep;\nwriteFormat ascii;\n"
)


def sample(converged=False):
    items = ["End", "Starting time loop"]
    for step in range(1, 3):
        items.append(f"Time = {step}")
        for var in ("Ux", "Uy", "Uz", "p", "p", "k", "omega"):
            value = "0" if var == "Ux" and step == 2 else "0.02"
            items.append(
                f"GAMG:  Solving for {var}, Initial residual = {value}, Final residual = 1.1e-005, No Iterations 5"
            )
    if converged:
        items.append("SIMPLE solution converged in 2 iterations")
    items.append("End")
    return "\r\r\n".join(items).encode("ascii")


class LogTests(unittest.TestCase):
    def test_comparison_changes_one_token_preserving_line_endings(self):
        self.assertEqual(v.change_cap(CONTROL, 2, 400), CONTROL.replace(b"endTime   2;", b"endTime   400;"))
        for bound in (0, 1, 2, 3, True, 2.5, 2002):
            with self.subTest(cap=bound), self.assertRaises(ValueError):
                v.change_cap(CONTROL, 2, bound)
        for altered in (
            CONTROL + b"endTime 2;\n",
            CONTROL.replace(b"deltaT 1", b"deltaT 2"),
            CONTROL.replace(b"ascii", b"binary"),
            CONTROL.replace(b"endTime   2", b"endTime   4"),
            CONTROL.replace(b"startTime 0;", b"startTime 1;"),
        ):
            with self.subTest(control=altered), self.assertRaises(ValueError):
                v.change_cap(altered, 2, 4)

    def test_initial_final_and_multiple_pressure_correctors(self):
        info, rows, data = q.history(sample(), 2)
        self.assertFalse(info["solver_reported_convergence"])
        self.assertEqual(info["linear_solves"], 14)
        self.assertEqual(data["Ux"], [0.02, 0])
        self.assertEqual(rows[4]["solve"], 2)
        self.assertEqual(rows[4]["final"], 1.1e-5)
        self.assertEqual(data["p"], [0.02, 0.02])
        self.assertTrue(q.history(sample(True), 2)[0]["solver_reported_convergence"])

    def test_rejects_inconsistent_logs(self):
        text = sample(True)
        for invalid in (
            text[:-3],
            text.replace(b"Time = 2", b"Time = 3"),
            text.replace(b"0.02", b"nan"),
            text.replace(b"0.02", b"-1"),
            text.replace(b"Time = 2", b"Time = 1"),
            text.replace(b"for Uz", b"for Uy"),
            text.replace(b"in 2 iterations", b"in 1 iterations"),
            text + b"\nFOAM FATAL ERROR",
            text.replace(b"residual =", b"residual :"),
        ):
            with self.subTest(bad=invalid[:50]), self.assertRaises(ValueError):
                q.history(invalid, 2)
        with self.assertRaises(ValueError):
            q.history(text, 3)


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        swap = patch.multiple(b, BASE=self.root, CASES=self.root / "cases")
        swap.start()
        self.addCleanup(swap.stop)
        self.run = "1" * 32
        self.case = "2612212328S"
        self.dwg = b.CASES / "VENT" / "样例" / "Plot.dwg"
        self.dwg.parent.mkdir(parents=True)
        self.dwg.write_bytes(b"test")
        src = self.dwg.parent / "ov_cases" / "Plot" / self.case
        src.mkdir(parents=True)
        self.src = src
        self.work = self.root / "studies" / self.run / ("retry-" + self.case)
        for folder in (src, self.work):
            for key in ("system", "0", "constant/polyMesh"):
                (folder / key).mkdir(parents=True)
            (folder / "system/fvSolution").write_text("controls")
            (folder / "system/controlDict").write_bytes(CONTROL)
            (folder / "constant/polyMesh/boundary").write_text("patches")
        (src / "paras.fcmn.ini").write_bytes(
            "[求解]\n迭代次数=2\n[风]\n季节=1\n风速=4\n风向=270\n".encode("gbk")
        )
        (src / "log.txt.StaInfo").write_bytes("[统计信息]\n已经结束=1\n网格数=0\n已经收敛=0\n".encode("gbk"))
        for key in ("points", "faces", "owner", "neighbour"):
            (self.work / "constant/polyMesh" / key).write_bytes(b"example")
        step = self.work / "2"
        step.mkdir()
        for name, value in (("U", "(1 0 0)"), ("p", "1")):
            (step / name).write_text(f"internalField nonuniform List<scalar>\n1\n(\n{value}\n)\n")
        self.log = self.work / "solver.log"
        self.log.write_bytes(sample())
        self.record = self.work.parent / "parameters.json"
        controls = dict(iterations="2")
        b.save(
            self.record,
            dict(
                state="inputs_verified",
                run=self.run,
                module="VENT",
                command="LJ_V_SWFC",
                drawing=str(self.dwg),
                values=controls,
                cases=[v.check(src, controls)],
                inputs={self.case: v.manifest(src)},
            ),
        )
        status = v.inspect(self.work)
        status.update(folder=str(self.work), case=self.case, run=self.run, solver_reported_convergence=False)
        status.update(solver_files=v.evidence_hashes(self.work, status))
        b.save(self.work / "state.json", status)

    def test_queue_unchanged_and_chart_uses_only_verified_recovery(self):
        result = q.diagnose(self.run, export_csv=True, export_board=True)
        self.assertEqual(result["cases"][0]["state"], "no_mesh")
        info = result["recovery_diagnostics"]
        self.assertFalse(info["simulation_verified"])
        self.assertEqual(info["convergence_declarations"], 0)
        self.assertTrue(info["recoveries"][0]["solver_files_bound_at_run"])
        folder = Path(info["summary"]).parent
        with (folder / "wind_residuals.csv").open(encoding="utf-8-sig") as fp:
            self.assertEqual(len(list(csv.DictReader(fp))), 14)
        data = ET.parse(folder / "wind_residuals.svg")
        self.assertIn("日志未声明收敛", "".join(data.getroot().itertext()))
        for record in info["outputs"]:
            self.assertEqual(h.digest(Path(record["file"])), record["sha256"])

    def test_tampering_stops_exports_without_recomputation(self):
        for name in ("solver.log", "2/U", "2/p", "constant/polyMesh/points", "system/controlDict"):
            file = self.work / name
            old = file.read_bytes()
            file.write_bytes(old + b"\n")
            with (
                self.subTest(file=name),
                patch("subprocess.Popen", side_effect=AssertionError("must not restart")),
            ):
                self.assertEqual(v.recover(self.run, self.case, execute=True)["state"], "evidence_changed")
                info = q.diagnose(self.run, export_csv=True)["recovery_diagnostics"]
                self.assertFalse(info["complete"])
                self.assertNotIn("outputs", info)
            file.write_bytes(old)
        self.assertFalse((self.root / "exports").exists())

    def test_export_failure_does_not_publish_a_partial_csv(self):
        def broken_render(folder, charts):
            self.assertTrue((folder / "wind_residuals.csv").is_file())
            raise OSError("io failure")

        with patch("wind_quality_board.render", side_effect=broken_render):
            with self.assertRaisesRegex(OSError, "io failure"):
                q.diagnose(self.run, True, True)
        self.assertEqual(list((self.root / "exports").iterdir()), [])

    def test_change_during_render_stops_publication(self):
        def modified(folder, charts):
            self.log.write_bytes(self.log.read_bytes() + b"\n")
            return []

        with patch("wind_quality_board.render", side_effect=modified):
            with self.assertRaisesRegex(ValueError, "出图期间"):
                q.diagnose(self.run, True, True)
        self.assertEqual(list((self.root / "exports").iterdir()), [])

    def test_prior_case_with_only_result_hashes_is_marked(self):
        p = self.work / "state.json"
        initial = b.read(p)
        initial.pop("solver_files")
        initial.pop("solver_reported_convergence")
        b.save(p, initial)
        self.assertFalse(
            q.diagnose(self.run)["recovery_diagnostics"]["recoveries"][0]["solver_files_bound_at_run"]
        )
        (self.work / "2/p").write_text("changed")
        self.assertEqual(v.recover(self.run, self.case)["state"], "evidence_changed")

    def test_comparison_preview_and_independent_validation(self):
        with patch("subprocess.Popen", side_effect=AssertionError("preview launched a process")):
            preview = v.recover(self.run, self.case, False, 4)
        self.assertEqual(preview["comparison"]["changed_field"], "endTime")
        self.assertEqual(preview["state"], "preview")
        self.assertFalse(Path(preview["folder"]).exists())
        report = q.diagnose(self.run, iteration_cap=4)
        self.assertEqual(report["recovery_diagnostics"]["recoveries"][0]["state"], "not_started")
        stopped = q.diagnose(self.run, iteration_cap=4, export_board=True)
        self.assertIn("export_blocked", stopped["recovery_diagnostics"])
        self.assertFalse((self.root / "exports").exists())
        work = Path(preview["folder"])
        shutil.copytree(self.work, work)
        (work / "system/controlDict").write_bytes(v.change_cap(CONTROL, 2, 4))
        (work / "solver.log").write_bytes(sample(True))
        preview.update(v.inspect(work))
        preview.update(solver_files=v.evidence_hashes(work, preview), solver_reported_convergence=True)
        b.save(work / "state.json", preview)
        result = q.diagnose(self.run, True, True, 4)["recovery_diagnostics"]
        self.assertEqual(result["convergence_declarations"], 1)
        self.assertEqual(result["recoveries"][0]["baseline_iteration"], 2)
        self.assertTrue(result["recoveries"][0]["baseline_residuals_match"])
        self.assertTrue(all("_limit_4." in f["file"] for f in result["outputs"]))
        self.assertEqual((self.work / "system/controlDict").read_bytes(), CONTROL)
        self.assertEqual(self.log.read_bytes(), sample())
        (work / "constant/polyMesh/points").write_text("bad")
        preview.update(solver_files=v.evidence_hashes(work, preview))
        b.save(work / "state.json", preview)
        with self.assertRaisesRegex(ValueError, "对照网格"):
            q.diagnose(self.run, iteration_cap=4)

    def test_no_comparison_of_a_converged_case(self):
        self.log.write_bytes(sample(True))
        item = b.read(self.work / "state.json")
        item.update(solver_files=v.evidence_hashes(self.work, item), solver_reported_convergence=True)
        b.save(self.work / "state.json", item)
        with self.assertRaisesRegex(ValueError, "未声明收敛"):
            v.recover(self.run, self.case, iteration_cap=4)

    def test_original_input_revision_is_not_ignored(self):
        (self.src / "system/fvSolution").write_text("changed")
        with self.assertRaises(ValueError):
            q.diagnose(self.run, export_csv=True)
        self.assertFalse((self.root / "exports").exists())

    def test_no_duplicate_or_mislabeled_season(self):
        src = self.src / "paras.fcmn.ini"
        src.write_bytes(src.read_bytes().replace(b"=1\n", b"=2\n"))
        item = b.read(self.record)
        item["cases"] = [v.check(self.src, item["values"])]
        b.save(self.record, item)
        with self.assertRaises(ValueError):
            q.diagnose(self.run)
        item["cases"] *= 2
        b.save(self.record, item)
        with self.assertRaises(ValueError):
            q.diagnose(self.run)


if __name__ == "__main__":
    unittest.main()
