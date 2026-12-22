"""Native output discovery and format validation for a named Swell case copy."""

from __future__ import annotations
import csv
from pathlib import Path
import re
import sys
import time
import uuid
import zipfile

import bridge as b
import handoff as h
import native_tasks as tasks
import native_excel as excel

ROOT = b.BASE / "studies"
MAX_BYTES = excel.MAX_SIZE
KINDS = {
    "office": {".doc", ".docx", ".xls", ".xlsx"},
    "pdf": {".pdf"},
    "cad": {".dwg", ".dxf"},
    "image": {".png", ".jpg", ".jpeg", ".bmp", ".wmf", ".svg"},
    "data": {
        ".xml",
        ".csv",
        ".txt",
        ".dat",
        ".res",
        ".db",
        ".db3",
        ".yyfx",
        ".zrswb",
        ".out",
        ".hrpsysbin",
        ".spld",
        ".esr",
        ".nr",
        ".beecres",
        ".log",
        ".cpf",
        ".rhs",
        ".sysmap",
    },
}
ALL_EXTS = set().union(*KINDS.values())


def kind_for(path):
    return next((key for key, exts in KINDS.items() if path.suffix.lower() in exts), "other")


def signature(p):
    stat = p.stat()
    return stat.st_size, stat.st_mtime_ns


def raster(source, expected):
    """Use the same pixel limits and actual decoding for disk and embedded pictures."""
    import io
    from PIL import Image

    def open_picture():
        handle = io.BytesIO(source) if isinstance(source, bytes) else source
        return Image.open(handle, formats=[expected])

    with open_picture() as im:
        if im.width * im.height > 40_000_000:
            raise ValueError("图片像素过多")
        if getattr(im, "n_frames", 1) != 1:
            raise ValueError("仅支持单帧图片")
        im.verify()
    with open_picture() as im:
        im.load()
        return dict(width=im.width, height=im.height, image_format=im.format)


