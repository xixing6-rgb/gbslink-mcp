"""Receipt-only ZIP reader. Uses only the Python standard library. No extraction or launching files."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import sys
from zipfile import ZipFile, ZIP_DEFLATED
import zlib

RELEASE = "GBSLink.local-delivery/1"
ARCHIVE = "GBSLink-results.zip"
PREFIX = "GBSLink-results/"
EXTRA = {"index.html", "manifest.json", "SHA256SUMS.txt"}
PAGE_LIMIT = 8_000_000
MAX_ITEMS = 256
MAX_BYTES = 512 * 1024**2
MAX_INPUTS = 32
SHA = re.compile("[a-f0-9]{64}")
MODULES = set("SUN DALI VENT BPV BECS BESI BECH CEEB ITES TERA PHES SEDU SPON".split())
ALLOWED = {
    "." + s
    for s in "doc docx xls xlsx pdf dwg dxf jpg jpeg bmp wmf svg png xml csv dat res db db3 yyfx zrswb out hrpsysbin spld esr nr beecres cpf rhs sysmap".split()
}


def ensure(ok, message):
    if not ok:
        raise ValueError(message)


def digest(stream):
    reader = hashlib.sha256()
    amount = 0
    while chunk := stream.read(1024 * 1024):
        amount += len(chunk)
        reader.update(chunk)
    return reader.hexdigest(), amount


def files_for(plan):
    ensure(plan["format"] == RELEASE and 0 < len(plan["entries"]) <= MAX_INPUTS, "成果包格式或数量异常")
    ensure(plan["simulation_verified"] is False, "归档不提供模拟认证")
    files = {}
    ids = set()
    for entry in plan["entries"]:
        ensure(re.fullmatch("[0-9a-f]{32}", entry["id"]) and entry["id"] not in ids, "任务编号无效或重复")
        ids.add(entry["id"])
        ensure(SHA.fullmatch(entry["receipt_sha256"]) and entry["files"], "缺少来源回执")
        ensure(entry["module"] in MODULES, "成果清单模块不符")
        for item in entry["files"]:
            name = item["file"]
            ensure(
                re.fullmatch(r"files/[0-9]{3}-[A-Z]{3,6}\.[a-z0-9]{2,12}", name)
                and name.startswith(f"files/{len(files) + 1:03d}-{entry['module']}.")
                and Path(name).suffix in ALLOWED
                and SHA.fullmatch(item["sha256"])
                and type(item["bytes"]) is int
                and 0 < item["bytes"] <= 250_000_000,
                "清单文件名、大小或摘要异常",
            )
            files[name] = item
    ensure(
        0 < len(files) <= MAX_ITEMS and sum(e["bytes"] for e in files.values()) <= MAX_BYTES,
        "成果包大小或文件数异常",
    )
    return files


def checksums(sums):
    return "".join(f"{checksum}  {name}\n" for name, checksum in sorted(sums.items())).encode("utf8")


def _inspect(archive, expected):
    if expected:
        ensure(SHA.fullmatch(expected), "需要 64 位小写 SHA-256")
    ensure(
        archive.suffix.lower() == ".zip"
        and archive.is_file()
        and 0 < archive.stat().st_size <= MAX_BYTES + 32_000_000,
        "请指定有效的 GBSLink 成果 ZIP",
    )
    with archive.open("rb") as raw:
        checksum, total = digest(raw)
        ensure(not expected or checksum == expected, "压缩包与指定 SHA-256 不符")
        raw.seek(0)
        with ZipFile(raw) as z:
            entries = z.infolist()
            ensure(3 < len(entries) <= MAX_ITEMS + 3, "文件数不符合成果包规范")
            names = {i.filename for i in entries}
            ensure(
                len(names) == len(entries) and all(PREFIX + n in names for n in EXTRA),
                "压缩包缺少必要文件或存在重名文件",
            )
            for item in entries:
                ensure(
                    item.filename == item.orig_filename
                    and item.compress_type == ZIP_DEFLATED
                    and (item.external_attr >> 16) & 0o170000 == 0o100000
                    and not item.flag_bits & 1,
                    "不支持加密、链接或非标准成员",
                )
            for name in EXTRA:
                ensure(0 < z.getinfo(PREFIX + name).file_size <= PAGE_LIMIT, "清单或主页大小异常")
            plan_bytes = z.read(PREFIX + "manifest.json")
            plan = json.loads(plan_bytes.decode("utf-8"))
            files = files_for(plan)
            ensure(names == {PREFIX + n for n in set(files) | EXTRA}, "归档含未登记文件或缺件")
            hashes = {}
            for info in entries:
                name = info.filename[len(PREFIX) :]
                if name in files:
                    ensure(info.file_size == files[name]["bytes"], "成员长度与清单不符")
                with z.open(info) as f:
                    code, amount = digest(f)
                ensure(amount == info.file_size, "成员长度不符")
                if name in files:
                    ensure(code == files[name]["sha256"], "成果内容与清单不符")
                hashes[name] = code
            table = hashes.pop("SHA256SUMS.txt")
            ensure(z.read(PREFIX + "SHA256SUMS.txt") == checksums(hashes), "文件校验表不匹配")
        raw.seek(0)
        ensure(digest(raw) == (checksum, total), "复核过程中 ZIP 发生改变")
    return dict(
        state="verified",
        verified=True,
        expected_digest_checked=bool(expected),
        zip_sha256=checksum,
        zip_bytes=total,
        files=len(files),
        receipts=len(plan["entries"]),
        plan_sha256=hashes["manifest.json"],
        checksums_sha256=table,
        simulation_verified=False,
        note="只核对文件一致性。不能据此确定来源可信、模拟正确或符合标准。",
    )


def verify_archive(path, expected=""):
    from zipfile import BadZipFile

    try:
        return _inspect(Path(path), expected)
    except (
        BadZipFile,
        RuntimeError,
        KeyError,
        TypeError,
        IndexError,
        OverflowError,
        OSError,
        zlib.error,
        EOFError,
    ) as e:
        raise ValueError("无法读取成果 ZIP，文件或清单不完整") from e


def main(args):
    if len(args) not in (1, 2) or not args[0]:
        print("请将 GBSLink 生成的成果 ZIP 拖到 06-verify.cmd。也可在文件名后附上预先保存的 SHA-256。")
        return 2
    try:
        result = verify_archive(*args)
    except ValueError as error:
        print("核对失败。", error)
        return 1
    print("核对通过。", result["receipts"], "项任务，", result["files"], "个成果文件。")
    print("SHA-256", result["zip_sha256"])
    if not result["expected_digest_checked"]:
        print("未提供外部摘要，仅核对包内一致性。")
    print(result["note"])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
