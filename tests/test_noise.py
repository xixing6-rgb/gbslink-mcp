"""Generated SEDU fixtures. No software, customer drawings or vendor reports needed."""

import csv
import datetime as dt
import hashlib
import io
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from zipfile import ZipFile

import bridge as b
import native_history
import native_noise as worker
import native_params
import native_report
import noise_data as data
import noise_input
import noise_layout as layout
import noise_report as report
import report_images

HEADER = '<?xml version="1.0" encoding="GB2312"?>'
AREA = (
    "<计算区域><顶点数>4</顶点数>"
    + "".join(f"<点坐标>{x},{y},0</点坐标>" for x, y in [(0, 0), (60, 0), (60, 40), (0, 40)])
    + "</计算区域>"
)
SOLVER = (
    HEADER + "<噪声项目><全局设置><平面网格点离地高度>1.5</平面网格点离地高度>"
    "<平面网格水平间距>20</平面网格水平间距><立面网格水平间距>3</立面网格水平间距>"
    "<建筑物达标统计方式>0</建筑物达标统计方式><地面高度>0</地面高度></全局设置>"
    + AREA
    + "<建筑物><名称>A-5</名称><高度>6</高度></建筑物></噪声项目>"
)


def points(tag, rows, outline=""):
    return (
        f"<{tag}>{outline}<点数>{len(rows)}</点数>" + "".join(f"<点值>{p}</点值>" for p in rows) + f"</{tag}>"
    )


def make_xml():
    out = [
        HEADER,
        "<室外噪声彩图数据><粗算>0</粗算><平移基点><点坐标>0,0,0</点坐标></平移基点>",
        AREA,
        points(data.PLAN, ["0,20,1.5,74.9,68.8", "20,20,1.5,57,44"]),
        points(data.LINE, ["5,5,1.5,59.6,53.4", "10,5,1.5,51,53.5", "10,10,1.5,52,51"]),
        points(data.SECTION, ["0,0,1.5,50,40", "5,0,1.5,51,41", "0,0,4.5,50,40", "5,0,4.5,51,41"]),
    ]
    corners = ["5,5", "10,5", "10,10", "5,10"]
    for a, c in zip(corners, corners[1:] + corners[:1]):
        outline = "<轮廓点数>4</轮廓点数>" + "".join(
            f"<轮廓点>{p},{z},-99,-99</轮廓点>" for p, z in [(a, 0), (c, 0), (c, 6), (a, 6)]
        )
        out.append(points(data.FACE, [a + ",1.5,57,45", a + ",4.5,70,62"], outline))
    out.append(
        "<建筑物噪声极值点><点数>1</点数><名称>A-5</名称>"
        "<点值>7.5,7.5,6,59.6,53.5</点值></建筑物噪声极值点></室外噪声彩图数据>"
    )
    return "".join(out)


XML = make_xml()


def tables():
    limits = ["2类噪声限值", "3类噪声限值", "得分情况"]
    return [
        [["名称", "建筑高度(米)", "底标高(米)"], ["A-5", "6", "0"]],
        [
            ["建筑名称", "时段", "1.5米高度噪声最大值", *limits],
            ["A-5", "昼间", "60", "60", "65", "5"],
            ["", "夜间", "54", "50", "55", ""],
        ],
        [["时段", "噪声最大值", *limits], ["昼间", "60", "60", "65", "5分"], ["夜间", "54", "50", "55", ""]],
    ]