def validate_file(path, module=""):
    path = Path(path)
    if path.resolve() != path or not path.is_file():
        raise ValueError("文件路径异常")
    size, stamp = signature(path)
    if not 0 < size <= MAX_BYTES:
        raise ValueError("文件为空或超过 250 MB")
    ext = path.suffix.lower()
    kind = kind_for(path)
    meta = {}
    level = "header"
    with path.open("rb") as stream:
        head = stream.read(4096)
        if ext in (".docx", ".xlsx", ".doc", ".xls"):
            if ext in (".docx", ".xlsx"):
                meta = excel.office_zip(path)
                with zipfile.ZipFile(path) as z:
                    expected = "word/document.xml" if ext == ".docx" else "xl/workbook.xml"
                    if expected not in z.namelist():
                        raise ValueError("缺少文稿主文件")
                    if ext == ".xlsx" and not any(
                        x.startswith("xl/worksheets/") and x.endswith(".xml") for x in z.namelist()
                    ):
                        raise ValueError("缺少工作表")
            else:
                meta = excel.check_ole(path)
            level = "container"
            try:
                import native_report

                office = native_report.verify(path, module)
                meta.update(
                    {k: v for k, v in office.items() if k not in {"path", "sha256", "bytes", "monthly"}}
                )
                meta["office_verified"] = True
                level = "hourly" if office.get("hourly_verified") else "module_text"
            except Exception as exc:
                meta.update(office_verified=False, office_reason=str(exc)[:160])
        elif ext == ".pdf":
            from pypdf import PdfReader
            from pypdf.errors import PdfReadError

            stream.seek(max(0, size - 4096))
            if not head.startswith(b"%PDF-") or b"%%EOF" not in stream.read(4096):
                raise ValueError("PDF 文件头或结束标记异常")
            try:
                reader = PdfReader(stream, strict=True)
                if reader.is_encrypted or not 0 < len(reader.pages) <= 5000:
                    raise ValueError("PDF 已加密、无页面或页数过多")
                for page in reader.pages:
                    if page.mediabox.width <= 0 or page.mediabox.height <= 0:
                        raise ValueError("PDF 页面尺寸无效")
                meta.update(pages=len(reader.pages))
                level = "page_tree"
            except (PdfReadError, KeyError, TypeError, IndexError) as exc:
                raise ValueError("PDF 目录或页面损坏") from exc
        elif ext == ".dwg":
            if not re.match(rb"AC10\d\d", head):
                raise ValueError("DWG 版本头异常")
            meta["version"] = head[:6].decode("ascii")
        elif ext == ".dxf":
            if b"SECTION" not in head.upper():
                raise ValueError("DXF 未找到 SECTION")
        elif ext in (".png", ".jpg", ".jpeg", ".bmp"):
            expected = {".jpg": "JPEG", ".jpeg": "JPEG", ".bmp": "BMP", ".png": "PNG"}[ext]
            # OEM BPV 2025 writes a BMP with this exact JPEG name. Keep the original bytes.
            if (
                module == "BPV"
                and path.parent.name.casefold() == "reportpics"
                and path.name == "遮挡分析图.jpg"
                and head.startswith(b"BM")
            ):
                if len(head) < 54 or int.from_bytes(head[2:6], "little") != size:
                    raise ValueError("BPV 遮挡分析图的 BMP 头与实际大小不符")
                expected = "BMP"
                meta.update(
                    extension_mismatch=True,
                    warning="原生文件扩展名是 .jpg，实际编码为 BMP。请保留原件，按 BMP 读取。",
                )
            meta.update(raster(path, expected))
            level = "decoded"
        elif ext == ".wmf":
            if head[:4] not in (b"\xd7\xcd\xc6\x9a", b"\x01\x00\x00\x00", b"\x01\x00\x09\x00"):
                raise ValueError("WMF 文件头异常")
            if module == "SEDU" and path.name in ("noise_model.wmf","noise_line_day.wmf","noise_line_night.wmf"):
                from noise_data import check_vector

                if size > 16_000_000:
                    raise ValueError("声环境矢量图过大")
                check_vector(path.read_bytes())
                level = "sedu_polyline_wmf"
        elif ext in (".nr", ".beecres") or (module == "CEEB" and ext == ".esr"):
            import carbon_data

            if module != "CEEB":
                raise ValueError("该文件仅适用于 CEEB")
            carbon_data.check_file(path)
            level = "ceeb_xml"
        elif ext == ".xml" and module == "SEDU" and path.name.lower() in ("colormap.xml", "noise_points.xml"):
            import noise_data

            if size > noise_data.MAX_XML:
                raise ValueError("声环境计算数据过大")
            summary, _ = noise_data.parse(path.read_bytes())
            meta.update(point_count=summary["point_count"], buildings=len(summary["buildings"]))
            level = "sedu_xml"
        elif ext == ".xml":
            from native_pv import xml

            tag = {"project.xml": "工程设置", "economic_analysis.xml": "经济效益"}.get(path.name.lower())
            if module != "BPV" or not tag:
                raise ValueError("仅接收 BPV 的工程设置或经济效益 XML")
            xml(path, tag)
            meta.update(root=tag)
            level = "xml"
        elif ext == ".svg":
            from defusedxml import ElementTree

            if size > 16_000_000 or ElementTree.parse(path).getroot().tag.split("}")[-1] != "svg":
                raise ValueError("SVG 过大或根元素缺失")
            level = "xml"
        elif ext in (".csv", ".txt"):
            if b"\0" in head:
                raise ValueError("文本文件含异常 NUL")
            for encoding in ("utf-8-sig", "gb18030"):
                try:
                    with path.open(encoding=encoding, newline="") as f:
                        rows = csv.reader(f) if ext == ".csv" else f
                        lines = cols = 0
                        for row in rows:
                            lines += 1
                            if ext == ".csv":
                                cols = max(cols, len(row))
                    meta.update(encoding=encoding, lines=lines)
                    if ext == ".csv":
                        meta["columns"] = cols
                    level = "text"
                    break
                except UnicodeDecodeError:
                    continue
            else:
                raise ValueError("无法解码文本")
        elif ext in (".db", ".db3"):
            meta["sqlite"] = head.startswith(b"SQLite format 3\0")
            if not meta["sqlite"]:
                level = "checksum_only"
        elif kind == "data":
            # Vendor binary data and logs have no universal validation format.
            level = "checksum_only"
        else:
            raise ValueError("不支持的成果格式")
    sha = h.digest(path)
    if signature(path) != (size, stamp):
        raise ValueError("文件在校验中发生变化")
    return dict(
        name=path.name,
        path=str(path),
        kind=kind,
        extension=ext,
        bytes=size,
        sha256=sha,
        valid=True,
        validation=level,
        **meta,
    )


