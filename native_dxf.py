"""Optional ZWCAD AC1024 copy from the active, previously verified GBSDXF work drawing."""

from __future__ import annotations

import collections
import json
import re
import subprocess
import sys
import time
import uuid
from pathlib import Path

import psutil

import bridge as b
import handoff as h
import light_model as lm
import native_tasks as tasks
from verify_package import ensure

MAX_DXF = 32 * 1024**2
NOTE = (
    "保留默认 DXF，另由同一 CAD 会话导出 AC1024 兼容副本。核对模型与块段、图层主要属性和 SWR_ 对象。"
    "版本、头段、部分表项和对象字典可能不同。未验证所有业务语义。"
)


def inspect(path):
    import ezdxf

    raw = lm.read_bytes(path, path.parent, MAX_DXF)
    normalized = raw.replace(b"\r\n", b"\n")
    parts = {}
    for name, value in re.findall(rb"(?ms)^ *0\nSECTION\n *2\n(\w+)\n(.*?)^ *0\nENDSEC\n", normalized):
        ensure(name not in parts, "DXF 段重复")
        parts[name] = value
    ensure({b"ENTITIES", b"BLOCKS", b"TABLES", b"HEADER", b"OBJECTS"} <= parts.keys(), "DXF 缺少必要段")
    props = re.findall(rb"(?ms)^ *0\n(SWR_[^\n]+)\n(.*?)(?=^ *0\n|\Z)", parts[b"OBJECTS"])
    d = ezdxf.readfile(path)
    n = len(d.modelspace())
    audit = d.audit()
    ensure(
        n and not audit.errors and not audit.fixes and len(d.modelspace()) == n,
        "DXF 独立读取发现错误或需要修复",
    )

    def signature(v):
        return lm.sha(json.dumps(v, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode())

    layers = sorted(
        (
            t.dxf.name,
            t.dxf.color,
            t.dxf.linetype,
            t.dxf.get("lineweight"),
            t.dxf.get("plot"),
            t.is_on(),
            t.is_frozen(),
            t.is_locked(),
        )
        for t in d.layers
    )
    props_hash = signature([(name.decode("ascii"), lm.sha(value)) for name, value in props])
    data = dict(
        modelspace=n,
        layer_count=len(layers),
        layer_sha256=signature(layers),
        entity_types=dict(sorted(collections.Counter(e.dxftype() for e in d.modelspace()).items())),
        entities_sha256=lm.sha(parts[b"ENTITIES"]),
        blocks_sha256=lm.sha(parts[b"BLOCKS"]),
        swr_objects=len(props),
        swr_sha256=props_hash,
        units=d.units,
    )
    sha = lm.sha(raw)
    ensure(sha == lm.digest(path), "DXF 读取期间文件发生变化")
    return d.dxfversion, sha, data


def source(job):
    path = b.BUS / (b.valid(job) + ".json")
    task = lm.decode(lm.read_bytes(path, b.BUS, 4_000_000))
    ensure(
        task.get("code") == "GBSDXF"
        and task.get("host_verified") is True
        and type(task.get("pid")) is int
        and type(task.get("started")) is int,
        "请指定由同一会话导出的 GBSDXF 任务号",
    )
    module = b.module(task["module"])
    dwg = h.case_path(module, task["dwg"])
    ack = lm.read_bytes(path.with_suffix(".ack"), b.BUS, 4096).decode("utf-8-sig").strip().split("\t")
    ensure(b.receipt_valid(ack, task) and ack[0] == "command_ended", "未确认原始 DXF 导出完成")
    dxf = dwg.with_name(f"{dwg.stem}.gbs-{job}.dxf")
    ensure(lm.plain(dxf, dwg.parent).stat().st_size <= MAX_DXF, "兼容校核支持不超过 32 MiB 的 DXF")
    basis = b.drawing_proof(job, "GBSDXF", dwg)
    version, sha, signature = inspect(dxf)
    ensure(
        version == "AC1027"
        and sha == basis["sha256"]
        and signature["modelspace"] == basis["source_entities"],
        "仅支持经核对的 AC1027 默认 DXF 副本",
    )
    preview = dict(
        module=module,
        job_id=job,
        drawing=str(dwg),
        drawing_sha256=lm.digest(dwg),
        source_sha256=sha,
        from_version=version,
        to_version="AC1024",
        original_cad_reopened=basis["cad_reopened"],
        signature=signature,
        simulation_verified=False,
        native_verified=False,
        note=NOTE,
    )
    return preview, task, dxf


def assert_session(pre, task):
    entries = [a for a in b.sessions() if a["id"] == task["id"]]
    ensure(
        len(entries) == 1
        and entries[0]["state"] == "ready"
        and entries[0]["host_verified"]
        and all(entries[0][k] == task[k] for k in ("pid", "module", "started", "dwg"))
        and task["dwg"] == pre["drawing"],
        "原始 DXF 的 CAD 会话已改变，请在当前副本重新导出",
    )
    host = tasks.pin(pre["module"], Path(pre["drawing"]))
    ensure(
        host["pid"] == task["pid"] and b._binding_matches(pre["module"], task["pid"], task["started"]),
        "原始 DXF 的宿主或启动时间不符",
    )
    return host


def payload(pre, task, run):
    return "\t".join(
        [
            "GBSDXF1",
            pre["module"],
            pre["job_id"],
            run,
            pre["source_sha256"],
            pre["drawing_sha256"],
            str(task["started"]),
        ]
    ).encode("ascii")


def directory(run):
    folder = b.BASE / "exports" / b.valid(run)
    ensure(folder.resolve() == folder and folder.is_dir(), "兼容副本目录异常")
    return folder


def read(run):
    folder = directory(run)
    rec = lm.decode(lm.read_bytes(folder / "dxf.json", folder, 128000))
    ensure(
        rec["run"] == run
        and rec["kind"] == "dxf_compat"
        and rec["state"] in ("dispatching", "blocked", "unconfirmed", "reopened_match", "export_failed"),
        "兼容导出回执异常",
    )
    return folder, rec


def check(folder, rec, pre, task):
    dest = folder / "compat.dxf"
    ensure(
        all(rec[k] == v for k, v in pre.items())
        and lm.read_bytes(folder / "claimed", folder, 512) == payload(pre, task, rec["run"]),
        "兼容导出与原工作图或原始 DXF 不匹配",
    )
    line = lm.read_bytes(folder / "reopen.txt", folder, 1024).decode("ascii").rstrip("\r\n").split("\t")
    count = str(pre["signature"]["modelspace"])
    ensure(
        len(line) == 9
        and line[:5] == ["OK", pre["job_id"], rec["run"], pre["source_sha256"], pre["drawing_sha256"]]
        and line[6:] == [count, count, "AC1024"],
        "未获得中望重读兼容副本的有效回执",
    )
    version, sha, signature = inspect(dest)
    ensure(
        version == "AC1024" and sha == line[5] and signature == pre["signature"],
        "兼容 DXF 的几何段、图层、对象或单位与原图不符",
    )
    return dict(
        state="reopened_match",
        export_verified=True,
        cad_reopened=True,
        reopened_entities=int(count),
        compatible_sha256=sha,
        independent_reader="ezdxf",
        file=str(dest),
    )


def status(run):
    folder, rec = read(run)
    if rec["state"] in ("export_failed", "blocked"):
        return rec
    if not (folder / "reopen.txt").exists() and rec["state"] != "reopened_match":
        return dict(
            rec,
            state="unconfirmed",
            export_verified=False,
            reason="未收到中望重读回执。请保留现场，未重发。",
        )
    try:
        pre, task, _ = source(rec["job_id"])
        proof = check(folder, rec, pre, task)
        if rec["state"] == "reopened_match":
            ensure(all(rec.get(k) == v for k, v in proof.items()), "兼容导出回执与文件不符")
            return rec
        rec.update(proof)
        rec.pop("reason", None)
        b.save(folder / "dxf.json", rec)
        return rec
    except (KeyError, ValueError, TypeError, OSError, IndexError, AttributeError):
        return {
            **{k: rec[k] for k in ("run", "module", "job_id")},
            "state": "export_failed",
            "export_verified": False,
            "reason": "原图、CAD 回执或兼容副本未通过复核，保留原件。",
        }


def dispatch(run):
    import cad_binding

    folder, rec = read(run)
    ensure(rec["state"] == "dispatching" and time.time() - rec["epoch"] < 60, "任务已处理或过期")
    pre, task, _ = source(rec["job_id"])
    ensure(all(rec[k] == v for k, v in pre.items()), "图纸或导出副本已变化")
    m = pre["module"]
    path = Path(pre["drawing"])
    host = assert_session(pre, task)
    dll = b.BASE / "native/GBSDxf2010.dll"
    lm.plain(dll, dll.parent)
    ensure('"' not in dll.as_posix() and not any(ord(c) < 32 for c in dll.as_posix()), "插件目录异常")

    def loaded():
        paths = [
            Path(o.path)
            for o in psutil.Process(host["pid"]).memory_maps()
            if Path(o.path).name.casefold() == dll.name.casefold()
        ]
        ensure(not any(p != dll for p in paths), "宿主中已有其他安装位置的兼容插件")
        return bool(paths)

    doc = tasks.idle_document(host, m, path)
    with cad_binding.bound(m, path, doc):
        if not loaded():
            doc.SendCommand('(command "_NETLOAD" "' + dll.as_posix() + '")\n')
            for _ in range(15):
                time.sleep(0.4)
                tasks.same_host(host, m)
                if loaded():
                    break
            ensure(loaded(), "未确认兼容插件加载，请保持原安全设置")
    ensure(assert_session(pre, task) == host, "宿主已变化")
    doc = tasks.idle_document(host, m, path)
    marker = b.BUS / f"dxf-{host['pid']}.req"
    command = payload(pre, task, run)
    with cad_binding.bound(m, path, doc):
        ensure(not marker.exists() and marker.resolve() == marker, "已有兼容导出请求，未重复提交")
        with marker.open("xb") as w:
            w.write(command)
        try:
            doc.SendCommand("GBSDXF2010\n")
            for _ in range(120):
                if (folder / "reopen.txt").is_file():
                    break
                time.sleep(0.2)
                tasks.same_host(host, m)
        finally:
            if marker.exists() and lm.read_bytes(marker, b.BUS, 512) == command:
                marker.unlink()
    tasks.idle_document(host, m, path)


def submit(job_id, execute=False, expected_sha256=""):
    pre, task, _ = source(job_id)
    ensure(type(execute) is bool, "execute 只能为布尔值")
    ensure(
        expected_sha256 == pre["source_sha256"] or (not execute and expected_sha256 == ""),
        "兼容导出须传预览返回的 source_sha256",
    )
    if not execute:
        return dict(**pre, state="preview", dispatched=False)
    with tasks.cad_lock(b.BASE / "studies"):
        try:
            assert_session(pre, task)
        except tasks.HostUnavailable as exc:
            return exc.result(pre)
        folder = b.BASE / "exports" / uuid.uuid4().hex
        ensure(folder.resolve() == folder, "兼容副本目录异常")
        folder.mkdir(parents=True)
        rec = dict(
            **pre,
            run=folder.name,
            kind="dxf_compat",
            state="dispatching",
            epoch=time.time(),
            export_verified=False,
        )
        b.save(folder / "dxf.json", rec)
        try:
            subprocess.run(
                [sys.executable, "-X", "utf8", str(b.BASE / "native_dxf.py"), "dispatch", rec["run"]],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                cwd=b.BASE,
                timeout=75,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            if not (folder / "reopen.txt").is_file():
                rec.update(state="unconfirmed", reason="未确认兼容导出，保留图纸和原记录，请查询任务。")
        except (OSError, subprocess.TimeoutExpired):
            rec.update(state="unconfirmed", reason="连接中断或超时。请保留现场，未重发。")
        if rec["state"] == "unconfirmed":
            b.save(folder / "dxf.json", rec)
        result = status(rec["run"])
        if result["state"] == "export_failed":
            b.save(folder / "dxf.json", dict(rec, state="export_failed", reason=result["reason"]))
        return result


def collect(owner, run, file):
    rec = owner.read(file)
    ensure(
        rec.get("kind") == "dxf_compat" and rec["run"] == run and rec["state"] == "reopened_match",
        "兼容导出尚未完成核验",
    )
    pre, task, dxf = source(rec["job_id"])
    folder = directory(run)
    proof = check(folder, rec, pre, task)
    ensure(all(rec.get(k) == v for k, v in proof.items()), "兼容导出回执与文件不符")
    for ext in (".json", ".ack", ".drawing"):
        owner.pin(b.BUS / (pre["job_id"] + ext))
    for name in ("claimed", "reopen.txt"):
        owner.pin(folder / name)
    owner.pin(Path(pre["drawing"]), pre["drawing_sha256"])
    owner.pin(dxf, pre["source_sha256"])
    n = proof["reopened_entities"]
    owner.start(
        run, pre["module"], "CAD 兼容副本", f"中望重读 {n} 个模型空间对象，ezdxf 复核。" + NOTE, file
    )
    owner.add(folder / "compat.dxf", proof["compatible_sha256"], "AC1024 兼容图纸", folder)


if __name__ == "__main__" and len(sys.argv) == 3 and sys.argv[1] == "dispatch":
    dispatch(sys.argv[2])
