"""Tiny synthetic SPON reports. No licensed CAD, sample DWG or Office automation."""

from __future__ import annotations

import csv
import io
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch
from xml.sax.saxutils import escape
from zipfile import ZipFile

import bridge as b
import delivery
import handoff as h
import native_params
import native_report
import sponge_data as data
import sponge_review as review

FIELDS = {
    "address": "远山",
    "land_use": "办公",
    "building_use": "联合办公",
    "floor_area_m2": "550",
    "green_percent": "30",
    "standard": "演示目标",
}
P = [
    "海绵城市设计专篇 工程概况 设计依据 年径流总量控制率",
    "本项目位于远山，项目用地性质为办公，建设功能为联合办公，总用地面积为500.00㎡，总建筑面积为550㎡，绿地率为30%。",
    "本项目位于某地，用地性质为办公，根据演示目标，要求的控制目标为年径流总量控制率。",
    "经核算，径流总量控制率实际控制率80.00%，达到设计目标。",
    "经计算，本项目年径流污染削减率达到55.25%。",
]
TABLES = [
    [
        [
            "汇水分区",
            "面积（m2）",
            "综合雨量径流系数（φ）",
            "设计年径流控制率（%）",
            "设计降雨量（mm）",
            "所需调蓄容积（m³）",
        ],
        ["项目整体", "500", "0.50", "75", "20", "5"],
    ],
    [
        [
            "汇水分区",
            "海绵设施类型",
            "设施规模（㎡）",
            "有效调蓄深度/深度（m）",
            "SS去除率（%）",
            "有效系数",
            "调蓄容积(m³)",
        ],
        ["项目整体", "浅池", "60", "0.1", "70", "1", "6"],
        ["", "小计", "6"],
    ],
    [
        [
            "汇水分区",
            "设施类型",
            "调蓄容积（m³）",
            "污染物去除率（%）",
            "总调蓄容积（m³）",
            "年径流总量控制率（%）",
            "年径流污染去除率（%）",
        ],
        ["项目整体", "浅池", "6", "70", "6", "80", "56"],
    ],
    [["汇水分区", "下沉式绿地(㎡)", "绿地面积（㎡）", "下沉式绿地率（%）"], ["项目整体", "60", "150", "40"]],
    [
        ["汇水分区", "透水铺装面积(㎡)", "硬化地面总面积（㎡）", "透水铺装率（%）"],
        ["项目整体", "100", "200", "50"],
    ],
    [
        ["汇水分区", "设施类型", "调蓄容积（m³）", "硬化面积（㎡）", "单位硬化面积调蓄容积（m³/1000㎡）"],
        ["项目整体", "浅池", "6", "200", "30"],
    ],
    [["汇水分区", "绿色屋面面积（㎡）", "屋面总面积（㎡）", "绿色屋顶率(%)"], ["项目整体", "0", "150", "0"]],
    [
        ["序号", "指标类型", "指标名称", "上位规划", "方案设计"],
        ["1", "控制性", "年径流总量控制率", "75", "79.5"],
        ["2", "", "年径流污染控制率", "50", "55.25"],
        ["3", "", "设计重现期", "", ""],
        ["4", "生态", "下沉式绿地率", "40", "40"],
        ["5", "", "透水铺装率", "60", "50"],
        ["6", "", "种植屋面率", "20", "0"],
    ],
    [["类型", "指标", "备注"]],
]
TABLES[-1].extend(row[1:] for row in TABLES[-2][1:])


def multi():
    t = deepcopy(TABLES)
    t[0][1:1] = [["东", "200", "0.50", "75", "20", "2"], ["西", "300", "0.50", "75", "20", "3"]]
    t[1][1:] = [
        ["东", "浅池", "20", "0.1", "70", "1", "2"],
        ["", "小计", "2"],
        ["西", "浅池", "40", "0.1", "70", "1", "4"],
        ["", "小计", "4"],
        ["项目整体", "6"],
    ]
    t[2][1][2] = "2"
    t[2].append(["西", "浅池", "4", "70", "4", "84", "58.80"])
    t[5][1:] = [["东", "浅池", "2", "100", "20"], ["西", "浅池", "4", "100", "40"], ["项目整体", "200", "30"]]
    t.insert(
        2,
        [
            [
                "汇水分区",
                "面积（㎡）",
                "综合径流系数",
                "调蓄容积(m³)",
                "年径流总量控制率(%)",
                "面积权重",
                "场地年径流总量控制率(%)",
            ],
            ["东", "200", "0.50", "2", "74", "0.40", "80"],
            ["西", "300", "0.50", "3", "84", "0.60", ""],
        ],
    )
    return t


