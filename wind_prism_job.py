"""Offscreen VENT jobs for a single site, wind direction and matched panel alternatives."""

from __future__ import annotations

import importlib.util
import os
import re
import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path
from tempfile import TemporaryDirectory

import psutil

import bridge as b
import light_model as lm
import vent_runtime as runtime
import wind_prism_fields as fields
import wind_prism_model as model
from verify_package import ensure
from wind_prism_grid import geometry, monitor, preflight, save
from wind_prism_inputs import inputs

PROGRAM = "porousSimpleFoam"
TIMEOUT = 8 * 3600
MESH = tuple("constant/polyMesh/" + name for name in ("points", "faces", "owner", "neighbour", "boundary"))
FINISHED = ("done", "diagnostic")


def job_dir(job):
    folder = b.JOBS / b.valid(job)
    ensure(folder.resolve() == folder and folder.is_dir(), "工程风场任务不存在或目录已重定向")
    return folder


def dictionaries(p):
    return inputs(b.BASE, p["wind_from"], p["speed_m_s"], p["iteration_cap"])


def write(path, raw):
    with path.open("xb") as f:
        f.write(raw)


def hashset(root, files):
    # files only contains paths built here, never arbitrary entries from receipts.
    digests = {}
    for rel in files:
        path = root / rel
        lm.plain(path, path.parent)
        ensure(0 < path.stat().st_size <= 400_000_000, "计算文件大小异常")
        digests[rel] = lm.digest(path)
    return digests


def fixed(root, p):
    expected = dictionaries(p)
    found = hashset(root, (*expected, *MESH))
    ensure(all(found[name] == lm.sha(raw) for name, raw in expected.items()), "求解输入与原始参数不符")
    return found


def require_grid():
    ensure(importlib.util.find_spec("scipy") is not None, "工程风场须先运行 02-solvers.cmd")


def submit(
    model_name,
    wind_from="W",
    speed_m_s=4,
    preset="screen",
    iteration_cap=1800,
    section_y_m=0,
    execute=False,
    expected_sha256="",
):
    p = model.settings(wind_from, speed_m_s, preset, iteration_cap, section_y_m)
    raw, plan = model.source(b.BASE / "models", model_name)
    sha = lm.sha(raw)
    ensure(type(execute) is bool, "execute 只能为布尔值")
    ensure(expected_sha256 == sha or (not execute and expected_sha256 == ""), "模型摘要与预览不一致")
    require_grid()
    dictionaries(p)
    meshes = preflight(lm.decode(raw), p)
    info = dict(
        **model.FLAGS,
        kind=model.ROLE,
        model=model_name,
        input_sha256=sha,
        parameters=p,
        plan=plan,
        meshes=meshes,
        note=model.NOTE,
    )
    if not execute:
        return dict(
            **info, preview=True, runtime_present=(runtime.places()[2] / (PROGRAM + ".exe")).is_file()
        )
    return start(info, raw, runtime.catalog()[2])


def read_state(job):
    folder = job_dir(job)
    info = lm.decode(lm.read_bytes(folder / "wind.json", folder, 1_000_000))
    ensure(
        isinstance(info, dict)
        and info.get("job") == job
        and info.get("kind") == model.ROLE
        and info.get("state") in ("queued", "running", "error", *FINISHED)
        and type(info.get("model")) is str
        and model.MODEL_NAME.fullmatch(info["model"])
        and all(type(info.get(k)) is type(v) and info.get(k) == v for k, v in model.FLAGS.items()),
        "任务并非独立工程风场",
    )
    return folder, info


def checked(folder, info):
    raw = lm.read_bytes(folder / "scene.json", folder, model.BYTES)
    cfg = lm.read_bytes(folder / "params.json", folder, 100000)
    ensure(
        lm.sha(raw) == info["input_sha256"] and lm.sha(cfg) == info["params_sha256"], "模型或求解参数已变更"
    )
    spec = lm.decode(raw)
    params = lm.decode(cfg)
    p = info["parameters"]
    ensure(
        model.settings(**p) == p
        and model.check_model(spec) == info["plan"]
        and params
        == {k: info[k] for k in ("kind", "input_sha256", "parameters", "runtime_sha256", "meshes")}
        and re.fullmatch("[0-9a-f]{64}", info["runtime_sha256"])
        and len(info["meshes"]) == len(spec["variants"]),
        "风场任务的模型、网格或参数与回执不符",
    )
    return spec


def case_path(folder, i):
    root = folder / f"v{i}"
    ensure(root.resolve() == root and root.is_dir(), "缺少工程风场计算目录")
    return root


