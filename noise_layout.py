"""Recover the known SEDU/WPS oversized *layout* of two inline figures.
Nothing touches the source DOCX. The WMF bodies and the document text stay byte-identical.
"""

from __future__ import annotations

import struct
from hashlib import sha256
from zipfile import ZIP_DEFLATED, ZipFile

from defusedxml import ElementTree as ET

from noise_data import check, check_vector
from report_source import xml_part

ISSUE = "声环境报告的沿线图超出页面，需从原生 Word 重新转换"
WARNING = "原生 Word 存在超宽图片，部分阅读器可能仅显示图题。请用 native_pdf_export 转换并检查图形。"
FAIL = "声环境 PDF 未核实两张沿线图的页内矢量内容"
WP = "{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
BODY = "word/document.xml"
OLD = (b'<wp:extent cx="2147483647" cy="8010525"/>', b'<a:ext cx="2147011200" cy="8010525"/>')
NEW = (b'<wp:extent cx="5080000" cy="4524375"/>', b'<a:ext cx="5080000" cy="4524375"/>')


def oversized(root):
    return any(
        max(int(ext.get(k, "0")) for k in ("cx", "cy")) >= 50_000_000 for ext in root.iter(WP + "extent")
    )


def prepare(src, dest=None):
    """Two targeted EMU extents only. Decline a different or ambiguous report."""
    import native_excel
    from report_images import _references

    native_excel.office_zip(src)
    with ZipFile(src) as z:
        root = xml_part(z, BODY, 32_000_000)
        if not oversized(root):
            return {}
        parts, _ = _references(z)
        refs = {row.get("Id"): row for row in xml_part(z, "word/_rels/document.xml.rels", 4_000_000)}
        affected = {}
        for item in root.iter(WP + "inline"):
            ext = item.find(WP + "extent")
            if ext is None or max(int(ext.get(k, "0")) for k in ("cx", "cy")) < 50_000_000:
                continue
            wh = item.findall(".//" + A + "xfrm/" + A + "ext")
            images = item.findall(".//" + A + "blip")
            check(
                len(wh) == len(images) == 1
                and ext.attrib == {"cx": "2147483647", "cy": "8010525"}
                and wh[0].attrib == {"cx": "2147011200", "cy": "8010525"},
                ISSUE,
            )
            rel = refs.get(images[0].get(R + "embed"))
            check(rel is not None and rel.get("TargetMode", "Internal") == "Internal", ISSUE)
            part = "word/" + rel.get("Target", "")
            check(
                part in parts
                and part not in affected
                and part.lower().endswith(".wmf")
                and parts[part] == 1
                and z.getinfo(part).file_size <= 16_000_000,
                ISSUE,
            )
            data = z.read(part)
            check_vector(data)
            check(struct.unpack_from("<HHHH", data, 6) == (0, 0, 32768, 29184), ISSUE)
            affected[part] = sha256(data).hexdigest()
        check(len(affected) == 2 and len(set(affected.values())) == 2, ISSUE)
        raw = z.read(BODY)
        check(all(raw.count(old) == 2 for old in OLD), ISSUE)
        patched = raw.replace(OLD[0], NEW[0]).replace(OLD[1], NEW[1])
        corrected = ET.fromstring(patched, forbid_dtd=True)
        check(not oversized(corrected) and list(root.itertext()) == list(corrected.itertext()), ISSUE)
        if dest is not None:
            with ZipFile(dest, "x", compression=ZIP_DEFLATED) as w:
                for name in z.namelist():
                    w.writestr(name, patched if name == BODY else z.read(name))
            with ZipFile(dest) as w:
                check(
                    w.namelist() == z.namelist()
                    and all(
                        w.read(name) == (patched if name == BODY else z.read(name)) for name in w.namelist()
                    ),
                    ISSUE,
                )
        return {
            "kind": "sedu_inline_layout_v1",
            "figures": affected,
            "width_pt": 400,
            "height_pt": 356.25,
            "note": "转换副本仅修正两幅超宽沿线图的 Word 显示尺寸。原文、数据和内嵌图像不变。",
        }


def vector_check(page):
    """Test WPS's exported segment coordinates in PDF page space, ignoring headers and clip rectangles."""
    from pypdf import Transformation

    stream = page.get_contents()
    check(stream is not None and not page.rotation, FAIL)
    x0, y0, x1, y1 = map(float, page.cropbox)
    matrix = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    stack = []
    points = []
    path = []
    painted = {b"S", b"s", b"f", b"F", b"f*", b"B", b"B*", b"b", b"b*"}
    for args, op in stream.operations:
        if op == b"q":
            stack.append(matrix)
        elif op == b"Q":
            check(stack, FAIL)
            matrix = stack.pop()
        elif op == b"cm":
            matrix = Transformation(tuple(float(v) for v in args)).transform(Transformation(matrix)).ctm
        elif op in (b"m", b"l"):
            x, y = Transformation(matrix).apply_on(tuple(float(v) for v in args))
            check(x0 - 400 < x < x1 + 400 and y0 - 400 < y < y1 + 400, FAIL)
            if x0 + 35 < x < x1 - 35 and y0 + 50 < y < y1 - 50:
                path.append((x, y))
        elif op in painted or op == b"n":
            if op in painted and len(path) >= 2:
                points.extend(path)
            path.clear()
    check(not stack and len(points) >= 400 and len(set(points)) >= 150, FAIL)
    xx, yy = zip(*points)
    check(max(xx) - min(xx) > 85 and max(yy) - min(yy) > 55, FAIL)
    return len(points)


def check_pdf(path):
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    try:
        with path.open("rb") as f:
            pdf = PdfReader(f)
            check(not pdf.is_encrypted and 1 <= len(pdf.pages) <= 200, FAIL)
            figures = {}
            for index, page in enumerate(pdf.pages, 1):
                text = "".join(page.extract_text().split())
                for k, label in (("day", "昼间"), ("night", "夜间")):
                    if f"1.5m高度处声压级平面分布图（{label}）" not in text:
                        continue
                    check(k not in figures, FAIL)
                    figures[k] = {"page": index, "visible_vertices": vector_check(page)}
            check(len(figures) == 2 and figures["day"]["page"] != figures["night"]["page"], FAIL)
            return figures
    except (PdfReadError, IndexError, TypeError, KeyError, OverflowError) as exc:
        raise ValueError(FAIL) from exc