def candidates(folder, kinds):
    if kinds not in KINDS and kinds != "all":
        raise ValueError("成果类型应为 office、pdf、cad、image、data 或 all")
    allowed = ALL_EXTS if kinds == "all" else KINDS[kinds]
    # Do not follow nested directory junctions/symlinks or hash an out-of-scope file on error.
    stack = [folder]
    count = 0
    while stack:
        current = stack.pop()
        for p in sorted(current.iterdir()):
            count += 1
            if count > 20000:
                raise ValueError("副本目录超过 20000 项，请按工况隔离目录")
            if p.name.startswith(("~", ".gbs-")) or p.is_symlink() or p.resolve() != p:
                continue
            if p.is_dir():
                stack.append(p)
            elif p.is_file() and p.suffix.lower() in allowed:
                yield p


def inspect_file(p, m, dwg, since):
    try:
        item = validate_file(p, m)
    except Exception as exc:
        item = dict(
            name=p.name,
            path=str(p),
            kind=kind_for(p),
            extension=p.suffix.lower(),
            valid=False,
            reason=str(exc)[:180],
            sha256=None,
        )
    try:
        stat = p.stat()
        item["bytes"] = stat.st_size
        item["fresh"] = bool(since and stat.st_mtime >= since - 2)
    except OSError:
        item.update(fresh=False, valid=False)
    item["input_drawing"] = p == dwg
    return item


def _files(module, drawing, since=0, kinds="all"):
    m = b.module(module)
    dwg = h.case_path(m, drawing)
    return [inspect_file(p, m, dwg, since) for p in candidates(dwg.parent, kinds)]


def start(module, drawing, kinds="all", command="", execute=False, timeout_s=300):
    m = b.module(module)
    path = h.case_path(m, drawing)
    if kinds not in KINDS and kinds != "all":
        raise ValueError("成果类型应为 office、pdf、cad、image、data 或 all")
    if command and command not in b.CAT[m]["actions"]:
        raise ValueError("命令不在该模块白名单")
    preview = dict(
        module=m,
        drawing=str(path),
        command=command,
        kinds=kinds,
        expected_extensions=sorted(KINDS[kinds] if kinds != "all" else ALL_EXTS),
        state="preview",
        native_verified=False,
        simulation_verified=False,
    )
    if not execute:
        preview["existing"] = _files(m, drawing, kinds=kinds)
        preview["existing_count"] = len(preview["existing"])
        return preview
    if not command:
        raise ValueError("执行扫描需要填写已确认的菜单命令")
    if not 10 <= timeout_s <= 1800:
        raise ValueError("超时须为 10 至 1800 秒")
    try:
        host = tasks.pin(m, path)
    except tasks.HostUnavailable as exc:
        return exc.result(preview)
    out = ROOT / uuid.uuid4().hex
    out.mkdir(parents=True)
    record = dict(
        preview,
        run=out.name,
        state="queued",
        time=time.time(),
        host=host,
        drawing_sha256=h.digest(path),
        timeout_s=timeout_s,
    )
    return tasks.spawn(out / "artifacts.json", record, __file__)