def inspect_case(folder, info, spec, i, deep=False):
    root = case_path(folder, i)
    stamp = lm.read_bytes(folder / f"v{i}.json", folder, 100000)
    ensure(lm.sha(stamp) == info["checkpoints"][i], "已完成方案的回执已变更")
    rec = lm.decode(stamp)
    p = info["parameters"]
    step = rec["quality"]["step"]
    ensure(
        type(step) is int
        and 1 <= step <= p["iteration_cap"]
        and rec["index"] == i
        and rec["variant"] == spec["variants"][i]["name"]
        and rec["exit_code"] == 0
        and rec["runtime_sha256"] == info["runtime_sha256"]
        and all(rec["mesh"][k] == v for k, v in info["meshes"][i].items())
        and rec["inputs"] == fixed(root, p),
        "求解程序、网格或数值输入与回执不符",
    )
    if not deep:
        hashes = hashset(root, ["solver.log", *(f"{step}/{k}" for k in fields.DIM)])
        ensure(hashes == rec["outputs"], "中断后原始读数已变更")
        return rec, None
    q, sums, out = fields.read(root, step, rec["mesh"], p["speed_m_s"])
    ensure(sums == rec["outputs"] and q == rec["quality"], "原始风场、流量或残差与回执不符")
    payload = geometry(spec, i, p["preset"], p["wind_from"])
    ensure(monitor(payload, spec) == info["meshes"][i], "风场网格与原始模型不符")
    if not q["accepted"]:
        ensure(not rec["zones"], "未通过的场不得用于方案比较")
        return rec, dict(residuals=out["residuals"], continuity=out["continuity"])
    summary, small = fields.result_data(payload, spec, p, out)
    ensure(summary == rec["zones"], "分区统计与网格读数不符")
    return rec, small


def records(folder, info, spec, deep=False):
    n = info["completed"]
    ensure(
        type(n) is int and 0 <= n <= len(spec["variants"]) and n == len(info["checkpoints"]),
        "风场方案完成数不符",
    )
    rows = []
    details = []
    for i in range(n):
        rec, small = inspect_case(folder, info, spec, i, deep)
        rows.append(rec)
        details.append(small)
    return rows, details


def final_info(info, rows):
    return {
        **model.FLAGS,
        **{key: info[key] for key in ("job", "input_sha256", "params_sha256", "runtime_sha256")},
        "accepted": all(r["quality"]["accepted"] is True for r in rows),
        "cases": [{key: r[key] for key in ("variant", "quality", "zones", "seconds")} for r in rows],
        "checkpoints": info["checkpoints"],
    }


def review(folder, info, deep=True):
    spec = checked(folder, info)
    ensure(info["completed"] == len(spec["variants"]), "有工程风场方案未完成")
    raw = lm.read_bytes(folder / "result.json", folder, 1_000_000)
    ensure(lm.sha(raw) == info["result_sha256"], "风场结果摘要不一致")
    rows, details = records(folder, info, spec, deep)
    result = final_info(info, rows)
    ensure(
        result == lm.decode(raw) and (info["state"] == "done") == result["accepted"],
        "工程风场汇总与逐案校核不符",
    )
    return dict(info=info, model=spec, cases=rows, data=details, result=result)


def copy_records(folder, prev, rows):
    digests = []
    for i, row in enumerate(rows):
        old = case_path(prev, i)
        sub = folder / f"v{i}"
        sub.mkdir()
        # Each key set has already been compared to fixed filenames by inspect_case.
        for rel, digest in {**row["inputs"], **row["outputs"]}.items():
            f = sub / rel
            ensure(f.resolve() == f and sub in f.parents, "续算文件路径异常")
            f.parent.mkdir(exist_ok=True, parents=True)
            src = lm.plain(old / rel, (old / rel).parent)
            with src.open("rb") as a, f.open("xb") as w:
                shutil.copyfileobj(a, w, 1024 * 1024)
            ensure(lm.digest(f) == digest, "复制期间风场记录变化")
        b.save(folder / f"v{i}.json", row)
        digests.append(lm.digest(folder / f"v{i}.json"))
    return digests


