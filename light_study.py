"""Job lifecycle for data-only model comparisons. No CAD commands or authentication."""

from __future__ import annotations

import os
import re
import subprocess
import sys
import time
import uuid
from pathlib import Path

import psutil

import bridge as b
import light_model as m
import light_radiance as r
from verify_package import ensure

ROOT = b.SUITE / "Dali2025/Rad"
MAX_AGE = 3 * 3600
ROLE = "offscreen_daylight_v1"


def write(path, content):
    with path.open("xb") as f:
        f.write(content)
    return m.sha(content)


def job_dir(job):
    d = b.JOBS / b.valid(job)
    ensure(d.resolve() == d and d.is_dir(), "工程采光任务不存在或目录已重定向")
    return d


def submit(model, latitude=36, target_pct=2, preset="study", execute=False, expected_sha256=""):
    params = m.settings(preset, latitude, target_pct)
    raw, summary = m.source(b.BASE / "models", model)
    sha = m.sha(raw)
    ensure(expected_sha256 == "" or expected_sha256 == sha, "模型摘要与预览不一致")
    info = {
        **m.FLAGS,
        "kind": ROLE,
        "model": model,
        "input_sha256": sha,
        "parameters": params,
        "plan": summary,
        "note": "斯维尔 DALI 附带 Radiance 独立复算。参考线由用户设定，点数占比仅指采样域。无原生报告或合规结论。",
    }
    ensure(type(execute) is bool, "execute 只能为布尔值")
    if not execute:
        return {**info, "preview": True, "runtime_present": all((ROOT / f).is_file() for f in r.FILES)}
    return start(info, raw, r.runtime(ROOT))


def checkpoint_files(i, outdoor):
    return {f"v{i}.rgb", *([f"v{i}_{season}.bin" for season, _ in r.SEASONS] if outdoor else [])}


def read_checkpoints(folder, info):
    checks = info.get("checkpoints", [])
    n = info.get("completed", 0)
    outdoor = bool(info["plan"]["outdoor"])
    names = list(info["plan"]["variant_triangles"])
    ensure(type(n) is int and 0 <= n <= len(names) and len(checks) == n, "中断任务缺少已完成方案的校验记录")
    records = []
    for i, expected in enumerate(checks):
        raw = m.read_bytes(folder / f"v{i}.json", folder, 300000)
        ensure(m.sha(raw) == expected, "已完成方案的回执已变更")
        item = m.decode(raw)
        ensure(
            item["variant"] == names[i]
            and item.get("open_rays") == 0
            and set(item["files"]) == checkpoint_files(i, outdoor)
            and isinstance(item["calls"], list),
            "已完成方案与原始计划不一致",
        )
        for file, digest in item["files"].items():
            ensure(m.sha(m.read_bytes(folder / file, folder, 1_000_000)) == digest, "中断后原始读数已变更")
        records.append(item)
    return records


def resume(job_id, execute=False, expected_sha256=""):
    ensure(type(execute) is bool, "execute 只能为布尔值")
    info = status(job_id, verify=False)
    ensure(expected_sha256 == "" or expected_sha256 == info["input_sha256"], "模型摘要与预览不一致")
    ensure(
        info["state"] in ("worker_interrupted", "worker_unconfirmed", "error"),
        "仅可续算已退出或明确出错的独立任务",
    )
    folder = job_dir(job_id)
    ensure(
        info["state"] != "worker_unconfirmed" or not (folder / "started").exists(),
        "后台已有启动标记，无法确认是否退出",
    )
    _, runtime = inputs(folder, info)
    ensure(runtime == r.runtime(ROOT), "求解器已变化，不能沿用旧读数")
    raw = m.read_bytes(folder / "scene.json", folder)
    ensure(m.sha(raw) == info["input_sha256"], "原模型快照已变化")
    records = read_checkpoints(folder, info)
    summary = {
        "parent_job": job_id,
        "reused": len(records),
        "remaining": len(info["plan"]["variant_triangles"]) - len(records),
    }
    if not execute:
        return {**m.FLAGS, **summary, "preview": True, "input_sha256": info["input_sha256"]}
    # A new folder is mandatory. Only paste byte-for-byte verified data, never replay command strings.
    child = {
        key: info[key] for key in ("kind", "model", "input_sha256", "parameters", "plan", "note", *m.FLAGS)
    }
    child.update(summary)
    return start(child, raw, runtime, folder, records)


