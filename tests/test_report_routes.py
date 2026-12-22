"""Regress the CAD template/Word mix-up without invoking a desktop program."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import bridge as b
import native_params
import native_report as reports
from catalog import SPEC, menu_actions
from report_progress import describe
from suite_profiles import CALCULATION_ROUTES, REPORT_LABELS, REPORTS, report_route
from tool_validation import public_message

# Independent fixtures from the Chinese menus. No vendor templates are needed.
MENUS = {
    "SUN": {"LJ_RZ_RZBG": "日照报告"},
    "DALI": {"LJ_CG_CGBG": "采光报告"},
    "VENT": {"LJ_V_SWBG": "室外报告", "LJ_V_QLZZBG": "室内报告"},
    "BECS": {"LJ_JNBG": "节能报告"},
    "BESI": {"LJ_BSBG": "能耗报告", "LJ_BSBB": "报表输出"},
    "BECH": {"LJ_FHLL": "负荷浏览", "LJ_QNFH": "全年负荷"},
    "CEEB": {"LJ_TPBG": "报 告 书", "LJ_BSBB": "碳排专篇", "LJ_TPJS": "碳排计算"},
    "PHES": {"LJ_P_NHFX": "能耗计算", "LJ_BSBB": "报表输出"},
    "ITES": {"LJ_V_DBBG": "室温报告", "LJ_V_ZRSW": "自然室温"},
    "TERA": {"LJ_RD_RDBG": "热环报告"},
    "SEDU": {"LJ_ZS_ZSBG": "噪声报告", "LJ_GS_GSBG": "隔声报告", "LJ_ZS_ZSJS": "噪声计算"},
    "SPON": {"LJ_SC_HMZP": "海绵专篇"},
    "BPV": {
        "LJ_RZ_GFFD": "光伏发电",
        "LJ_RZ_JJXY": "经济效益",
        "LJ_RZ_GFBG": "光伏报告",
    },
}


class ReportRoutes(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        base = Path(directory).resolve()
        self.enterContext(patch.multiple(b, BASE=base, CASES=base / "cases"))
        self.enterContext(
            patch.dict(
                b.CAT,
                {k: {"actions": v.copy(), "installed": True} for k, v in MENUS.items()},
            )
        )
        self.dwg = b.CASES / "CEEB" / "fresh" / "A.dwg"
        self.dwg.parent.mkdir(parents=True)
        self.dwg.write_bytes(b"demo")

    def test_every_route_is_exposed_by_the_same_module(self):
        self.assertEqual(set(MENUS), set(SPEC))
        self.assertEqual(set(MENUS), set(REPORT_LABELS))
        self.assertEqual(set(MENUS), set(REPORTS))
        for m, menu in MENUS.items():
            with self.subTest(m=m):
                info = native_params.capabilities(m)["report"]
                self.assertTrue(info["menu_detected"])
                self.assertEqual(info["command"], reports.config(m, m == "PHES"))
                self.assertEqual(
                    info["calculate_menu_detected"], m in CALCULATION_ROUTES
                )
                for item in [info["menu"], *info["calculation_route"]]:
                    self.assertIn(item["command"][3:], SPEC[m][1].split())
                    self.assertTrue(item["present"] and item["matched"])
                    self.assertEqual(
                        "".join(menu[item["command"]].split()), item["label"]
                    )

    def test_command_compared_to_label_before_dispatch(self):
        for m, actions in MENUS.items():
            for combined in (False, True):
                if m == "PHES" and not combined:
                    continue
                for step in report_route(m, actions, combined):
                    code = step["command"]
                    with (
                        self.subTest(module=m, code=code),
                        patch.dict(b.CAT[m]["actions"], {code: "其他菜单"}),
                        self.assertRaisesRegex(ValueError, code) as caught,
                    ):
                        reports.config(m, combined)
                    msg = public_message(caught.exception)
                    self.assertIn(code, msg)
                    self.assertNotIn("其他菜单", msg)
                    self.assertEqual(public_message(ValueError(msg + "额外内容")), "")

    def test_ceeb_word_always_uses_tpbg(self):
        for fmt in ("auto", "word"):
            with patch.object(reports.tasks, "pin") as pin:
                rec = reports.start("ceeb", str(self.dwg), report_format=fmt)
                pin.assert_not_called()
            self.assertEqual((rec["format"], rec["command"]), ("word", "LJ_TPBG"))
            self.assertEqual(
                rec["route"],
                [
                    {
                        "command": "LJ_TPBG",
                        "label": "报告书",
                        "matched": True,
                        "present": True,
                    }
                ],
            )
            self.assertFalse(rec["export_verified"] or rec["simulation_verified"])

    def test_missing_tpbg_does_not_fall_back_to_bsbb(self):
        b.CAT["CEEB"]["actions"].pop("LJ_TPBG")
        with patch.object(reports.tasks, "pin") as pin:
            with self.assertRaisesRegex(ValueError, "LJ_TPBG"):
                reports.start("CEEB", str(self.dwg), execute=True)
            pin.assert_not_called()
        self.assertFalse(native_params.capabilities("CEEB")["report"]["menu_detected"])

    def test_real_legacy_task_hint_is_not_applied_to_new_word_route(self):
        rec = {
            "module": "CEEB",
            "state": "blocked",
            "command": "LJ_BSBB",
            "steps": ["选择模版 / 确定"],
        }
        self.assertIn("插入点", describe(rec)["next_step"])
        self.assertNotIn("插入点", describe(dict(rec, command="LJ_TPBG"))["next_step"])

    def test_do_not_confirm_a_dwg_template_for_a_word_request(self):
        with (
            patch.object(reports, "form", return_value=(123, "选择模版")),
            patch("win32gui.PostMessage") as post,
        ):
            with self.assertRaisesRegex(ValueError, "模版选择"):
                reports.step("CEEB", self.dwg, set(), {"command": "LJ_TPBG"})
            post.assert_not_called()

    def test_menu_parsing_ignores_commands_in_comments_captions_and_prefixes(self):
        text = '//ID_TPBG [报告书]LJ_TPBG\nID_TPBG = "JNBG", "报告书"\nID_WRONG [报告书]LJ_TPBG$foo'
        self.assertNotIn("LJ_TPBG", menu_actions("CEEB", text))
        ok = "\r\nID_TPBG\t[报 告 书]LJ_TPBG  \r\nID_TPBG [报告书]LJ_TPBG"
        self.assertIn("LJ_TPBG", menu_actions("CEEB", text + ok))
        self.assertNotIn(
            "LJ_TPBG", menu_actions("CEEB", ok + "\nID_OTHER [碳排专篇]LJ_TPBG")
        )

    def test_phes_never_promises_export_without_calculation(self):
        with self.assertRaisesRegex(ValueError, "PHES"):
            reports.config("PHES", False)
        self.assertEqual(reports.config("PHES", True), "LJ_P_NHFX")
