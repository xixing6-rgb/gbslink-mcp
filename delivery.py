"""Build a local, portable, checksum-verified set of explicitly selected receipts."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import shutil
from tempfile import TemporaryDirectory
import uuid
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED, BadZipFile

import bridge as b
import handoff as h
import delivery_view as view
from delivery_sources import collect, safe_file
from verify_package import (
    ARCHIVE,
    EXTRA,
    RELEASE,
    MAX_BYTES,
    PAGE_LIMIT,
    PREFIX,
    SHA,
    ensure,
    files_for,
    checksums,
    verify_archive,
)


def encode(obj):
    return (json.dumps(obj, ensure_ascii=False, sort_keys=True, allow_nan=False, indent=2) + "\n").encode(
        "utf-8"
    )


def parse(file, root):
    safe_file(file, root)
    ensure(0 < file.stat().st_size <= PAGE_LIMIT, "验收记录大小异常")
    return json.loads(file.read_text(encoding="utf-8"))


def write_zip(target, folder, members):
    with ZipFile(target, "x", compression=ZIP_DEFLATED, compresslevel=6) as archive:
        for name in sorted(members):
            src = safe_file(folder / name, folder)
            # Stable, platform-independent member names, permissions and timestamps.
            entry = ZipInfo(PREFIX + name, date_time=(1980, 1, 1, 0, 0, 0))
            entry.compress_type = ZIP_DEFLATED
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            with src.open("rb") as reader, archive.open(entry, "w") as writer:
                shutil.copyfileobj(reader, writer, 1024 * 1024)


def verify(folder, run, expected_sha256=""):
    """Do not trust paths from a receipt. Never extract a supplied archive or launch its contents."""
    b.valid(run)
    ensure(folder.parent.resolve() == folder.parent and folder.resolve() == folder, "成果目录异常")
    proof = parse(folder / "delivery.json", folder)
    ensure(isinstance(proof, dict) and proof.get("simulation_verified") is False, "归档回执内容异常")
    ensure(
        proof["run"] == run and proof["format"] == RELEASE and proof["state"] == "created", "成果记录不匹配"
    )
    base = folder / "GBSLink-results"
    manifest = base / "manifest.json"
    plan = parse(manifest, base)
    ensure(h.digest(manifest) == proof["plan_sha256"], "成果清单已改变")
    files = files_for(plan)
    ensure(view.summary(plan["entries"]) == proof["counts"], "文件计数不符")
    names = set(files) | EXTRA
    found = set()
    for parent in (base, base / "files"):
        ensure(parent.resolve() == parent and parent.is_dir(), "成果子目录异常")
        for p in parent.iterdir():
            if p == base / "files":
                continue
            ensure(p.is_file() and p.resolve() == p, "出现未收录的子目录或链接")
            found.add(p.relative_to(base).as_posix())
    ensure(found == names, "目录缺少文件或存在额外文件")
    hashes = {}
    for name in sorted(names - {"SHA256SUMS.txt"}):
        p = safe_file(base / name, base)
        has_file = name in files
        ensure(
            p.stat().st_size == files[name]["bytes"] if has_file else 0 < p.stat().st_size <= PAGE_LIMIT,
            "本地文件大小不符",
        )
        hashes[name] = h.digest(p)
        if has_file:
            ensure(hashes[name] == files[name]["sha256"], "本地成果内容不符")
    check_file = safe_file(base / "SHA256SUMS.txt", base)
    ensure(
        check_file.stat().st_size <= PAGE_LIMIT and check_file.read_bytes() == checksums(hashes),
        "校验表与本地文件不一致",
    )
    hashes["SHA256SUMS.txt"] = h.digest(check_file)
    ensure(hashes["SHA256SUMS.txt"] == proof["checksums_sha256"], "校验表发生变化")
    archive = safe_file(folder / ARCHIVE, folder)
    ensure(0 < archive.stat().st_size == proof["zip_bytes"] <= MAX_BYTES + 32_000_000, "压缩包大小不符")
    archive_proof = verify_archive(archive, expected_sha256)
    for key in ("zip_sha256", "zip_bytes", "checksums_sha256", "plan_sha256"):
        ensure(archive_proof[key] == proof[key], "压缩包与本机归档回执不符")
    return proof


def result(folder, proof, expected=False):
    return dict(
        proof,
        verified=True,
        expected_digest_checked=expected,
        archive=str(folder / ARCHIVE),
        index=str(folder / "GBSLink-results" / "index.html"),
        manifest=str(folder / "GBSLink-results" / "manifest.json"),
        note="已核对本地目录、校验表和 ZIP 逐项内容。仅验证归档一致性，不判断模拟结果、工程达标或作者身份。",
    )


def check(run="", expected_sha256="", received_zip=""):
    ensure(bool(run) != bool(received_zip), "请提供本机归档 run 或 incoming 中的 ZIP 文件名，两者选一")
    if received_zip:
        ensure(
            re.fullmatch(r'[^\\/<>:"|?*\x00-\x1f]{1,180}\.[zZ][iI][pP]', received_zip)
            and not received_zip.startswith((".", " ")),
            "仅支持 incoming 目录下的 ZIP 文件名",
        )
        root = b.BASE / "incoming"
        path = root / received_zip
        try:
            safe_file(path, root)
            return verify_archive(path, expected_sha256)
        except ValueError as e:
            return dict(
                state="verification_failed", verified=False, simulation_verified=False, reason=str(e)[:160]
            )
    b.valid(run)
    if expected_sha256:
        ensure(SHA.fullmatch(expected_sha256), "需要 64 位小写 SHA-256")
    folder = b.BASE / "exports" / run
    try:
        proof = verify(folder, run, expected_sha256)
        return result(folder, proof, bool(expected_sha256))
    except (OSError, ValueError, KeyError, TypeError, IndexError, BadZipFile, RuntimeError) as e:
        return dict(
            state="verification_failed",
            run=run,
            verified=False,
            simulation_verified=False,
            reason=str(e)[:160]
            if isinstance(e, ValueError)
            else "归档不完整或回执格式不符，请保留原包检查。",
        )


def create(runs, title="本机成果核对", execute=False, expected_plan_sha256="", include_table_text=False):
    title = h.clean(title)
    ensure(
        len(title) <= 58 and not re.search(r"(?:[a-zA-Z]:[\\/]|[\\/]{2}|1[3-9][0-9]{9})", title),
        "标题请控制在 58 字内，勿填写路径、账号或电话",
    )
    ensure(not expected_plan_sha256 or SHA.fullmatch(expected_plan_sha256), "预览摘要应为 64 位小写 SHA-256")
    ensure(type(include_table_text) is bool, "include_table_text 需为布尔值")
    gathered = collect(runs, include_table_text=include_table_text)
    plan = dict(
        format=RELEASE,
        title=title,
        entries=gathered.entries,
        simulation_verified=False,
        scope="仅归档所选成果。不同图纸、项目和工况需分别复核。原件内可能含工程信息。",
    )
    if include_table_text:
        ensure(gathered.inline_tables, "展示表格原文需要选取 native_report_tables 的导出编号")
        plan["include_table_text"] = True
    files = files_for(plan)
    counts = view.summary(plan["entries"])
    raw = encode(plan)
    digest = hashlib.sha256(raw).hexdigest()
    ensure(
        not expected_plan_sha256 or expected_plan_sha256 == digest, "来源、标题或选择顺序已变化，请重新预览"
    )
    if not execute:
        return dict(
            state="preview",
            dispatched=False,
            plan_sha256=digest,
            counts=counts,
            simulation_verified=False,
            items=[
                dict(
                    id=e["id"],
                    module=e["module"],
                    category=e["category"],
                    detail=e["detail"],
                    files=[v["label"] + " " + Path(v["file"]).suffix[1:].upper() for v in e["files"]],
                )
                for e in plan["entries"]
            ],
            include_table_text=include_table_text,
            note=("离线首页会显示选中的表格原文，可能含项目资料。" if include_table_text else "") +
                 "尚未生成成果包。按相同顺序提交，execute=true 并带上 expected_plan_sha256 可核对选择。原件可能包含工程信息，默认仅在本机保存。",
        )
    root = b.BASE / "exports"
    ensure(root.resolve() == root, "归档路径异常")
    root.mkdir(exist_ok=True)
    run = uuid.uuid4().hex
    final = root / run
    with TemporaryDirectory(dir=root, prefix=".delivery-") as scratch:
        tmp = Path(scratch) / run
        base = tmp / "GBSLink-results"
        (base / "files").mkdir(parents=True)
        ensure(
            base.resolve() == base and final.resolve() == final and not final.exists(), "最终目录异常或已存在"
        )
        sums = {}
        for item in gathered.items:
            key = item.metadata["file"]
            target = base / key
            ensure(target.resolve() == target and not target.exists(), "重复的输出路径")
            safe_file(item.path, b.BASE)
            with item.path.open("rb") as stream, target.open("xb") as dest:
                left = item.metadata["bytes"]
                while left:
                    data = stream.read(min(1024 * 1024, left))
                    ensure(data, "源文件在复制时缩短")
                    dest.write(data)
                    left -= len(data)
                ensure(not stream.read(1), "源文件在复制时增大")
            sums[key] = h.digest(target)
            ensure(sums[key] == files[key]["sha256"], "复制过程中源文件有变动")
        (base / "manifest.json").write_bytes(raw)
        sums["manifest.json"] = digest
        page = view.render(plan, gathered.inline_tables).encode("utf8")
        ensure(len(page) <= PAGE_LIMIT, "离线目录过大，请分批导出")
        (base / "index.html").write_bytes(page)
        sums["index.html"] = h.digest(base / "index.html")
        (base / "SHA256SUMS.txt").write_bytes(checksums(sums))
        archive = tmp / ARCHIVE
        write_zip(archive, base, set(files) | EXTRA)
        receipt = dict(
            format=RELEASE,
            state="created",
            run=run,
            plan_sha256=digest,
            counts=counts,
            zip_sha256=h.digest(archive),
            zip_bytes=archive.stat().st_size,
            checksums_sha256=h.digest(base / "SHA256SUMS.txt"),
            simulation_verified=False,
        )
        (tmp / "delivery.json").write_bytes(encode(receipt))
        verify(tmp, run, receipt["zip_sha256"])
        gathered.recheck()
        ensure(tmp.resolve() == tmp and final.resolve() == final and not final.exists(), "发布目录已改变")
        tmp.rename(final)
    return result(final, receipt)
