"""Shared receipt and XML checks for DOCX content derived from a local task."""

from pathlib import Path

from defusedxml import ElementTree as ET

import bridge as b
import handoff as h
import native_report
from verify_package import ensure


def xml_part(package, name, limit):
    ensure(
        name in package.namelist() and package.getinfo(name).file_size <= limit, "缺少正文或引用表，或过大"
    )
    return ET.fromstring(package.read(name), forbid_dtd=True)


def word_source(run, pins):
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
