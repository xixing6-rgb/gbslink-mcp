"""Extract original raster bytes referenced by the body of one verified DOCX."""

from __future__ import annotations

import re
import uuid
from collections import Counter
from hashlib import sha256
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from defusedxml import ElementTree as ET

import artifact_tools as artifacts
import bridge as b
import handoff as h
import native_excel
import native_report
from delivery_sources import Collector, safe_file
from verify_package import SHA, ensure

R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
REL = R[1:-1] + "/image"
DRAWING = "{http://schemas.openxmlformats.org/drawingml/2006/main}blip"
VML = "{urn:schemas-microsoft-com:vml}imagedata"
TYPES = {".jpeg": "JPEG", ".jpg": "JPEG", ".png": "PNG", ".bmp": "BMP"}
MAX_PICTURES = 512
MAX_PIXELS = 180_000_000


def _xml(package, name, limit):
    ensure(
        name in package.namelist() and package.getinfo(name).file_size <= limit, "缺少正文或引用表，或过大"
    )
    return ET.fromstring(package.read(name), forbid_dtd=True)


def _references(package):
    """Follow explicit DrawingML and VML references. Never fetch external resources."""
    refs = {}
    ignored = Counter()
    for item in _xml(package, "word/_rels/document.xml.rels", 4_000_000):
        key = item.get("Id")
        ensure(key and key not in refs, "文稿关系编号无效或重复")
        refs[key] = item
    parts = {}
    names = set(package.namelist())
    body = _xml(package, "word/document.xml", 48_000_000)
    occurrences = 0
    for element in body.iter():
        if element.tag not in (DRAWING, VML):
            continue
        rid = element.get(R + ("embed" if element.tag == DRAWING else "id"))
        if not rid:
            ignored["linked_or_unresolved_references"] += 1
            continue
        ensure(rid in refs and refs[rid].get("Type") == REL, "正文中的图片引用无效")
        row = refs[rid]
        if row.get("TargetMode", "Internal") != "Internal":
            ignored["linked_or_unresolved_references"] += 1
            continue
        target = row.get("Target", "")
        ensure(
            re.fullmatch(r"(?:/word/)?media/[a-zA-Z0-9_-]{1,96}\.[a-zA-Z0-9]{2,8}", target),
            "仅处理文稿内的固定媒体路径",
        )
        name = target[1:] if target.startswith("/") else "word/" + target
        ensure(name in names, "正文引用的图片不存在")
        occurrences += 1
        parts[name] = parts.get(name, 0) + 1
        ensure(len(parts) <= MAX_PICTURES and occurrences <= 4096, "文稿引用图片过多")
    return parts, ignored


def _source(run, pins):
    """Allow only a native report receipt or its verified WPS conversion receipt."""
    b.valid(run)
    native = b.BASE / "studies" / run / "report.json"
    pdf = b.BASE / "exports" / run / "pdf.json"
    ensure(native.is_file() != pdf.is_file(), "需要唯一的原生报告或 WPS 转换任务号")
    if native.is_file():
        record = pins.original(run)
        path = Path(record["report"]["path"])
        origin = "report"
    else:
        pins.pdf(run, pdf)
        record = pins.read(pdf)
        origin = "report" if record.get("report_run") else "existing"
        path = Path(record["source"])
    ensure(path.suffix.lower() == ".docx", "只处理已核验的 Word 正文")
    native_report.verify(path, record["module"])
    return record["module"], origin, path, h.case_path(record["module"], record["drawing"])


def _pv_illustrations(dwg, sums, pins):
    """Optionally pair BPV originals by exact file content, irrespective of the suffix in Word."""
    from native_pv import PICTURES

    folder = dwg.parent / dwg.stem / "ReportPics"
    labels = {}
    for name in (*PICTURES, "遮挡分析图.jpg", None):
        p = folder / name if name else dwg.with_suffix(".bmp")
        if not p.is_file() or p.resolve() != p or p.stat().st_size > 40_000_000:
            continue
        digest = h.digest(p)
        if digest in sums:
            label = p.stem if name else "同名 BMP"
            labels.setdefault(digest, []).append(label)
            pins.pin(p, digest)
    return labels