def start(info, raw, identity, prev=None, rows=()):
    ensure(b.JOBS.resolve() == b.JOBS, "任务目录发生重定向")
    # Reserve space for all fields and a separate mesh per scenario, including resumed ones.
    needed = sum(g["cells"] * 600 for g in info["meshes"]) + 600_000_000
    ensure(shutil.disk_usage(b.JOBS).free > needed, "工程风场工作盘空间不足")
    job = uuid.uuid4().hex
    folder = b.JOBS / job
    folder.mkdir()
    info.update(
        job=job,
        runtime_sha256=identity,
        checkpoints=copy_records(folder, prev, rows),
        epoch=time.time(),
        completed=len(rows),
        state="queued",
    )
    write(folder / "scene.json", raw)
    b.save(
        folder / "params.json",
        {k: info[k] for k in ("kind", "input_sha256", "parameters", "runtime_sha256", "meshes")},
    )
    info["params_sha256"] = lm.digest(folder / "params.json")
    b.save(folder / "wind.json", info)
    try:
        with (folder / "runner.log").open("xb") as log:
            proc = subprocess.Popen(
                [sys.executable, "-X", "utf8", str(b.BASE / "wind_prism_job.py"), job],
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                cwd=folder,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
    except OSError:
        info.update(state="error", error="工程风场进程未启动")
        b.save(folder / "wind.json", info)
        raise
    for _ in range(110):
        state = read_state(job)[1]
        if state["state"] != "queued":
            return state
        if proc.poll() is not None:
            break
        time.sleep(0.05)
    return dict(info, state="worker_unconfirmed")


def solve(folder, info, spec, i, update):
    variant = spec["variants"][i]["name"]
    p = info["parameters"]
    start = time.monotonic()
    update(phase="mesh", variant=variant, case_index=i)
    payload = geometry(spec, i, p["preset"], p["wind_from"])
    ensure(monitor(payload, spec) == info["meshes"][i], "风场网格与原始模型不符")
    root = folder / f"v{i}"
    root.mkdir()
    meta = save(root / "constant/polyMesh", payload, p["wind_from"])
    for rel, raw in dictionaries(p).items():
        path = root / rel
        path.parent.mkdir(exist_ok=True, parents=True)
        write(path, raw)
    before = fixed(root, p)
    inv = runtime.catalog()
    ensure(inv[2] == info["runtime_sha256"], "求解器已变化，不能沿用旧读数")
    update(phase="solving", cells=meta["cells"])
    with TemporaryDirectory(prefix="gbswind-") as tmp:
        rt = Path(tmp)
        runtime.stage(rt, [PROGRAM], inv)
        env = runtime.environment(rt)
        env.update(calc_maa="0", cfmesh="0", _get_p="0")
        with (root / "solver.log").open("xb") as log:
            proc = subprocess.Popen(
                [str(rt / (PROGRAM + ".exe"))],
                env=env,
                cwd=root,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            try:
                update(solver_pid=proc.pid, solver_born=psutil.Process(proc.pid).create_time())
                code = proc.wait(timeout=TIMEOUT)
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
        ensure(code == 0, "VENT 随附求解器异常退出，请核对本地日志")
        ensure(
            all(
                lm.digest(rt / key) == sha
                for key, sha in inv[1].items()
                if key.endswith(".dll") or key == PROGRAM + ".exe"
            ),
            "计算期间运行库发生变更",
        )
    update(phase="readback", solver_pid=None, solver_born=None)
    ensure(before == fixed(root, p), "计算期间求解输入变动")
    dirs = [int(f.name) for f in root.iterdir() if re.fullmatch("[1-9][0-9]{0,3}", f.name)]
    ensure(len(dirs) == 1 and dirs[0] <= p["iteration_cap"], "未找到唯一的末步风场")
    q, outputs, result = fields.read(root, dirs[0], meta, p["speed_m_s"])
    ensure(q["solver_reported_convergence"] or dirs[0] == p["iteration_cap"], "求解提前退出")
    zones = fields.result_data(payload, spec, p, result)[0] if q["accepted"] else []
    return dict(
        index=i,
        variant=variant,
        mesh=meta,
        exit_code=code,
        inputs=before,
        outputs=outputs,
        quality=q,
        zones=zones,
        runtime_sha256=inv[2],
        seconds=round(time.monotonic() - start, 2),
    )


def run(job):
    folder, info = read_state(job)
    ensure(Path.cwd() == folder and info["state"] == "queued", "只允许在本次风场任务目录启动一次")
    write(folder / "started", b"1")
    start = time.monotonic()

    def update(**kw):
        info.update(**kw, updated=time.time(), seconds=round(time.monotonic() - start, 2))
        b.save(folder / "wind.json", info)

    try:
        update(state="running", phase="input_check", pid=os.getpid(), born=psutil.Process().create_time())
        spec = checked(folder, info)
        rows, _ = records(folder, info, spec, True)
        for i in range(len(rows), len(spec["variants"])):
            case = solve(folder, info, spec, i, update)
            rows.append(case)
            receipt = folder / f"v{i}.json"
            b.save(receipt, case)
            info["checkpoints"].append(lm.digest(receipt))
            update(phase="case_done", completed=i + 1, last_accepted=case["quality"]["accepted"])
        update(phase="verifying")
        final = final_info(info, rows)
        b.save(folder / "result.json", final)
        info["result_sha256"] = lm.digest(folder / "result.json")
        state = "done" if final["accepted"] else "diagnostic"
        review(folder, dict(info, state=state), deep=False)
        update(state=state, phase="verified" if final["accepted"] else "quality_hold")
    except Exception as exc:
        reason = (
            str(exc) if type(exc) is ValueError and not str(exc).isascii() else "计算中断，请保留本地日志"
        )
        update(state="error", error=reason[:180])
        raise


def alive(pid, born):
    if not pid:
        return False
    try:
        return abs(psutil.Process(pid).create_time() - born) < 0.01
    except psutil.NoSuchProcess:
        return False
    except psutil.AccessDenied:
        return True


def last_step(root):
    path = root / "solver.log"
    if path.resolve() != path or not path.is_file():
        return 0
    with path.open("rb") as f:
        f.seek(max(0, f.seek(0, 2) - 32768))
        raw = f.read(32768)
    matches = re.findall(rb"(?m)^Time = (\d{1,4})\s*$", raw)
    return int(matches[-1]) if matches else 0


def status(job, verify=True):
    folder, info = read_state(job)
    # The persisted count on resumed jobs is the initial queue length.
    # Calculate progress from checked-off variants, never from the solver's PID.
    if type(info.get("completed")) is int and isinstance(info.get("meshes"), list):
        info["remaining"] = len(info["meshes"]) - info["completed"]
    age = time.time() - info.get("updated", info["epoch"])
    if info["state"] == "queued" and age > 60:
        info["state"] = "worker_unconfirmed"
    if info["state"] == "running":
        if not alive(info["pid"], info["born"]):
            info["state"] = (
                "solver_unconfirmed"
                if alive(info.get("solver_pid"), info.get("solver_born"))
                else "worker_interrupted"
            )
            if info["state"] == "worker_interrupted":
                info["reason"] = "任务进程已退出。请先预览续算，保持新 MCP 会话直到复核结束。"
        elif age > TIMEOUT + 300:
            info["state"] = "timeout_unconfirmed"
        elif info["phase"] == "solving":
            info["iteration"] = last_step(case_path(folder, int(info["case_index"])))
    if info["state"] in FINISHED and verify:
        try:
            data = review(folder, info, deep=False)["result"]
            info.update(readback_verified=True, accepted=data["accepted"], cases=data["cases"])
        except (ValueError, KeyError, IndexError, AttributeError, OverflowError, OSError, TypeError):
            info.update(
                state="invalid_results",
                readback_verified=False,
                error="风场输入、网格、残差、原始场或分区回执未通过复核。",
            )
    return info


def resume(job_id, execute=False, expected_sha256=""):
    ensure(type(execute) is bool, "execute 只能为布尔值")
    info = status(job_id, verify=False)
    ensure(expected_sha256 == "" or expected_sha256 == info["input_sha256"], "模型摘要与预览不一致")
    folder = job_dir(job_id)
    ensure(
        info["state"] in ("worker_interrupted", "error", "worker_unconfirmed")
        and not alive(info.get("solver_pid"), info.get("solver_born"))
        and not alive(info.get("pid"), info.get("born"))
        and (info["state"] != "worker_unconfirmed" or not (folder / "started").exists()),
        "仅可续算已退出或明确出错的独立任务",
    )
    spec = checked(folder, info)
    require_grid()
    identity = runtime.catalog()[2]
    ensure(identity == info["runtime_sha256"], "求解器已变化，不能沿用旧读数")
    rows, _ = records(folder, info, spec, True)
    summary = dict(parent_job=job_id, reused=len(rows), remaining=len(spec["variants"]) - len(rows))
    if not execute:
        return dict(**model.FLAGS, preview=True, input_sha256=info["input_sha256"], **summary)
    raw = lm.read_bytes(folder / "scene.json", folder, model.BYTES)
    ensure(lm.sha(raw) == info["input_sha256"], "模型摘要与预览不一致")
    child = {
        k: info[k]
        for k in ("kind", "model", "input_sha256", "parameters", "plan", "meshes", "note", *model.FLAGS)
    }
    child.update(summary)
    return start(child, raw, identity, folder, rows)


if __name__ == "__main__":
    run(sys.argv[1])