def fixture():
    return {
        "settings": {"floor_area_m2": "550", "green_percent": "30", "zone": "V区(60%≤α≤85%)"},
        "sponge_overview": FIELDS.copy(),
        "overview_filled": list(FIELDS),
    }


def make_doc(path, ps=P, tables=TABLES):
    def p(val):
        return "<w:p><w:r><w:t>" + escape(val) + "</w:t></w:r></w:p>"

    doc = f'<w:document xmlns:w="{data.W[1:-1]}"><w:body>'
    doc += "".join(map(p, ps))
    for tab in tables:
        doc += "<w:tbl>"
        for row in tab:
            doc += "<w:tr>" + "".join("<w:tc>" + p(x) + "</w:tc>" for x in row) + "</w:tr>"
        doc += "</w:tbl>"
    with ZipFile(path, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("word/document.xml", doc + "</w:body></w:document>")


class SpongeTableTests(unittest.TestCase):
    def test_old_readback_matches_only_bound_fields(self):
        args = fixture()
        args.update(sponge_overview={}, overview_filled=[])
        got = data.check_overview(P, args)
        self.assertFalse(got["all_read_back"])
        self.assertEqual(set(got["confirmed"]), {"green_percent", "floor_area_m2"})

    def test_supplied_values_have_to_be_in_labelled_positions(self):
        for name in FIELDS:
            args = fixture()
            args["sponge_overview"][name] = "50" if name in ("floor_area_m2", "green_percent") else "办公"
            if FIELDS[name] == args["sponge_overview"][name]:
                args["sponge_overview"][name] = "联合办公"
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "正文"):
                data.check_overview(P + ["附录远山50办公"], args)

    def test_signed_existing_values_and_duplicate_paragraph(self):
        args = fixture()
        args.update(sponge_overview={}, overview_filled=[], overview_sha256=data.fingerprints(FIELDS))
        self.assertTrue(data.check_overview(P, args)["all_read_back"])
        for wrong in ([x.replace("远山", "新区") for x in P], P + [P[1]], P + [P[2]], P[:2]):
            with self.assertRaisesRegex(ValueError, "正文"):
                data.check_overview(wrong, args)

    def test_single_subtotal_with_extra_cells(self):
        t = deepcopy(TABLES)
        t[1][0][5:5] = ["碎石层厚度（m）", "孔隙率"]
        t[1][1][5:5] = ["0.2", "0.1"]
        t[1][2][2:2] = ["", ""]
        d = data.parse(t, P, fixture())
        self.assertEqual(d["overall"]["difference_m3"], 1)
        self.assertEqual(d["unit_storage"]["recomputed"], 30)
        self.assertIsNone(d["indicators"][0]["check_pct"])

    def test_cross_table_differences_are_not_overwritten(self):
        d = data.parse(TABLES, P, fixture())
        self.assertEqual(d["disagreements"], 2)
        self.assertEqual((d["indicators"][0]["detail_pct"], d["indicators"][0]["summary_pct"]), (80, 79.5))
        self.assertEqual(d["indicators"][1]["body_pct"], 55.25)
        self.assertEqual(d["indicators"][1]["check_pct"], 56)
        self.assertEqual(d["indicators"][4]["summary_pct"], 0)
        self.assertIsNone(d["period"]["design_y"])
        self.assertNotIn("达标", str(d))

    def test_warning_when_unit_table_uses_different_volume(self):
        t = deepcopy(TABLES)
        t[5][1][2] = "3"
        args = fixture()
        args["settings"]["zone"] = "I区(85%≤α≤90%)"
        d = data.parse(t, P, args)
        self.assertEqual(d["unit_storage"]["subtotal_m3"], 3)
        self.assertTrue(any("单位硬化" in w for w in d["warnings"]))
        self.assertTrue(any("分区范围" in w for w in d["warnings"]))

    def test_reference_percentages_recalculated(self):
        d = data.parse(multi(), P, fixture())
        self.assertEqual([x["check_pct"] for x in d["indicators"]], [80, 56, 40, 50, 0])
        self.assertEqual(d["areas"][1]["control_table_m3"], 3)
        self.assertEqual(d["areas"][1]["storage_m3"], 4)
        self.assertTrue(any("分区控制率表" in s for s in d["warnings"]))

    def test_invalid_zone_and_same_total_different_facilities(self):
        for i, j, k, bad in [
            (0, 2, 0, "东"),
            (1, 3, 0, "东"),
            (1, 1, -1, "3"),
            (2, 1, 1, "201"),
            (2, 2, 0, "东"),
            (2, 1, -1, "79"),
            (3, 1, 2, "1"),
            (3, 2, 3, "85"),
            (3, 2, 1, "花园"),
            (5, 1, -1, "102"),
        ]:
            t = multi()
            t[i][j][k] = bad
            with self.subTest((i, j, k)), self.assertRaises(ValueError):
                data.parse(t, P, fixture())

    def test_reordered_tables_use_titles_instead_of_offsets(self):
        d = data.parse(TABLES[::-1], P, fixture())
        self.assertEqual(d["tables"]["summary"], 2)
        self.assertEqual(d["tables"]["required"], 9)
        self.assertEqual(d["indicators"][0]["table"], 7)

    def test_ambiguous_tables_fail(self):
        for missing in range(len(TABLES)):
            for t in (TABLES[:missing] + TABLES[missing + 1 :], TABLES + [TABLES[missing]]):
                with self.subTest(missing=missing), self.assertRaises(ValueError):
                    data.parse(t, P, fixture())

    def test_non_numeric_values_are_not_zero(self):
        for bad in ("-1", "NaN", "Infinity", "20%", "=2+2", "0.2a", "", "1e4", "101"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                data.pct(bad)

    def test_csv_retains_blanks_and_protects_formula_prefix(self):
        d = data.parse(TABLES, P, fixture())
        d["facilities"][0]["type"] = "=FORMULA()"
        files = review.csv_content(d)
        self.assertEqual(len(files), 3)
        self.assertIn("'=FORMULA()", files["sponge_facilities.csv"].decode("utf-8-sig"))
        rows = list(csv.reader(io.StringIO(files["sponge_indicators.csv"].decode("utf-8-sig"))))
        self.assertEqual(rows[1][7], "")
        self.assertEqual(rows[-1][4], "")
        self.assertEqual(len({len(row) for row in rows}), 1)


class SpongeDeliveryTests(unittest.TestCase):
    def setUp(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.multiple(b, BASE=home, CASES=home / "cases", BUS=home / "exchange"))
        self.enterContext(patch.object(native_params, "ROOT", home / "studies"))
        self.runid = "c" * 32
        self.folder = home / "studies" / self.runid
        self.folder.mkdir(parents=True)
        self.path = home / "cases" / "SPON" / "示例" / "test.dwg"
        self.path.parent.mkdir(parents=True)
        self.path.write_bytes(b"test dwg")
        self.doc = self.folder / "SPON.docx"
        make_doc(self.doc)
        self.record = dict(
            run=self.runid,
            module="SPON",
            state="exported",
            command="LJ_SC_HMZP",
            format="word",
            calculate=False,
            export_verified=True,
            simulation_verified=False,
            drawing=str(self.path),
            drawing_sha256=h.digest(self.path),
            steps=["海绵专篇 / 生成专篇", "海绵专篇 / 退出"],
            overview_sha256=data.fingerprints(FIELDS),
            **fixture(),
        )
        proof = native_report.verify(self.doc, "SPON")
        data.confirm(self.record, proof)
        self.record["report"] = proof
        self.save()

    def save(self):
        b.save(self.folder / "report.json", self.record)

    def test_status_original_values_and_no_private_strings(self):
        a = native_report.status(self.runid)
        self.assertTrue(a["sponge_sources_current"])
        self.assertFalse(a["simulation_verified"])
        self.assertEqual(a["sponge_disagreements"], 2)
        r = review.analysis(self.runid)
        self.assertNotIn("远山", str(r))
        self.assertEqual(len(r["overview"]["confirmed"]), 6)
        self.assertNotIn("export_id", r)

    def test_modified_dwg(self):
        self.path.write_bytes(b"different")
        self.assertFalse(native_report.status(self.runid)["sponge_sources_current"])
        with self.assertRaises(ValueError):
            review.analysis(self.runid)
        with self.assertRaises(ValueError):
            delivery.create([self.runid])

    def test_doc_body_not_accepted_on_changed_digest(self):
        make_doc(self.doc, P + ["额外文字"])
        self.assertFalse(native_report.read(self.runid)["export_verified"])
        with self.assertRaises(ValueError):
            review.analysis(self.runid)

    def test_rechecked_digest_only_does_not_override_field_match(self):
        make_doc(self.doc, [p.replace("远山", "远水") for p in P])
        self.record["report"].update(native_report.verify(self.doc, "SPON"))
        self.save()
        with self.assertRaisesRegex(ValueError, "正文"):
            review.analysis(self.runid)
        with self.assertRaises(ValueError):
            delivery.create([self.runid])

    def test_non_spon_and_unverified_commands(self):
        for k, v in (
            ("command", "OTHER"),
            ("state", "dispatching"),
            ("calculate", True),
            ("simulation_verified", True),
            ("export_verified", False),
            ("module", "SUN"),
            ("format", "excel"),
            ("steps", []),
        ):
            with self.subTest(k=k), self.assertRaises(ValueError):
                data.review(dict(self.record, **{k: v}))

    def test_export_rechecks_source(self):
        initial = review.source(self.runid)
        with patch.object(review, "source", side_effect=[initial, {}]), self.assertRaises(ValueError):
            review.analysis(self.runid, export_csv=True)
        self.assertEqual(list((b.BASE / "exports").iterdir()), [])

    def test_data_only_and_original_report_delivery(self):
        r = review.analysis(self.runid, export_csv=True)
        self.assertEqual(len(r["outputs"]), 3)
        preview = delivery.create([self.runid, r["export_id"]])
        self.assertEqual(preview["counts"]["files"], 4)
        self.assertEqual(preview["counts"]["receipts"], 2)
        self.assertFalse(preview["simulation_verified"])

    def test_changed_csv_with_new_digest_cannot_be_delivered(self):
        r = review.analysis(self.runid, export_csv=True)
        file = Path(r["outputs"][0]["file"])
        file.write_bytes(file.read_bytes() + b"x")
        r["outputs"][0]["sha256"] = h.digest(file)
        b.save(Path(r["summary"]), r)
        with self.assertRaises(ValueError):
            delivery.create([r["export_id"]])

    def test_missing_or_swapped_files(self):
        r = review.analysis(self.runid, export_csv=True)
        for parts in (r["outputs"][:-1], r["outputs"] + [r["outputs"][0]]):
            b.save(Path(r["summary"]), dict(r, outputs=parts))
            with self.assertRaises(ValueError):
                delivery.create([r["export_id"]])

    def test_both_sheets_and_changed_graphic(self):
        r = review.analysis(self.runid, export_board=True)
        self.assertEqual(delivery.create([r["export_id"]])["state"], "preview")
        raw = next(a for a in r["outputs"] if a["file"].endswith("sponge_rates.svg"))
        page = Path(raw["file"])
        original = page.read_text("utf-8")
        self.assertIn("79.50", original)
        self.assertNotIn("远山", original)
        page.write_text(original.replace("79.50", "90.00"), "utf-8")
        raw["sha256"] = h.digest(page)
        b.save(Path(r["summary"]), r)
        with self.assertRaises(ValueError):
            delivery.create([r["export_id"]])

    def test_warnings_cannot_be_suppressed(self):
        r = review.analysis(self.runid, export_csv=True)
        r["warnings"] = []
        b.save(Path(r["summary"]), r)
        with self.assertRaises(ValueError):
            delivery.create([r["export_id"]])


if __name__ == "__main__":
    unittest.main()