def pdf_sources(m, path, report_run):
    import native_report

    if report_run:
        record = native_report.read(report_run)
        if (
            not record.get("export_verified")
            or record["module"] != m
            or Path(record["drawing"]) != path
            or record["drawing_sha256"] != h.digest(path)
        ):
            raise ValueError("所选的原生报告与当前模块或图纸不一致")
        doc = Path(record["report"]["path"])
        if (
            doc.parent != ROOT / report_run
            or doc.resolve() != doc
            or doc.suffix.lower() != ".docx"
            or h.digest(doc) != record["report"]["sha256"]
        ):
            raise ValueError("报告不是已核验的 DOCX 或内容已变化")
        native_report.verify(doc, m)
        return [doc]
    docs = []
    for p in candidates(path.parent, "office"):
        if p.suffix.lower() != ".docx":
            continue
        try:
            native_report.verify(p, m)
            docs.append(p)
        except Exception:
            continue
    return docs


def export_pdf(module, drawing, execute=False, report_run=""):
    import subprocess

    m = b.module(module)
    path = h.case_path(m, drawing)
    docs = pdf_sources(m, path, report_run)
    preview = dict(
        module=m,
        drawing=str(path),
        state="preview",
        candidates=[str(x) for x in docs],
        report_run=report_run,
        origin="wps_conversion",
        native_verified=False,
        simulation_verified=False,
    )
    if m == "SEDU" and len(docs) == 1:
        import noise_layout

        preview["layout_adjustment"] = noise_layout.prepare(docs[0])
    if not execute:
        return preview
    if len(docs) != 1:
        raise ValueError("需要唯一的已核验 Word 报告，或传入对应的原生 Word 任务号")
    src = docs[0]
    out = b.BASE / "exports" / uuid.uuid4().hex
    if out.resolve() != out:
        raise ValueError("输出目录异常")
    out.mkdir(parents=True)
    job = dict(preview, run=out.name, state="converting", source=str(src), source_sha256=h.digest(src))
    b.save(out / "pdf.json", job)
    try:
        res = subprocess.run(
            [sys.executable, "-X", "utf8", str(Path(__file__).resolve()), "pdf", out.name],
            cwd=b.BASE,
            creationflags=subprocess.CREATE_NO_WINDOW,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=180,
        )
        if res.returncode:
            raise ValueError("WPS 转换失败，请核对 WPS 安装和当前文稿状态")
        dest = out / (src.stem + ".pdf")
        item = validate_file(dest, m)
        if m == "SEDU" and job.get("layout_adjustment"):
            job["figure_check"] = noise_layout.check_pdf(dest)
        if job["source_sha256"] != h.digest(src):
            raise ValueError("源文稿已发生变化")
        job.update(state="exported", report=item, export_verified=True)
    except subprocess.TimeoutExpired:
        job.update(state="blocked", export_verified=False, reason="WPS 响应超时，请检查窗口。未重发。")
    except (OSError, ValueError) as exc:
        job.update(state="blocked", export_verified=False, reason=str(exc)[:180])
    b.save(out / "pdf.json", job)
    return job


def convert_pdf(run):
    import shutil
    import win32com.client as win

    folder = b.BASE / "exports" / b.valid(run)
    if folder.resolve() != folder:
        raise ValueError("导出目录异常")
    job = b.read(folder / "pdf.json")
    module = b.module(job["module"])
    path = h.case_path(module, job["drawing"])
    docs = pdf_sources(module, path, job["report_run"])
    if docs != [Path(job["source"])] or job["source_sha256"] != h.digest(docs[0]):
        raise ValueError("文稿已发生变化")
    src = docs[0]
    dest = folder / (src.stem + ".pdf")
    if dest.exists() or job["state"] != "converting":
        raise ValueError("不能覆盖已有成果")
    (folder / "started").touch(exist_ok=False)
    # WPS may return an already open document even if a separate COM application was
    # requested. Open a unique, verified copy and never close an existing user document.
    scratch = folder / "input"
    scratch.mkdir()
    copy = scratch / src.name
    if module == "SEDU" and job.get("layout_adjustment"):
        import noise_layout

        if noise_layout.prepare(src, copy) != job["layout_adjustment"] or h.digest(src) != job["source_sha256"]:
            raise ValueError("转换前文稿已变化")
    else:
        shutil.copyfile(src, copy)
        if h.digest(copy) != job["source_sha256"]:
            raise ValueError("转换前文稿已变化")
    app = win.DispatchEx("kwps.Application")
    exclusive = False
    try:
        exclusive = app.Documents.Count == 0 and not app.Visible
        doc = app.Documents.Open(str(copy), ReadOnly=True, AddToRecentFiles=False)
        if Path(doc.FullName) != copy:
            raise ValueError("隔离文稿不匹配")
        try:
            try:
                doc.ExportAsFixedFormat(str(dest), 17)
            except AttributeError:
                doc.SaveAs(str(dest), 17)
        finally:
            if Path(doc.FullName) in (copy, dest):
                doc.Close(False)
    finally:
        if exclusive and not app.Documents.Count:
            app.Quit()