class AcousticData(unittest.TestCase):
    def setUp(self):
        self.xml = XML.encode("gb2312")
        self.result, self.groups = data.parse(self.xml)
        self.buildings = self.result["buildings"]

    def test_distinct_plan_line_facade_and_scalar_summary(self):
        r = self.result
        self.assertEqual(r["point_count"], 17)
        self.assertEqual(r["area_m2"], 2400)
        self.assertEqual(r["plan_night"], [44, 68.8])
        self.assertEqual(self.buildings["A-5"]["night"], 53.5)
        facade = data.facade_groups(self.xml, r, self.groups)
        self.assertEqual(facade["A-5"]["night"], 62)
        self.assertEqual(facade["A-5"]["positions"], 4)
        r.update(facades=facade, **data.match_tables(tables(), self.buildings))
        self.assertEqual(r["reported_max"], [60, 54])
        self.assertEqual(r["reported_score"], "5分")
        out = report.csv_content(r, self.groups)
        rows = list(csv.reader(io.StringIO(out["noise_grid.csv"].decode("utf-8-sig"))))
        self.assertEqual(len(rows), 18)
        self.assertEqual(sum(row[3] == "A-5" for row in rows), 11)
        self.assertIn("53.5,60,54,5", out["noise_buildings.csv"].decode("utf-8-sig"))

    def test_broken_wall_does_not_assign_facade_to_a_building(self):
        raw = XML.replace("5,5,0,-99", "6,5,0,-99", 1).encode("gb2312")
        self.assertEqual(data.facade_groups(raw, *data.parse(raw)), {})

    def test_disallow_approximation_unsafe_names_and_missing_points(self):
        for old, new in [
            ("<粗算>0", "<粗算>1"),
            ("59.6,53.4", "52,53.4"),
            ("7.5,7.5,6", "55,5,6"),
            ("A-5", "=cmd"),
            ("A-5", "+H"),
            ("1.5,74.9", "2,74.9"),
            ("1.5,51,53.5", "1.5,NaN,53.5"),
            ("<点数>3", "<点数>9"),
            ("60,40,0", "60,25,0"),
            ("7.5,7.5,6", "7.5,7.5,0"),
            ("20,20,1.5", "0,20,1.5"),
            (HEADER, HEADER + "<!DOCTYPE a>"),
        ]:
            with self.subTest(old=old, new=new), self.assertRaises(ValueError):
                data.parse(XML.replace(old, new, 1).encode("gb2312"))

    def test_native_input_bound_to_actual_area_height_and_settings(self):
        raw = SOLVER.encode("gb2312")
        profile = noise_input.parse(raw, 2400)
        self.assertEqual(profile["sha256"], hashlib.sha256(raw).hexdigest())
        noise_input.compare(profile, self.result)
        for old, new in [(">20<", ">10<"), (">1.5<", ">3<"), (">6<", ">-1<"), ("60,40,0", "59,40,0")]:
            with self.subTest(old=old), self.assertRaises(ValueError):
                noise_input.parse(SOLVER.replace(old, new).encode("gb2312"), 2400)
        with self.assertRaises(ValueError):
            noise_input.parse(raw, 2600)
        with self.assertRaises(ValueError):
            noise_input.compare(dict(profile, heights={"A-5": 12}), self.result)

    def test_word_consistency_round_half_up_limits_and_periods(self):
        for tab, row, col, bad in [
            (0, 1, 1, "15"),
            (0, 1, 2, "3"),
            (1, 1, 0, "A-6"),
            (1, 2, 1, "昼间"),
            (1, 2, 2, "53"),
            (1, 1, 2, "75"),
            (2, 1, 1, "75"),
            (1, 1, 3, "55"),
            (2, 1, 4, "-"),
        ]:
            obj = tables()
            obj[tab][row][col] = bad
            with self.subTest(tab=tab, row=row, col=col), self.assertRaises(ValueError):
                data.match_tables(obj, self.buildings)
        with self.assertRaises(ValueError):
            data.match_tables(tables() * 2, self.buildings)

    def test_previous_range_display_and_unknown_copy(self):
        message = "计算范围：6.87万㎡\r\n注：总图框内的可见模型均参与计算"
        self.assertEqual(worker.range_value(message), 68700)
        self.assertEqual(data.round_to(68692.9356, 100), 68700)
        for bad in (message + "确认", message.replace("6.87", "6.879"), message.replace("万", "")):
            with self.assertRaises(ValueError):
                worker.range_value(bad)
        for bad in (0, 1, False, 12.5, 68701, 10_000_000, "68700"):
            with self.assertRaises(ValueError):
                data.area_input(bad)

    def test_cad_date_names_month_day_second_padding_and_staleness(self):
        t = dt.datetime(2026, 1, 2, 6, 7, 8).timestamp()
        name = "test.A_噪声分析彩图_昼间_2026-1-2_6-7-8.bmp"
        with patch.object(worker.time, "time", return_value=t + 1):
            self.assertTrue(worker.default_map_name(name, "test.A", "day", t - 2))
            self.assertTrue(worker.default_map_name(name[:-5] + "08.bmp", "test.A", "day", t))
            for bad in [
                name.replace(".A", "_A"),
                name.replace("昼间", "夜间"),
                name.replace("_6-", "_7-"),
                "D:/" + name,
            ]:
                self.assertFalse(worker.default_map_name(bad, "test.A", "day", t))
            self.assertFalse(worker.default_map_name(name, "test.A", "day", t + 5))

    def test_no_partial_exports_and_no_handoff_on_missing_solver(self):
        for rec in (
            {},
            {"module": "SEDU", "state": "blocked"},
            {"state": "exported", "noise_totals_checked": True},
        ):
            with self.assertRaises(ValueError):
                report.review(rec)
        with tempfile.TemporaryDirectory() as d, self.assertRaises(ValueError):
            worker.check_stages(Path(d), {}, Path(d) / "A.dwg")


