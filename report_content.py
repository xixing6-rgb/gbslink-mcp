"""Reject unchanged vendor templates and read only labelled CEEB result cells.

A filled total is a document property, never a model or compliance check.
"""

from __future__ import annotations

import hashlib
import os
import re
import zipfile
from functools import lru_cache
from pathlib import Path
from unicodedata import normalize

from defusedxml import ElementTree as ET
from defusedxml.common import DefusedXmlException

from paths import SUITE

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_MAX_TEMPLATES = 1024
_LIMIT = 8_000_000


def _plain(text):
    return "".join(normalize("NFKC", text).split())


def _hash(text):
    return hashlib.sha256(_plain(text).encode("utf8")).digest()


@lru_cache(maxsize=4096)
def _template(path, size, mtime):
    """Cache text digests only; a timestamp or size change invalidates this entry."""
    if not 0 < size <= 32_000_000:
        return None
    try:
        with zipfile.ZipFile(path) as doc:
            info = doc.getinfo("word/document.xml")
            if info.file_size > _LIMIT or info.flag_bits & 1:
                return None
            with doc.open(info) as source:
                data = source.read(_LIMIT + 1)
        if len(data) > _LIMIT:
            return None
        root = ET.fromstring(data, forbid_dtd=True)
        text = "".join(y.text or "" for y in root.iter() if y.tag.split("}")[-1] in ("t", "v"))
        return _hash(text) if text else None
    except (
        OSError,
        KeyError,
        ValueError,
        RuntimeError,
        ET.ParseError,
        DefusedXmlException,
        zipfile.BadZipFile,
    ):
        return None


def _catalog(root):
    stack = [root]
    while stack:
        parent = stack.pop()
        with os.scandir(parent) as entries:
            for entry in entries:
                if entry.is_symlink():
                    continue
                directory = entry.is_dir(follow_symlinks=False)
                if not directory and (
                    entry.name.startswith("~") or not entry.name.lower().endswith((".docx", ".dotx"))
                ):
                    continue
                child = Path(entry.path)
                if child.resolve() != child:
                    continue
                if directory:
                    stack.append(child)
                elif entry.is_file(follow_symlinks=False):
                    yield child


def template_check(module, text):
    """Read only the configured module's static sys directory, not other projects."""
    if not re.fullmatch("[A-Z]{3,5}", module):
        raise ValueError("模块代码不符")
    target = _hash(text)
    root = SUITE / (module + "2025") / "sys"
    checked = skipped = 0
    capped = False
    try:
        if root.is_dir() and root.resolve() == root and root.is_relative_to(SUITE):
            for i, p in enumerate(_catalog(root)):
                if i >= _MAX_TEMPLATES:
                    capped = True
                    break
                stamp = p.stat()
                digest = _template(p, stamp.st_size, stamp.st_mtime_ns)
                if not digest:
                    skipped += 1
                elif digest == target:
                    raise ValueError("正文与本机厂商模板或章节相同，不能作为已生成的报告")
                else:
                    checked += 1
    except (OSError, RuntimeError):
        capped = True
    return {
        "templates_compared": checked,
        "templates_skipped": skipped,
        "template_scan_incomplete": capped or bool(skipped) or not checked,
    }


def _cell(cell, *, number=False):
    # Reject nested structures in the cells being measured, rather than
    # joining values from different rows or hidden tracked changes.
    if any(
        next(cell.iter(_W + key), None) is not None
        for key in ("tbl", "del", "ins", "vanish", "fldSimple", "instrText")
    ):
        return "?"
    raw = "".join(node.text or "" for node in cell.iter(_W + "t"))
    if not number:
        return _plain(raw)
    if any(next(cell.iter(_W + key), None) is not None for key in ("br", "cr", "tab")):
        return "?"
    paragraphs = ["".join(node.text or "" for node in p.iter(_W + "t")).strip() for p in cell.iter(_W + "p")]
    if sum(bool(p) for p in paragraphs) != 1:
        return "?"
    return normalize("NFKC", raw).strip()


def _number(value):
    if not re.fullmatch(r"[+-]?(?:[0-9]{1,12}|[0-9]{1,3}(?:,[0-9]{3}){1,3})(?:\.[0-9]{1,8})?", value):
        raise ValueError("碳排放合计栏缺值或格式不明，请核对原生报告")
    return float(value.replace(",", ""))


# The two spellings below occur in 2025 simple and detailed comparison templates.
_PER_M2 = {"kgCO2/(m2·a)", "kgCO2(/m2·a)"}
_COMPARISON = {"碳排放合计" + unit for unit in _PER_M2} | {"碳排放合计"}


def carbon(root):
    """Read design and reference intensity separately from tonnes of operational CO2."""
    summary = {}
    for tbl in root.iter(_W + "tbl"):
        rows = tbl.findall(_W + "tr")
        if not rows:
            continue
        headers = [_cell(cell) for cell in rows[0].findall(_W + "tc")]
        compare = any(h.startswith(("设计建筑碳排放量", "参照建筑碳排放量")) for h in headers)
        operating = bool(headers) and headers[-1] == "碳排放量(tCO2)"
        if not (compare or operating):
            continue
        if compare and (
            len(headers) < 2
            or headers[-2] not in {"设计建筑碳排放量" + unit for unit in _PER_M2}
            or headers[-1] not in {"参照建筑碳排放量" + unit for unit in _PER_M2}
        ):
            raise ValueError("碳排放对照表的列顺序或单位不匹配")
        values = []
        for row in rows[1:]:
            cells = row.findall(_W + "tc")
            if not cells:
                continue
            first = _cell(cells[0])
            if (compare and first in _COMPARISON) or (not compare and first == "建筑运行碳排放合计"):
                values.append([_cell(cell, number=True) for cell in cells[1:]])
        if not values and not compare:
            continue
        if len(values) != 1 or len(values[0]) != (2 if compare else 1):
            raise ValueError("碳排放合计行缺少、重复或列数异常")
        if compare:
            if "design_kgco2_m2_a" in summary:
                raise ValueError("发现多张碳排放对照表，需核对工况")
            design, reference = (_number(v) for v in values[0])
            summary.update(design_kgco2_m2_a=design, reference_kgco2_m2_a=reference)
            if reference <= 0:
                summary["review_reference"] = True
        else:
            if "operational_tco2" in summary:
                raise ValueError("发现多张运行碳排放表，需核对工况")
            summary["operational_tco2"] = _number(values[0][0])
    if not summary:
        raise ValueError("未识别填有数据的碳排放对照表或运行碳排放合计")
    return {"carbon_totals": summary}