def status(run):
    return tasks.read_state(ROOT, run, "artifacts.json")


def pdf_recheck(run):
    """Validate a late PDF in-place. Never reopen WPS or overwrite the original timeout record."""
    folder = b.BASE / "exports" / b.valid(run)
    job = folder / "pdf.json"
    if job.resolve() != job or not job.is_file() or not (folder / "started").is_file():
        raise ValueError("没有已启动的 PDF 转换任务")
    rec = b.read(job)
    if rec.get("run") != run or rec.get("origin") != "wps_conversion":
        raise ValueError("转换任务编号或类型不符")
    module = b.module(rec["module"])
    dwg = h.case_path(module, rec["drawing"])
    sources = pdf_sources(module, dwg, rec["report_run"])
    if sources != [Path(rec["source"])] or h.digest(sources[0]) != rec["source_sha256"]:
        raise ValueError("报告来源已变化，无法确认本次转换")
    dest = folder / (sources[0].stem + ".pdf")
    if (
        not dest.is_file()
        or dest.resolve() != dest
        or dest.stat().st_mtime < (folder / "started").stat().st_mtime - 2
    ):
        raise ValueError("未发现本次转换的可读 PDF")
    guard = signature(dest)
    time.sleep(1)
    item = validate_file(dest, module)
    if module == "SEDU":
        import noise_layout

        adjustment = noise_layout.prepare(sources[0])
        if adjustment != rec.get("layout_adjustment", {}):
            raise ValueError(noise_layout.ISSUE)
        if adjustment:
            rec["figure_check"] = noise_layout.check_pdf(dest)
    if signature(dest) != guard:
        raise ValueError("PDF 尚在写入，请稍后复查")
    proof = folder / "pdf-recheck.json"
    original = rec if rec.get("export_verified") else None
    if proof.exists():
        if proof.resolve() != proof:
            raise ValueError("复查记录路径异常")
        original = b.read(proof)
    if original and original["report"]["sha256"] != item["sha256"]:
        raise ValueError("PDF 内容已变化")
    verified = dict(
        rec,
        original_state=rec["state"],
        state="rechecked",
        dispatched=False,
        report=item,
        export_verified=True,
        checked=time.time(),
    )
    if not proof.exists():
        b.save(proof, verified)
    return verified


def snapshot(path, kinds):
    return {str(p): list(signature(p)) for p in candidates(path.parent, kinds) if p != path}


def collect_changed(rec, path, previous, current):
    changed = []
    for name, sig in current.items():
        if sig == rec["signatures"].get(name) or sig != previous.get(name):
            continue
        p = Path(name)
        if (
            p == path
            or p.resolve() != p
            or not p.is_relative_to(path.parent)
            or p.stat().st_mtime < rec["sent"] - 2
        ):
            continue
        item = inspect_file(p, rec["module"], path, rec["sent"])
        if (
            item["valid"]
            and item["fresh"]
            and item["sha256"] != rec["before"].get(name)
            and list(signature(p)) == sig
        ):
            changed.append(item)
    return changed