def vector(offset):
    return (
        struct.pack("<IHhhhhHIH", 0x9AC6CDD7, 0, 0, 0, -32768, 29184, 8192, 0, 34065)
        + struct.pack("<HHHIHIH", 1, 9, 768, 9 + 8 + 3, 4, 8, 0)
        + struct.pack("<IHHhhhh", 8, 0x325, 2, 100, 200, 110, 205 + offset)
        + struct.pack("<IH", 3, 0)
    )


def doc_file(path, count=2, duplicate=False):
    parts = []
    refs = []
    with ZipFile(path, "w") as z:
        for i in range(count):
            parts.append(
                "<wp:inline>"
                + layout.OLD[0].decode()
                + f'<a:blip r:embed="i{i}"/><a:xfrm>'
                + layout.OLD[1].decode()
                + "</a:xfrm></wp:inline>"
            )
            refs.append(f'<Relationship Id="i{i}" Type="{report_images.REL}" Target="media/img{i}.wmf"/>')
            z.writestr(f"word/media/img{i}.wmf", vector(0 if duplicate else i))
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr(
            "word/document.xml",
            f'<doc xmlns:wp="{layout.WP[1:-1]}" xmlns:a="{layout.A[1:-1]}" xmlns:r="{layout.R[1:-1]}">'
            + "<t>场地噪声"
            + "复核" * 80
            + "</t>"
            + "".join(parts)
            + "</doc>",
        )
        z.writestr("word/_rels/document.xml.rels", "<Relationships>" + "".join(refs) + "</Relationships>")