def inspect(run, numbers=None, min_side_px=0, expected_word_sha256=""):
    ensure(type(min_side_px) is int and 0 <= min_side_px <= 10000, "图片短边阈值应为 0 至 10000 像素")
    if numbers is not None:
        ensure(
            isinstance(numbers, list)
            and 1 <= len(numbers) <= MAX_PICTURES
            and all(type(i) is int and 1 <= i <= MAX_PICTURES for i in numbers)
            and len(set(numbers)) == len(numbers),
            "图片序号必须是非空且不重复的正整数列表",
        )
    pins = Collector()
    module, origin, docx, dwg = _source(run, pins)
    digest = pins.pins[docx]
    if expected_word_sha256:
        ensure(SHA.fullmatch(expected_word_sha256) and expected_word_sha256 == digest, "源文稿与指定摘要不符")
    native_excel.office_zip(docx)
    images = []
    pixels = 0
    with ZipFile(docx) as package:
        parts, ignored = _references(package)
        for number, (member, references) in enumerate(parts.items(), 1):
            suffix = PurePosixPath(member).suffix.lower()
            if suffix not in TYPES:
                ignored["unsupported_parts"] += 1
                continue
            ensure(0 < package.getinfo(member).file_size <= 40_000_000, "单张图片过大或为空")
            data = package.read(member)
            shape = artifacts.raster(data, TYPES[suffix])
            pixels += shape["width"] * shape["height"]
            ensure(pixels <= MAX_PIXELS, "文稿内图片像素总量超限")
            if min(shape["width"], shape["height"]) < min_side_px:
                ignored["below_minimum"] += 1
                continue
            if numbers is not None and number not in numbers:
                ignored["not_selected"] += 1
                continue
            images.append(
                dict(
                    number=number,
                    part=member,
                    references=references,
                    file=f"{number:03d}-{module}{suffix}",
                    sha256=sha256(data).hexdigest(),
                    bytes=len(data),
                    **shape,
                )
            )
    if numbers is not None:
        ensure({i["number"] for i in images} == set(numbers), "指定序号不存在、不支持或被尺寸条件排除")
    if module == "BPV":
        labels = _pv_illustrations(dwg, {i["sha256"] for i in images}, pins)
        for image in images:
            if image["sha256"] in labels:
                image["same_bytes_as"] = labels[image["sha256"]]
    pins.recheck()
    data = {
        "source_run": run,
        "origin": origin,
        "module": module,
        "word_sha256": digest,
        "min_side_px": min_side_px,
        "numbers": numbers,
        "images": images,
        "count": len(images),
        "body_parts": len(parts),
        "references": sum(parts.values()),
        "skipped": dict(ignored),
        "simulation_verified": False,
        "note": "仅提取正文引用的 PNG、JPEG、BMP 原始字节。按首次引用排序，序号可跳号。图片可能包含标识、示意图或项目资料。",
    }
    return data, pins, docx


def export(run, numbers=None, min_side_px=0, expected_word_sha256="", execute=False):
    result, pins, source = inspect(run, numbers, min_side_px, expected_word_sha256)
    if not execute:
        return dict(result, state="preview")
    ensure(result["images"], "没有符合选择条件的正文原图")
    root = b.BASE / "exports"
    ensure(root.resolve() == root, "导出根目录异常")
    root.mkdir(exist_ok=True)
    out = root / uuid.uuid4().hex
    with TemporaryDirectory(dir=root) as parent:
        stage = Path(parent) / "pictures"
        stage.mkdir()
        with ZipFile(source) as package:
            for image in result["images"]:
                p = stage / image["file"]
                data = package.read(image["part"])
                ensure(sha256(data).hexdigest() == image["sha256"], "原图在导出过程中发生变化")
                with p.open("xb") as stream:
                    stream.write(data)
                ensure(h.digest(p) == image["sha256"], "图片保存后复核失败")
        pins.recheck()
        result.update(state="exported", export_id=out.name)
        b.save(stage / "images.json", result)
        ensure(not out.exists() and out.resolve() == out, "输出目录已被占用")
        stage.rename(out)
    return dict(result, folder=str(out))


def collect_images(collector, run, file):
    """Re-derive all selected records from the bound source. Trust no path in images.json."""
    row = collector.read(file)
    ensure(row.get("export_id") == run and row.get("state") == "exported", "原图回执未确认")
    expected, pins, _ = inspect(row["source_run"], row["numbers"], row["min_side_px"], row["word_sha256"])
    ensure(row == dict(expected, export_id=run, state="exported"), "图片与文稿引用、尺寸或源回执不符")
    for path, digest in pins.pins.items():
        collector.pin(path, digest)
    message = "原生报告任务" if row["origin"] == "report" else "既有 Word"
    message += f" · {row['count']} 张。序号按正文首次引用排列，保留内嵌文件原始内容。"
    if row["module"] == "BPV":
        message += " 标注同源的图片与工程目录原图逐字节一致。"
    collector.start(run, row["module"], "报告原图", message, file)
    collector.entry.update(word_sha256=row["word_sha256"], source_run=row["source_run"])
    for item in row["images"]:
        label = f"图 {item['number']:02d}"
        if item.get("same_bytes_as"):
            label += " · 同源 " + "、".join(item["same_bytes_as"])
        p = safe_file(file.parent / item["file"], file.parent)
        info = collector.add(p, item["sha256"], label, file.parent)
        info.update(word_part=item["part"], references=item["references"])