def mark_files(rec, changed):
    rec.update(
        state="files_captured" if changed else "no_new_artifact",
        changed=changed,
        native_verified=False,
        simulation_verified=False,
        ended=time.time(),
        note="变化文件仅为候选结果。需核对工况和报告内容；不会根据文件变化推断计算成功。",
    )


def recollect(run):
    """Read delayed outputs only, without sending another command."""
    if (b.BASE / "exports" / b.valid(run) / "pdf.json").is_file():
        return pdf_recheck(run)
    rec = status(run)
    if rec["state"] not in ("no_new_artifact", "blocked", "worker_interrupted", "files_captured") or not all(
        k in rec for k in ("signatures", "before", "sent")
    ):
        raise ValueError("仅可复查已派发且停止扫描的任务")
    path = h.case_path(rec["module"], rec["drawing"])
    before = snapshot(path, rec["kinds"])
    time.sleep(1)
    files = collect_changed(rec, path, before, snapshot(path, rec["kinds"]))
    return dict(
        run=run,
        state="rechecked",
        original_state=rec["state"],
        changed=files,
        drawing_unchanged=h.digest(path) == rec["drawing_sha256"],
        dispatched=False,
        native_verified=False,
        simulation_verified=False,
    )


def _run(run):
    file = ROOT / b.valid(run) / "artifacts.json"
    rec = status(run)
    if rec["state"] != "starting":
        raise ValueError("任务不能重复派发")
    m = rec["module"]
    try:
        path = h.case_path(m, rec["drawing"])
        if not rec["command"] or rec["command"] not in b.CAT[m]["actions"]:
            raise ValueError("命令不在当前白名单")
        rec["signatures"] = snapshot(path, rec["kinds"])
        rec["before"] = {
            str(p): h.digest(p) for p in map(Path, rec["signatures"]) if 0 < p.stat().st_size <= MAX_BYTES
        }
        if snapshot(path, rec["kinds"]) != rec["signatures"] or h.digest(path) != rec["drawing_sha256"]:
            raise ValueError("副本目录在派发前发生变化")
        doc = tasks.idle_document(rec["host"], m, path)
        rec.update(state="dispatching", sent=time.time())
        b.save(file, rec)
        # The synchronous COM call can consume most of the worker's wall clock.
        # Do not start a second full timeout once the command finally returns.
        end = time.monotonic() + rec["timeout_s"]
        doc.SendCommand(rec["command"] + "\n")
        rec.update(state="waiting_files")
        b.save(file, rec)
        previous = {}
        while time.monotonic() < end:
            time.sleep(1)
            if doc.GetVariable("CMDACTIVE"):
                continue
            if Path(doc.Application.ActiveDocument.FullName) != path:
                raise ValueError("已切换图纸，停止扫描")
            prompt = str(doc.GetVariable("LASTPROMPT"))
            if rec["command"] in prompt and re.search("未知命令|unknown command", prompt, re.I):
                raise ValueError("模块未识别菜单命令")
            if (m == "SEDU" and rec["command"] == "LJ_ZS_ZSJS"
                    and prompt.strip() == "未生成计算结果，可尝试简化模型或增加网格间距"):
                raise ValueError("斯维尔提示未生成计算结果，可尝试简化模型或增加网格间距。未重发。")
            now = snapshot(path, rec["kinds"])
            if now == previous:
                changed = collect_changed(rec, path, previous, now)
                if changed:
                    tasks.same_host(rec["host"], m)
                    mark_files(rec, changed)
                    break
            previous = now
        else:
            if doc.GetVariable("CMDACTIVE"):
                raise ValueError("CAD 命令未结束，保留现场，不重发")
            mark_files(rec, [])
    except Exception as exc:
        rec.update(state="blocked", reason=str(exc)[:240], ended=time.time())
    b.save(file, rec)


if __name__ == "__main__":
    op, run = sys.argv[1:]
    if op == "pdf":
        convert_pdf(run)
    elif op == "run":
        tasks.supervise(ROOT, run, "artifacts.json", __file__, status(run)["timeout_s"] + 30)
    elif op == "execute":
        _run(run)