class NoiseRender(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.src = Path(tmp) / "source.docx"
        self.dest = Path(tmp) / "fit.docx"

    def test_word_original_is_retained_and_only_display_dimensions_change(self):
        doc_file(self.src)
        raw = self.src.read_bytes()
        self.assertEqual(native_report.verify(self.src, "SEDU")["layout_warning"], layout.WARNING)
        plan = layout.prepare(self.src)
        self.assertEqual(len(plan["figures"]), 2)
        self.assertEqual(layout.prepare(self.src, self.dest), plan)
        self.assertEqual(raw, self.src.read_bytes())
        self.assertEqual(layout.prepare(self.dest), {})
        with ZipFile(self.src) as a, ZipFile(self.dest) as c:
            self.assertEqual(a.namelist(), c.namelist())
            for key in a.namelist():
                raw = a.read(key)
                if key == layout.BODY:
                    for old, new in zip(layout.OLD, layout.NEW):
                        self.assertEqual(raw.count(old), 2)
                        raw = raw.replace(old, new)
                self.assertEqual(c.read(key), raw)
        with self.assertRaises(FileExistsError):
            layout.prepare(self.src, self.dest)

    def test_unrecognized_or_duplicate_figure_not_patched(self):
        for n, repeat in [(1, False), (3, False), (2, True)]:
            doc_file(self.src, n, repeat)
            with self.subTest(n=n, repeat=repeat), self.assertRaises(ValueError):
                layout.prepare(self.src, self.dest)
            self.assertFalse(self.dest.exists())

    def test_vector_requires_valid_header_records_polyline_and_end(self):
        v = vector(0)
        data.check_vector(v)
        for bad in [
            v[:5],
            v[:-1],
            v + b"tail",
            v[:8] + b"X" + v[9:],
            v[:44] + b"\x00\x00" + v[46:],
            v[:46] + b"\x05\x00" + v[48:],
            v[:-2] + b"\x10\x01",
        ]:
            with self.assertRaises(ValueError):
                data.check_vector(bad)

    def test_vector_check_uses_page_space_and_painted_strokes(self):
        from pypdf import PdfWriter
        from pypdf.generic import DecodedStreamObject, NameObject

        writer = PdfWriter()
        page = writer.add_blank_page(width=610, height=790)
        path = "110 125 m\n" + "".join(f"{110 + i % 30 * 5} {125 + i // 30 * 5} l\n" for i in range(450))

        def draw(translate=0, paint="S", geometry=path):
            out = DecodedStreamObject()
            out.set_data(f"q 1 0 0 1 {translate} 15 cm\n{geometry}{paint} Q\n".encode("ascii"))
            page[NameObject("/Contents")] = out
            return layout.vector_check(page)

        self.assertEqual(draw(), 451)
        for kw in [
            {"translate": 1234567},
            {"translate": 500},
            {"paint": "n"},
            {"geometry": "10 20 m 100 200 l\n"},
        ]:
            with self.assertRaises(ValueError):
                draw(**kw)

    def test_old_pdf_not_a_delivery_candidate(self):
        row = {"module": "SEDU", "report": {"pages": 14}}
        incomplete = native_history._incomplete
        self.assertEqual(incomplete("pdf", "", row, self.src), "verify_sedu_layout")
        self.assertFalse(incomplete("pdf", "", dict(row, layout_adjustment={}), self.src))
        self.assertTrue(incomplete("pdf", "", dict(row, layout_adjustment={"kind": "test"}), self.src))
        self.assertFalse(incomplete("pdf", "", dict(row, module="CEEB"), self.src))


class NoiseBinding(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.multiple(b, BASE=base, SUITE=base / "suite", CASES=base / "cases"))
        self.enterContext(patch.object(native_params, "ROOT", base / "studies"))
        self.enterContext(
            patch.dict(
                b.CAT,
                {
                    "SEDU": {
                        "actions": {"LJ_ZS_ZSBG": "噪声报告", "LJ_ZS_ZSJS": "噪声计算"},
                        "installed": True,
                    }
                },
            )
        )
        self.dwg = b.CASES / "SEDU" / "A" / "One.dwg"
        self.new = b.CASES / "SEDU" / "B" / "Two.dwg"
        for p in [self.dwg, self.new]:
            p.parent.mkdir(parents=True)
            p.write_bytes(b"test")
        self.job = {
            "run": "1" * 32,
            "state": "no_new_artifact",
            "module": "SEDU",
            "command": worker.CALC,
            "sent": 11.0,
            "ended": 13.0,
            "host": {"pid": 1},
            "drawing": str(self.dwg),
            "drawing_sha256": hashlib.sha256(b"test").hexdigest(),
        }
        self.rec = base / "studies" / self.job["run"] / "artifacts.json"
        self.rec.parent.mkdir(parents=True)
        b.save(self.rec, self.job)

    def test_preview_requires_empty_model_directory_and_explicit_area(self):
        kw = {"module": "SEDU", "drawing": "A/One.dwg", "calculate": True}
        preview = native_report.start(**kw, noise_area_m2=68700)
        self.assertEqual(preview["stages"], ["LJ_ZS_ZSJS", "LJ_ZS_ZSBG"])
        self.assertFalse(preview["simulation_verified"])
        with self.assertRaises(ValueError):
            native_report.start(**kw)
        with self.assertRaises(ValueError):
            native_report.start("SEDU", "A/One.dwg", noise_area_m2=68700)
        for p in (self.dwg.parent / "Noise-night.bmp", self.dwg.with_suffix("") / "result"):
            p.parent.mkdir(exist_ok=True)
            p.write_bytes(b"old")
            with self.assertRaises(ValueError):
                native_report.start(**kw, noise_area_m2=68700)
            self.assertEqual(p.read_bytes(), b"old")
            p.unlink()

    def test_open_new_tab_only_after_terminal_dispatched_artifact(self):
        kw = {"module": "SEDU", "drawing": "B/Two.dwg", "after_artifact": self.job["run"]}
        preview = native_params.prepare(**kw)
        self.assertEqual(preview["open_mode"], "new_tab")
        self.assertEqual(preview["after_artifact"], self.job["run"])
        with self.assertRaises(ValueError):
            native_params.prepare(**kw, after_report=self.job["run"])
        with self.assertRaises(ValueError):
            native_params.prepare(**dict(kw, drawing="A/One.dwg"))
        for change in [
            {"ended": None},
            {"sent": 0},
            {"module": "SUN"},
            {"state": "waiting_files"},
            {"command": "unknown"},
            {"drawing_sha256": "0" * 64},
            {"host": None},
        ]:
            b.save(self.rec, {**self.job, **change})
            with self.subTest(change=change), self.assertRaises(ValueError):
                native_params.prepare(**kw)

    def test_only_new_solver_child_of_pinned_cad(self):
        exe = b.SUITE / "SEDU2025" / "Noise" / worker.KERNEL
        exe.parent.mkdir(parents=True)
        exe.touch()
        child = Mock(pid=7)
        child.name.return_value = worker.KERNEL
        child.exe.return_value = str(exe)
        child.create_time.return_value = 12
        child.ppid.return_value = 1
        parent = Mock(pid=1)
        parent.children.return_value = [child]
        with patch.object(worker.psutil, "Process", return_value=parent):
            self.assertEqual(worker._kernel(self.job), (7, 12))
            parent.children.return_value = [child, child]
            with self.assertRaises(ValueError):
                worker._kernel(self.job)
            parent.children.return_value = [child]
            for which, bad in [
                ("ppid", 2),
                ("exe", str(exe.parent.parent / worker.KERNEL)),
                ("create_time", 8),
            ]:
                with patch.object(child, which, return_value=bad), self.assertRaises(ValueError):
                    worker._kernel(self.job)


if __name__ == "__main__":
    unittest.main()
