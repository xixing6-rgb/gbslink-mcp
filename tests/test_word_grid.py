"""Table shape and cell-content contracts with no desktop or Office dependency."""

import unittest
from xml.etree import ElementTree as ET

from word_grid import W, parse


def document(tables):
    return ET.fromstring(f'<w:document xmlns:w="{W[1:-1]}"><w:body>{tables}</w:body></w:document>')


def table(rows, columns=3):
    return "<w:tbl><w:tblGrid>" + "<w:gridCol/>" * columns + "</w:tblGrid>" + rows + "</w:tbl>"


def row(*values, before=0, after=0):
    return (
        f'<w:tr><w:trPr><w:gridBefore w:val="{before}"/><w:gridAfter w:val="{after}"/></w:trPr>'
        + "".join(values)
        + "</w:tr>"
    )


def cell(value, prop=""):
    return f"<w:tc><w:tcPr>{prop}</w:tcPr><w:p><w:r><w:t>{value}</w:t></w:r></w:p></w:tc>"


WIDE = '<w:gridSpan w:val="2"/>'
TOP = '<w:vMerge w:val="restart"/>'
DOWN = "<w:vMerge/>"


class WordGrid(unittest.TestCase):
    def test_spanning_both_directions_keeps_continuation_separate(self):
        data = table(
            row(cell("标题", TOP + WIDE), cell("工况"))
            + row(cell("", DOWN + WIDE), cell("夏季"))
            + row(cell("残留文本", WIDE + '<w:vMerge w:val="continue"/>'), cell("冬季"))
        )
        total, tables = parse(document(data))
        self.assertEqual(total, 1)
        grid = tables[0]
        self.assertEqual(grid.matrix(), [["标题", "", "工况"], ["", "", "夏季"], ["", "", "冬季"]])
        self.assertEqual(grid.cells[0].height, 3)
        self.assertEqual(grid.cells[4].text, "残留文本")
        self.assertEqual(grid.cells[4].anchor_row, 1)
        self.assertEqual(grid.stats()["continued_with_text"], 1)
        self.assertEqual(grid.stats()["merged"], 1)

    def test_omitted_grid_cells_are_not_shifted(self):
        _, tables = parse(document(table(row(cell("居中"), before=1, after=1))))
        self.assertEqual(tables[0].matrix(), [["", "居中", ""]])
        self.assertEqual(len(tables[0].cells), 1)

    def test_only_cached_text_and_paragraph_breaks_are_read(self):
        data = (
            "<w:tc><w:p><w:r><w:instrText>DO NOT EXPORT</w:instrText><w:t>长</w:t>"
            "<w:tab/><w:t>度</w:t><w:br/><w:t>m</w:t></w:r></w:p>"
            "<w:p><w:r><w:t>2</w:t><w:drawing><w:t>图内</w:t></w:drawing></w:r></w:p></w:tc>"
        )
        _, tables = parse(document(table(row(data), 1)))
        obj = tables[0].cells[0]
        self.assertEqual(obj.text, "长\t度\nm\n2")
        self.assertTrue(obj.field and obj.graphic)

    def test_nonadjacent_and_incompatible_merges_fail(self):
        for rows in (
            row(cell("", DOWN), after=2),
            row(cell("x", TOP), after=2) + row(cell("", DOWN + WIDE), after=1),
            row(cell("x", TOP), after=2) + row(cell("y"), after=2) + row(cell("", DOWN), after=2),
            row(cell("", '<w:vMerge w:val="bad"/>'), after=2),
        ):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                parse(document(table(rows)))

    def test_ambiguous_shapes_and_markup_are_rejected(self):
        normal = table(row(cell("x")), 1)
        for invalid in (
            table(row(cell("x"))),
            table(row(cell("x"), before=3)),
            table(row(cell("", '<w:gridSpan w:val="0"/>'), after=2)),
            table(row(cell("", '<w:gridSpan w:val="9999"/>'))),
            table(row(cell("x", "<w:hMerge/>")), 1),
            table(row(cell("x", "<w:vanish/>")), 1),
            table(row(cell("x", "<w:del/>")), 1),
            table(row(cell("x" * 32768)), 1),
            table(row(cell("x")), 129),
            "<w:tbl/>",
            normal.replace("</w:tc>", normal + "</w:tc>"),
            normal.replace("<w:tc>", "<w:sdt><w:tc>").replace("</w:tc>", "</w:tc></w:sdt>"),
            normal * 257,
        ):
            with self.subTest(size=len(invalid)), self.assertRaises(ValueError):
                parse(document(invalid))

    def test_table_order_is_document_order_and_selection_is_explicit(self):
        data = document("".join(table(row(cell(v)), 1) for v in "ABC"))
        total, tabs = parse(data, [3, 1])
        self.assertEqual(total, 3)
        self.assertEqual([x.cells[0].text for x in tabs], ["A", "C"])
        self.assertEqual([x.number for x in tabs], [1, 3])
        with self.assertRaises(ValueError):
            parse(data, [4])
