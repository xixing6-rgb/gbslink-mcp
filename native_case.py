"""Freeze a self-contained DWG and explicitly named data companions into a new working directory."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from pathlib import Path, PureWindowsPath
from tempfile import TemporaryDirectory

import bridge as b
import handoff as h

INVALID = "仅支持同模块 cases 内的普通 DWG 及同目录的 IES、BUDLINK、CSV、TXT 数据文件"
LABEL = "副本代号需为 1 至 32 位英文字母、数字、下划线或短横线，以字母开头"
MISMATCH = "副本预览已变化或摘要不符，请重新预览"
EXISTS = "副本目录或同名目标已存在，不覆盖，请换用新代号"
ALLOWED = {".ies", ".budlink", ".csv", ".txt"}
LIMIT = 512 * 1024 * 1024


def check(ok, error=INVALID):
    if not ok:
        raise ValueError(error)


def basic_name(filename):
    p = PureWindowsPath(filename)
    return bool(
        filename
        and p.name == filename
        and not re.match(
            r"(?i)^(?:CON|PRN|AUX|NUL|CLOCK\$|CONIN\$|CONOUT\$|(?:COM|LPT)[1-9¹²³]) *(?:\.|$)", filename
        )
        and not re.search(r'[<>:"/\\|?*\x00-\x1f]', filename)
        and filename.rstrip(" .") == filename
    )


def fingerprint(path, root):
    check(path.resolve() == path and path.is_relative_to(root) and basic_name(path.name) and path.is_file())
    before = path.stat()
    check(0 < before.st_size <= LIMIT and before.st_nlink == 1)
    if path.suffix.lower() == ".dwg":
        with path.open("rb") as f:
            check(re.fullmatch(rb"AC10[0-9]{2}", f.read(6)))
    digest = h.digest(path)
    after = path.stat()
    check(
        path.resolve() == path
        and before.st_ino == after.st_ino
        and before.st_size == after.st_size
        and before.st_mtime_ns == after.st_mtime_ns,
        MISMATCH,
    )
    return {"name": path.name, "bytes": before.st_size, "sha256": digest}


def freeze(
    module, drawing, case_id, companions=None, preserve_name=False, execute=False, expected_plan_sha256=""
):
    m = b.module(module)
    check(
        isinstance(case_id, str)
        and re.fullmatch("[a-zA-Z][a-zA-Z0-9_-]{0,31}", case_id)
        and basic_name(case_id),
        LABEL,
    )
    check(type(execute) is bool and type(preserve_name) is bool)
    companions = [] if companions is None else companions
    check(
        isinstance(drawing, str) and bool(drawing.strip()) and len(drawing) <= 1300 and "\x00" not in drawing
    )
    root = b.CASES / m
    check(root.resolve() == root and not root.is_symlink())
    p = Path(drawing)
    check(".." not in p.parts)
    src = p if p.is_absolute() else root / p
    check(
        src.is_relative_to(root)
        and src.suffix.lower() == ".dwg"
        and all(basic_name(s) for s in src.relative_to(root).parts)
    )
    check(isinstance(companions, list) and len(companions) <= 16)
    files = [src]
    seen = set()
    for name in companions:
        check(
            isinstance(name, str)
            and basic_name(name)
            and Path(name).suffix.lower() in ALLOWED
            and name.casefold() not in seen
        )
        seen.add(name.casefold())
        files.append(src.parent / name)
    items = [fingerprint(f, root) for f in files]
    total = sum(s["bytes"] for s in items)
    check(total <= LIMIT)
    destination = root / "work" / case_id
    name = src.name if preserve_name else case_id + ".dwg"
    check(
        destination.resolve() == destination and not destination.exists() and not destination.is_symlink(),
        EXISTS,
    )
    check(
        len(str(destination / name)) <= 235 and all(len(str(destination / f.name)) <= 235 for f in files[1:])
    )
    intent = {
        "schema": "gbslink.case/1",
        "module": m,
        "case_id": case_id,
        "source": src.relative_to(root).as_posix(),
        "drawing": (destination / name).relative_to(root).as_posix(),
        "files": items,
        "bytes": total,
        "preserve_name": preserve_name,
    }
    digest = hashlib.sha256(json.dumps(intent, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    answer = dict(
        **intent,
        plan_sha256=digest,
        drawing_sha256=items[0]["sha256"],
        opened=False,
        note="仅复制磁盘版本和点名的同目录数据。外部参照、未保存编辑和计算目录不随图迁移。未启动中望。",
    )
    if not execute:
        return dict(**answer, state="preview")
    check(expected_plan_sha256 == digest, MISMATCH)
    work = destination.parent
    work.mkdir(exist_ok=True)
    check(work.resolve() == work)
    with TemporaryDirectory(dir=work) as temp:
        stage = Path(temp) / "case"
        stage.mkdir()
        for i, item in enumerate(items):
            src = files[i]
            dest = stage / (name if i == 0 else src.name)
            check(src.resolve() == src and dest.resolve() == dest)
            with src.open("rb") as source, dest.open("xb") as target:
                shutil.copyfileobj(source, target, 1024 * 1024)
            check(h.digest(dest) == item["sha256"] and dest.stat().st_size == item["bytes"], MISMATCH)
        check([fingerprint(p, root) for p in files] == items, MISMATCH)
        b.save(stage / "copy.json", answer)
        check(
            destination.resolve() == destination
            and not destination.exists()
            and not destination.is_symlink(),
            EXISTS,
        )
        stage.rename(destination)
    return dict(**answer, state="copied", receipt=(destination / "copy.json").relative_to(root).as_posix())
