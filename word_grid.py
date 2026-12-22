"""Bounded OOXML table reader. Coordinates refer to the Word table grid, starting at 1."""

from __future__ import annotations

import re
from dataclasses import dataclass

from verify_package import ensure

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
MAX_TABLES = 256
MAX_COLUMNS = 128
MAX_SLOTS = 250_000
MAX_TEXT = 32_767
_NON_TEXT = {W + k for k in ("drawing", "pict", "object", "sym", "txbxContent")}
_UNSUPPORTED = {
    W + k
    for k in (
        "hMerge",
        "del",
        "ins",
        "moveFrom",
        "moveTo",
        "cellDel",
        "cellIns",
        "cellMerge",
        "tblGridChange",
        "tcPrChange",
        "trPrChange",
        "vanish",
        "webHidden",
        "altChunk",
    )
}
_BREAKS = {W + "tab": "\t", W + "br": "\n", W + "cr": "\n", W + "noBreakHyphen": "\u2011"}
_FIELDS = {W + k for k in ("fldSimple", "fldChar", "instrText")}


@dataclass
class Cell:
    row: int
    col: int
    text: str
    width: int
    anchor_row: int
    height: int = 1
    graphic: bool = False
    field: bool = False

    @property
    def continuation(self):
        return self.anchor_row != self.row


@dataclass
class Table:
    number: int
    rows: int
    columns: int
    cells: list[Cell]
    caption: str = ""

    def matrix(self, limit=None):
        height = self.rows if limit is None else min(limit, self.rows)
        grid = [[""] * self.columns for _ in range(height)]
        for cell in self.cells:
            if cell.row > height:
                break
            if not cell.continuation:
                grid[cell.row - 1][cell.col - 1] = cell.text
        return grid

    def stats(self):
        return {
            "number": self.number,
            "rows": self.rows,
            "columns": self.columns,
            "cells": len(self.cells),
            "merged": sum((c.width > 1 or c.height > 1) and not c.continuation for c in self.cells),
            "continuations": sum(c.continuation for c in self.cells),
            "continued_with_text": sum(c.continuation and bool(c.text.strip()) for c in self.cells),
            "graphic_cells": sum(c.graphic for c in self.cells),
            "field_cells": sum(c.field for c in self.cells),
        }


def _integer(node, path, default, lower=0):
    element = node.find(path)
    if element is None:
        return default
    raw = element.get(W + "val", "")
    ensure(re.fullmatch("[0-9]{1,4}", raw) and lower <= int(raw) <= MAX_COLUMNS, "Word 列跨度超出支持范围")
    return int(raw)


def _content(node):
    # Iterative, so a deeply nested run cannot exhaust the Python call stack.
    parts = []
    paragraph = graphic = field = False
    stack = [node]
    while stack:
        item = stack.pop()
        tag = item.tag
        if tag in _NON_TEXT or tag.endswith(("}AlternateContent", "}oMath", "}oMathPara")):
            graphic = True
            continue
        if tag == W + "p":
            if paragraph:
                parts.append("\n")
            paragraph = True
        elif tag == W + "t":
            parts.append(item.text or "")
        elif tag in _BREAKS:
            parts.append(_BREAKS[tag])
        elif tag in _FIELDS:
            # Field instructions are never exported or evaluated.
            field = True
        stack.extend(reversed(item))
    text = "".join(parts)
    ensure(len(text) <= MAX_TEXT, "单个 Word 单元格文字过长")
    return text, graphic, field


def _parse(node, number, remaining):
    grid = node.find(W + "tblGrid")
    columns = len(grid.findall(W + "gridCol")) if grid is not None else 0
    rows = node.findall(W + "tr")
    ensure(0 < columns <= MAX_COLUMNS and 0 < len(rows) * columns <= remaining, "表格网格缺失或规模超限")
    ensure(len(rows) == sum(1 for _ in node.iter(W + "tr")), "存在无法定位的 Word 表格行")
    ensure(not any(t.tag in _UNSUPPORTED for t in node.iter()), "表格含未支持的修订、隐藏内容或旧式横向合并")
    previous = {}
    cells = []
    for i, row in enumerate(rows, 1):
        col = 1 + _integer(row, W + "trPr/" + W + "gridBefore", 0)
        current = {}
        raw = row.findall(W + "tc")
        ensure(raw and len(raw) == sum(1 for _ in row.iter(W + "tc")), "存在无法定位的 Word 单元格")
        for item in raw:
            width = _integer(item, W + "tcPr/" + W + "gridSpan", 1, lower=1)
            ensure(col + width - 1 <= columns, "Word 合并单元格越界")
            text, graphic, field = _content(item)
            cell = Cell(i, col, text, width, i, graphic=graphic, field=field)
            merge = item.find(W + "tcPr/" + W + "vMerge")
            if merge is not None:
                kind = merge.get(W + "val", "continue")
                ensure(kind in ("restart", "continue"), "Word 纵向合并标记无效")
                if kind == "restart":
                    current[col] = cell
                else:
                    top = previous.get(col)
                    ensure(top is not None and top.width == width, "Word 纵向合并与上一行不匹配")
                    top.height += 1
                    cell.anchor_row = top.row
                    cell.height = 0
                    current[col] = top
            cells.append(cell)
            col += width
        after = _integer(row, W + "trPr/" + W + "gridAfter", 0)
        ensure(col - 1 + after == columns, "Word 行列数与声明的网格不匹配")
        previous = current
    return Table(number, len(rows), columns, cells)


def parse(root, numbers=None):
    body = root.find(W + "body")
    ensure(body is not None, "Word 文稿缺少正文")
    tables = body.findall(W + "tbl")
    ensure(len(tables) <= MAX_TABLES, "正文表格数量超限")
    ensure(len(tables) == sum(1 for _ in body.iter(W + "tbl")), "正文含嵌套或容器表，无法保证表号")
    ensure(numbers is None or set(numbers) <= set(range(1, len(tables) + 1)), "指定的正文表号不存在")
    result = []
    remaining = MAX_SLOTS
    n = 0
    previous = None
    for table in body:
        if table.tag != W + "tbl":
            previous = table if table.tag == W + "p" else None
            continue
        n += 1
        if numbers is not None and n not in numbers:
            previous = None
            continue
        grid = _parse(table, n, remaining)
        if previous is not None and not any(t.tag in _UNSUPPORTED for t in previous.iter()):
            # A nearby paragraph is not necessarily a caption. Only show short, numbered labels.
            text = " ".join("".join(t.text or "" for t in previous.iter(W + "t")).split())
            if len(text) <= 68 and re.match(r"^表\s*[0-9一二三四五六七八九十A-Z]", text):
                grid.caption = text
        previous = None
        remaining -= grid.rows * grid.columns
        result.append(grid)
    return len(tables), result