def stage(folder, items, previous):
    checks = []
    for i, item in enumerate(items):
        for file, digest in item["files"].items():
            raw = m.read_bytes(previous / file, previous, 1_000_000)
            ensure(m.sha(raw) == digest, "复制期间读数变化")
            write(folder / file, raw)
        stamp = folder / f"v{i}.json"
        b.save(stamp, item)
        checks.append(m.digest(stamp))
    return checks


def start(info, raw, runtime, previous=None, records=()):
    params = info["parameters"]
    sha = info["input_sha256"]
    job = uuid.uuid4().hex
    folder = b.JOBS / job
    ensure(b.JOBS.resolve() == b.JOBS, "任务目录发生重定向")
    folder.mkdir()
    info.update(checkpoints=stage(folder, records, previous), completed=len(records))
    write(folder / "scene.json", raw)
    b.save(
        folder / "params.json", {"kind": ROLE, "input_sha256": sha, "parameters": params, "runtime": runtime}
    )
    info.update(
        job=job,
        epoch=time.time(),
        folder=str(folder),
        state="queued",
        params_sha256=m.digest(folder / "params.json"),
    )
    b.save(folder / "state.json", info)
    try:
        with (folder / "runner.log").open("xb") as log:
            proc = subprocess.Popen(
                [sys.executable, "-X", "utf8", str(b.BASE / "light_study.py"), job],
                cwd=folder,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            for _ in range(100):
                state = read_state(job)[1]
                if state["state"] != "queued":
                    return state
                if proc.poll() is not None:
                    raise OSError("worker exited before startup")
                time.sleep(0.05)
    except OSError:
        info.update(state="error", error="未能启动计算进程")
        b.save(folder / "state.json", info)
        raise
    return {**info, "state": "worker_unconfirmed"}


def read_state(job):
    folder = job_dir(job)
    info = m.decode(m.read_bytes(folder / "state.json", folder, 1_000_000))
    ensure(
        isinstance(info, dict)
        and info.get("kind") == ROLE
        and info.get("job") == job
        and info.get("state") in ("queued", "running", "done", "error")
        and isinstance(info.get("model"), str)
        and m.MODEL_NAME.fullmatch(info["model"])
        and all(type(info.get(k)) is type(v) and info.get(k) == v for k, v in m.FLAGS.items()),
        "任务并非独立采光试算",
    )
    return folder, info


def inputs(folder, info):
    data = m.read_bytes(folder / "scene.json", folder)
    meta = m.read_bytes(folder / "params.json", folder, 32000)
    ensure(
        m.sha(data) == info["input_sha256"] and m.sha(meta) == info["params_sha256"], "模型或求解参数已变更"
    )
    obj = m.decode(data)
    ensure(m.check_model(obj) == info["plan"], "方案或分区与预览不一致")
    params = m.decode(meta)
    p = info["parameters"]
    ensure(
        params
        == {"kind": ROLE, "input_sha256": info["input_sha256"], "parameters": p, "runtime": params["runtime"]}
        and m.settings(p["preset"], p["latitude"], p["target_pct"]) == p,
        "参数回执不一致",
    )
    return obj, params["runtime"]


def run(job):
    folder, info = read_state(job)
    ensure(folder == Path.cwd() and info["state"] == "queued", "仅能在新建任务目录运行一次")
    start = time.monotonic()

    def update(**kw):
        info.update(**kw, updated=time.time(), seconds=round(time.monotonic() - start, 2))
        b.save(folder / "state.json", info)

    try:
        with (folder / "started").open("xb") as f:
            f.write(b"1")
    except FileExistsError:
        raise ValueError("任务已启动，请查询状态") from None
    try:
        update(state="running", phase="input_check", pid=os.getpid(), born=psutil.Process().create_time())
        d, runtime = inputs(folder, info)
        params = info["parameters"]
        summary = info["plan"]
        engine = r.Engine(ROOT, folder, runtime)
        indoor = [p for z in d["zones"] for p in z["points"]]
        out = [p for z in d["outdoor"] for p in z["points"]]
        records = read_checkpoints(folder, info)
        for ck in records:
            engine.calls.extend(ck["calls"])
        for i, variant in enumerate(d["variants"]):
            if i < len(records):
                continue
            call_offset = len(engine.calls)
            t = time.monotonic()
            update(phase="geometry", variant=variant["name"])
            count = len(d["base"]["triangles"]) + len(variant["mesh"]["triangles"])
            source, octree = engine.compile(d, i)
            update(phase="first_hits")
            hits = engine.check_rooms(indoor, count)
            ensure(
                not any(hits),
                "室内测点直接见天，请检查开门、窗洞、墙顶拼缝或点位。首个可疑测点序号 "
                + str(next((u + 1 for u, h in enumerate(hits) if h), 0)),
            )
            update(phase="overcast")
            rgb = engine.trace(indoor, summary["reference_z_m"], params)
            refs, vals = r.parse_rgb(rgb, len(indoor))
            files = {f"v{i}.rgb": write(folder / f"v{i}.rgb", rgb)}
            if out:
                for season, dec in r.SEASONS:
                    update(phase=season)
                    flags = engine.sunlight(out, count, params["latitude"], dec)
                    name = f"v{i}_{season}.bin"
                    files[name] = write(folder / name, flags)
            octfile = m.plain(folder / "view.oct", folder)
            ensure(m.digest(octfile) == octree and r.runtime(ROOT) == runtime, "中间场景或求解器发生变化")
            octfile.unlink()
            item = {
                "variant": variant["name"],
                "scene_sha256": source,
                "oct_sha256": octree,
                "references": refs,
                "geometry_rays": len(hits) * r.DIAGNOSTIC,
                "open_rays": sum(hits),
                "files": files,
                "calls": engine.calls[call_offset:],
                "seconds": round(time.monotonic() - t, 2),
            }
            records.append(item)
            b.save(folder / f"v{i}.json", item)
            info["checkpoints"].append(m.digest(folder / f"v{i}.json"))
            update(phase="case_done", completed=i + 1)
        update(phase="readback")
        result = {
            **m.FLAGS,
            "job": job,
            "input_sha256": info["input_sha256"],
            "params_sha256": info["params_sha256"],
            "runtime": runtime,
            "version": engine.version,
            "sky": engine.sky,
            "calls": engine.calls,
            "cases": records,
        }
        b.save(folder / "result.json", result)
        info["result_sha256"] = m.digest(folder / "result.json")
        summary, _ = review(folder, info)
        update(state="done", phase="verified", totals=summary)
    except Exception as exc:
        update(state="error", error=str(exc)[:300])
        raise


def stats(d, i, refs, values, solar, target):
    groups = []
    offset = 0
    divider = sum(refs) / 2
    for z in d["zones"]:
        n = len(z["points"])
        a = [v * 100 / divider for v in values[offset : offset + n]]
        groups.append({"name": z["name"], **m.results_of(a, target)})
        offset += n
    out = []
    offset = 0
    for z in d["outdoor"]:
        n = len(z["points"])
        q = {"name": z["name"], "n": n}
        for key, bits in solar.items():
            q[key + "_mean_h"] = bits[offset * r.STEPS : (offset + n) * r.STEPS].count(b"1") / (n * 6)
        out.append(q)
        offset += n
    return {"variant": d["variants"][i]["name"], "zones": groups, "outdoor": out, "references": refs}


def review(folder, info):
    # Rebuild statistics from raw readings. Never trust summary values for charting.
    obj, runtime = inputs(folder, info)
    payload = m.read_bytes(folder / "result.json", folder, 2_000_000)
    ensure(m.sha(payload) == info["result_sha256"], "结果回执摘要不一致")
    result = m.decode(payload)
    ensure(
        result["runtime"] == runtime
        and set(runtime) == set(r.FILES)
        and all(isinstance(v, str) and re.fullmatch("[0-9a-f]{64}", v) for v in runtime.values())
        and all(result.get(k) == info[k] for k in ("job", "input_sha256", "params_sha256", *m.FLAGS))
        and len(result["cases"]) == len(obj["variants"]),
        "结果来源或方案数不符",
    )
    if "checkpoints" in info:
        ensure(read_checkpoints(folder, info) == result["cases"], "逐案回执与最终结果不符")
    params = info["parameters"]
    plan = info["plan"]
    r.check_trace(obj, result, params, plan["reference_z_m"])
    n = sum(plan["zones"].values())
    no = sum(plan["outdoor"].values())
    summary = []
    data = []
    for i, item in enumerate(result["cases"]):
        ensure(
            item["variant"] == obj["variants"][i]["name"]
            and item["open_rays"] == 0
            and item["geometry_rays"] == n * r.DIAGNOSTIC,
            "方案名或室内几何检查不一致",
        )
        files = dict(item["files"])

        def read(name):
            raw = m.read_bytes(folder / name, folder, 1_000_000)
            ensure(m.sha(raw) == files.pop(name, None), "原始计算读数摘要不符")
            return raw

        refs, values = r.parse_rgb(read(f"v{i}.rgb"), n)
        ensure(refs == item["references"], "室外参照值与记录不符")
        solar = {}
        if no:
            for key, dec in r.SEASONS:
                raw = read(f"v{i}_{key}.bin")
                ensure(len(raw) == no * r.STEPS and not raw.strip(b"01"), "室外光线标记数量或取值异常")
                for u, v in enumerate(r.sun_vectors(params["latitude"], dec)):
                    ensure(v[2] > 1e-8 or b"1" not in raw[u :: r.STEPS], "太阳在地平线下却有照射记录")
                solar[key] = raw
        ensure(not files, "多余的计算文件")
        summary.append(stats(obj, i, refs, values, solar, params["target_pct"]))
        data.append({"readings": values, "refs": refs, "solar": solar})
    ensure(summary == info.get("totals", summary), "报告统计与原始读数不符")
    return summary, {"model": obj, "result": result, "data": data}


def status(job, verify=True):
    folder, info = read_state(job)
    variants = info.get("plan", {}).get("variant_triangles")
    if type(info.get("completed")) is int and isinstance(variants, dict):
        info["remaining"] = len(variants) - info["completed"]
    age = time.time() - info.get("updated", info["epoch"])
    if info["state"] == "queued" and age > 60:
        info["state"] = "worker_unconfirmed"
    if info["state"] == "running":
        try:
            missing = abs(psutil.Process(info["pid"]).create_time() - info["born"]) > 0.01
        except psutil.NoSuchProcess:
            missing = True
        except psutil.AccessDenied:
            missing = False
        if missing:
            info.update(
                state="worker_interrupted",
                reason="任务进程已退出。请保留原始记录，运行期间保持 MCP 会话连接。",
            )
        elif age > MAX_AGE:
            info["state"] = "timeout_unconfirmed"
    if info["state"] == "done" and verify:
        try:
            info["totals"], _ = review(folder, info)
            info["readback_verified"] = True
        except (KeyError, TypeError, ValueError, OSError, IndexError, OverflowError, AttributeError):
            info.pop("totals", None)
            info.update(
                state="invalid_results",
                readback_verified=False,
                error="原模型、原始读数或任务回执未通过复核。请保留现场。",
            )
    return info


if __name__ == "__main__":
    run(sys.argv[1])
