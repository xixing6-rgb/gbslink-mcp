"""Focus on asynchronous form visibility and cases where export must not be posted again."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch

import native_pv as pv
import pv_resume as resume


class EconomicForm(unittest.TestCase):
    def setUp(self):
        self.q = dict(city="A")
        self.images = [{"name": name, "sha256": "x"} for name in pv.PICTURES]
        self.settings = {"years": "15"}

    def test_missing_form_is_not_an_exception(self):
        with patch.object(pv, "layout", return_value=None), patch.object(pv, "business_action") as action:
            self.assertFalse(pv.export_ready(self.q, self.settings, self.images, self.images))
            action.assert_not_called()

    def test_wait_for_stable_images(self):
        with patch.object(pv, "layout", return_value=(3, {})) as layout:
            for current, prev in [
                ([], []),
                (self.images, self.images[:-1]),
                (self.images[:-1], self.images[:-1]),
                (self.images, [{}, *self.images[1:]]),
            ]:
                self.assertFalse(pv.export_ready(self.q, self.settings, current, prev))
            layout.assert_not_called()

    def test_parameters_must_not_change(self):
        with (
            patch.object(pv, "layout", return_value=(3, {})),
            patch.object(pv, "economics_settings", return_value=self.settings),
        ):
            self.assertTrue(pv.export_ready(self.q, self.settings, self.images, self.images))
            with self.assertRaises(ValueError):
                pv.export_ready(self.q, {"years": "1"}, self.images, self.images)

    def test_single_message_even_if_post_status_unknown(self):
        with TemporaryDirectory() as td, patch.object(pv, "business_action", side_effect=OSError) as action:
            with self.assertRaises(OSError):
                pv.request_economics(Path(td), self.q, self.settings)
            with self.assertRaises(FileExistsError):
                pv.request_economics(Path(td), self.q, self.settings)
            action.assert_called_once_with(self.q, "excel", expected_settings=self.settings)


class ResumeTest(unittest.TestCase):
    def setUp(self):
        f = TemporaryDirectory()
        self.addCleanup(f.cleanup)
        self.root = Path(f.name).resolve()
        self.rid = "a" * 32
        self.out = self.root / self.rid
        self.out.mkdir()
        self.dw = self.root / "A.dwg"
        self.dw.write_bytes(b"AC1027")
        self.r = dict(
            module="BPV",
            state="blocked",
            pv_phase=pv.ECON,
            run=self.rid,
            command="LJ_RZ_GFBG",
            calculate=True,
            pv_export_guard=True,
            pv_data_checked=True,
            pv_sources=dict(a="a"),
            economic_settings=dict(years="15"),
            host={"pid": 91},
            drawing=str(self.dw),
            drawing_sha256=pv.h.digest(self.dw),
            steps=["计算经济效益"],
            weather_site="A",
            born=1.0,
            updated=2.0,
            ended=3.0,
        )
        for name, val in [("report.json", self.r), ("modules.json", dict(count=1))]:
            (self.out / name).write_text(json.dumps(val), "utf8")
        (self.out / (pv.ECON + "-pv_send.once")).touch()
        self.p = MagicMock()
        self.p.images = [{"name": name, "sha256": "9" * 64} for name in pv.PICTURES]
        self.mock = {}
        for k, v in [
            ("pv_resume.n.ROOT", self.root),
            ("pv_resume.tasks.cad_lock", MagicMock()),
            ("pv_resume.tasks.same_host", None),
            ("pv_resume.time.sleep", None),
            ("native_pv.h.case_path", self.dw),
            (
                "native_pv.read_results",
                ({"modules": 1, "weather_site": "A", "sources": self.r["pv_sources"]}, []),
            ),
            ("native_pv.verify_pictures", self.p.images),
            ("native_pv.export_ready", True),
            ("native_pv.business_action", self.r["economic_settings"]),
        ]:
            p = patch(k, v) if k.endswith(".ROOT") else patch(k, return_value=v)
            self.mock[k] = p.start()
            self.addCleanup(p.stop)
        self.act = self.mock["native_pv.business_action"]
        self.folder = pv.case_files(self.dw)[0].parent / "ReportPics"
        self.folder.mkdir(parents=True)
        for name in pv.PICTURES:
            (self.folder / name).touch()
        self.r["ended"] = max(f.stat().st_mtime for f in self.folder.iterdir())
        self.raw = json.dumps(self.r).encode()
        (self.out / "report.json").write_bytes(self.raw)

    def test_stale_legacy_and_wrong_scope(self):
        for update in [
            dict(pv_phase=pv.PV),
            dict(pv_export_guard=False),
            dict(state="working"),
            dict(module="CEEB"),
            dict(steps=["other"]),
            dict(pv_pictures=[1]),
            dict(calculate=False),
            dict(drawing_sha256="x"),
        ]:
            with self.subTest(update=update), self.assertRaises(ValueError):
                resume.pending(dict(self.r, **update), self.out)
        self.act.assert_not_called()

    def test_legacy_transition_known(self):
        r = dict(self.r, pv_export_guard=False, reason="'NoneType' object is not subscriptable")
        self.assertEqual(resume.pending(r, self.out)[2]["state"], "preview")

    def test_receipt_or_ambiguous_post_blocks(self):
        for name in ("pv_export.once", "pv_resume.json"):
            (self.out / name).touch()
            with self.assertRaises(ValueError):
                resume.pending(self.r, self.out)
            (self.out / name).unlink()
        pv.case_files(self.dw)[2].touch()
        with self.assertRaises(ValueError):
            resume.pending(self.r, self.out)
        self.act.assert_not_called()

    def test_preview_pin_unchanged_report(self):
        a = resume.resume(self.rid)
        self.assertFalse(a["requested"])
        with self.assertRaises(ValueError):
            resume.resume(self.rid, True, "x")
        self.act.assert_not_called()
        self.assertEqual(self.raw, (self.out / "report.json").read_bytes())

    def test_xml_and_hold(self):
        a = resume.resume(self.rid)
        self.act.side_effect = lambda *a, **kw: pv.case_files(self.dw)[2].touch()
        done = resume.resume(self.rid, True, a["plan_sha256"])
        self.assertTrue(done["xml_verified"])
        self.assertEqual(self.raw, (self.out / "report.json").read_bytes())
        with self.assertRaises(ValueError):
            resume.resume(self.rid, True, a["plan_sha256"])
        self.act.assert_called_once()
