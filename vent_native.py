"""Validate and replay local VENT 2025 cases created by the parameter adapter."""

import configparser
import math
import re
import time
from pathlib import Path

import bridge as b
import handoff as h


def manifest(src):
    files = {}
    for key in ("0", "constant", "system"):
        root = src / key
        if root.resolve() != root or not root.is_dir():
            raise ValueError("缺少本地求解输入")
        for p in root.rglob("*"):
            if p.resolve() != p:
                raise ValueError("不支持链接")
            if not p.is_file():
                continue  # directories
            rel = p.relative_to(src).as_posix()
            if rel.startswith("constant/polyMesh/") and p.name != "boundary":
                continue
            if p.suffix.lower() in {".exe", ".dll", ".bat", ".cmd", ".ps1", ".com"}:
                raise ValueError("拒绝外部脚本或程序")
            files[rel] = h.digest(p)
    return files


KEYS = {
    "arc_m": ("网格划分", "分弧精度"),
    "min_m": ("网格划分", "最小网格尺寸"),
    "max_m": ("网格划分", "最大网格尺寸"),
    "surface_m": ("网格划分", "建筑表面细分层厚度"),
    "far_m": ("普通地面", "地面网格尺寸"),
    "near_m": ("行人区地面", "近场网格尺寸"),
    "offset_m": ("行人区地面", "近场偏移距离"),
    "height_m": ("普通地面", "地面范围高度"),
    "roughness_exponent": ("风", "地面粗糙度"),
    "iterations": ("求解", "迭代次数"),
}


def folders(path):
    parent = path.parent / "ov_cases" / path.stem
    if parent.resolve() != parent:
        raise ValueError("算例路径异常")
    return {p for p in parent.glob("*") if p.is_dir() and p.resolve() == p}


def check(folder, values):
    p = folder / "paras.fcmn.ini"
    if p.resolve() != p or p.stat().st_size > 100000:
        raise ValueError("参数文件异常")
    config = configparser.ConfigParser(interpolation=None)
    config.read_string(p.read_bytes().decode("gb18030"))
    actual = {k: config.get(*KEYS[k]) for k in values}
    matched = all(float(v) == float(actual[k]) for k, v in values.items())
    return dict(
        case=folder.name,
        ini_sha256=h.digest(p),
        actual=actual,
        matched=matched,
        season=config.get("风", "季节"),
        speed=config.get("风", "风速"),
        direction=config.get("风", "风向"),
    )


def collect(path, prior, result):
    result.update(state="submitted_unverified", run=Path(result["record"]).parent.name)
    last = None
    stable = 0
    for _ in range(30):
        current = sorted(folders(path) - prior)
        stable = stable + 1 if current == last else 0
        if current and stable >= 4:
            try:
                cases = [check(p, result["values"]) for p in current]
                snapshots = {p.name: manifest(p) for p in current}
                if all(x["matched"] for x in cases):
                    result.update(
                        state="inputs_verified", cases=cases, inputs=snapshots, inputs_verified=True
                    )
                else:
                    result.update(state="input_mismatch", cases=cases)
                return
            except (OSError, UnicodeError, ValueError, configparser.Error):
                pass
        last = current
        time.sleep(0.5)


def field(path, width):
    if path.resolve() != path:
        raise ValueError("场文件路径异常")
    with path.open(encoding="ascii") as f:
        for _ in range(100):
            if re.match(r"^\s*internalField\s+nonuniform\b", f.readline()):
                break
        else:
            raise ValueError("缺少非均匀场")
        n = int(f.readline())
        if not 0 < n <= 10_000_000 or f.readline().strip() != "(":
            raise ValueError("场长度异常")
        lo = math.inf
        hi = -math.inf
        for _ in range(n):
            row = f.readline().strip().strip("()").split()
            if len(row) != width:
                raise ValueError("场数据不完整")
            v = list(map(float, row))
            x = math.hypot(*v) if width == 3 else v[0]
            if not math.isfinite(x):
                raise ValueError("场数据非有限数")
            lo, hi = min(lo, x), max(hi, x)
        if f.readline().strip() != ")":
            raise ValueError("场文件尚未写完")
    return dict(count=n, minimum=lo, maximum=hi, sha256=h.digest(path))


def inspect(folder):
    mesh = folder / "constant/polyMesh"
    if not all(
        (mesh / k).resolve() == mesh / k and (mesh / k).is_file() and (mesh / k).stat().st_size > 0
        for k in ("faces", "points", "owner", "neighbour")
    ):
        return dict(state="no_mesh")
    epochs = sorted(
        (int(p.name), p) for p in folder.iterdir() if p.is_dir() and re.fullmatch("[1-9][0-9]{0,7}", p.name)
    )
    if not epochs:
        return dict(state="no_fields")
    t, d = epochs[-1]
    try:
        u = field(d / "U", 3)
        p = field(d / "p", 1)
        if u["count"] != p["count"]:
            raise ValueError("速度和压力场长度不一致")
    except (OSError, ValueError) as e:
        return dict(state="incomplete_fields", reason=str(e))
    return dict(state="fields_read", iteration=t, velocity=u, pressure=p)


def queue_state(d):
    p = d / "log.txt.StaInfo"
    if p.resolve() != p or not p.is_file() or p.stat().st_size > 50000:
        return {}
    config = configparser.ConfigParser(interpolation=None)
    try:
        config.read_string(p.read_bytes().decode("gb18030"))
        sec = config["统计信息"]
        return dict(
            queue_ended=sec.get("已经结束") == "1",
            queue_cells=sec.getint("网格数"),
            queue_converged=sec.get("已经收敛") == "1",
        )
    except (OSError, KeyError, ValueError, configparser.Error):
        return {}


def status(run):
    record = b.BASE / "studies" / b.valid(run) / "parameters.json"
    if record.resolve() != record or not record.is_file():
        raise ValueError("室外风场记录不存在或路径异常")
    r = b.read(record)
    if r.get("state") != "inputs_verified" or r["module"] != "VENT" or r["command"] != "LJ_V_SWFC":
        raise ValueError("仅支持已核验输入的室外风场记录")
    if r.get("run", run) != run:
        raise ValueError("风场记录编号与目录不一致")
    path = h.case_path("VENT", r["drawing"])
    items = []
    for c in r["cases"]:
        if not re.fullmatch(r"[0-9]{10}[ASW]", c["case"]):
            raise ValueError("工况编号异常")
        d = path.parent / "ov_cases" / path.stem / c["case"]
        if d not in folders(path) or check(d, r["values"]) != c:
            raise ValueError("输入已改变或丢失")
        items.append({**c, **queue_state(d), **inspect(d)})
    return dict(
        cases=items, run=run, native_verified=False, note="只核对原生输入和场文件，不推断收敛或报告合格。"
    )


def recovery_path(run, case, iteration_cap=0):
    if not re.fullmatch(r"[0-9]{10}[ASW]", case):
        raise ValueError("算例编号错误")
    if type(iteration_cap) is not int or not 0 <= iteration_cap <= 2000:
        raise ValueError("对照迭代上限必须是 1 至 2000 的整数，0 表示原设")
    tag = f"-limit-{iteration_cap}" if iteration_cap else ""
    target = b.BASE / "studies" / b.valid(run) / ("retry-" + case + tag)
    if target.resolve() != target:
        raise ValueError("复跑目录异常")
    base = target
    for attempt in range(1, 10):
        candidate = base.with_name(base.name + f"-resume-{attempt}")
        if candidate.resolve() != candidate:
            raise ValueError("复跑目录异常")
        if not candidate.exists():
            break
        if not target.is_dir() or not candidate.is_dir():
            raise ValueError("复跑目录异常")
        target = candidate
    return target


def change_cap(raw, current, requested):
    """Change only the fixed integer endTime token for a fresh, steady, zero-start comparison."""
    if (
        type(current) is not int
        or type(requested) is not int
        or not 0 < current < requested <= 2000
        or not 0 < len(raw) < 256000
    ):
        raise ValueError("新上限应高于原迭代步数，最大 2000 步")

    def token(key):
        matches = list(re.finditer(rb"(?m)^[ \t]*" + key + rb"[ \t]+([^;\s]+)[ \t]*;[ \t]*\r*$", raw))
        if len(matches) != 1:
            raise ValueError("缺少唯一的原生求解控制项")
        return matches[0]

    for key, allowed in [
        (b"startFrom", (b"latestTime", b"startTime")),
        (b"startTime", (b"0",)),
        (b"stopAt", (b"endTime",)),
        (b"deltaT", (b"1",)),
        (b"writeControl", (b"timeStep",)),
        (b"writeFormat", (b"ascii",)),
    ]:
        if token(key)[1] not in allowed:
            raise ValueError("仅支持从零开始的稳态原生复跑对照")
    step = token(b"writeInterval")[1]
    end = token(b"endTime")
    if not step.isdigit() or not int(step) or requested % int(step) or str(current).encode() != end[1]:
        raise ValueError("原始末步须等于上限，对照上限须与写出间隔对齐")
    return raw[: end.start(1)] + str(requested).encode() + raw[end.end(1) :]


def comparison(run, case, iteration_cap):
    """Compare against the exact recovered mesh and the original configuration, never the vendor queue."""
    from wind_quality import inspect_recovery
    import hashlib

    row = next(c for c in status(run)["cases"] if c["case"] == case)
    base = recovery_path(run, case)
    r = b.read(base.parent / "parameters.json")
    drawing = h.case_path("VENT", r["drawing"])
    info, _, _ = inspect_recovery(run, r, row, drawing)
    if info["state"] != "diagnosed" or info["solver_reported_convergence"]:
        raise ValueError("仅可为已完成且日志未声明收敛的原始复跑建立对照")
    original = (base / "system/controlDict").read_bytes()
    changed = change_cap(original, info["iteration"], iteration_cap)
    if hashlib.sha256(original).hexdigest() != r["inputs"][case]["system/controlDict"]:
        raise ValueError("原始求解控制文件已经改变")
    meta = dict(
        baseline_iteration=info["iteration"],
        iteration_cap=iteration_cap,
        baseline_files=info["solver_files"],
        baseline_bound=info["solver_files_bound_at_run"],
        control_sha256=hashlib.sha256(changed).hexdigest(),
        changed_field="endTime",
    )
    return meta, changed


def recover(run, case, execute=False, iteration_cap=0, *, restart=None):
    import subprocess
    import sys

    work = recovery_path(run, case, iteration_cap)
    if restart is not None:
        from wind_resume import interrupted

        if not execute or interrupted(run, case, iteration_cap) != restart:
            raise ValueError("中断现场已发生变化，不重复派发")
        work = work.parent / restart["next"]
        if work.resolve() != work or work.exists():
            raise ValueError("中断现场已发生变化，不重复派发")
    if work.exists():
        if work.resolve() != work:
            raise ValueError("路径异常")
        import psutil

        path = work / "state.json"
        if path.resolve() != path or not path.is_file():
            raise ValueError("缺少复跑记录，保留原目录以便复核")
        info = b.read(path)
        if (
            info.get("run") != run
            or info.get("case") != case
            or Path(info.get("folder", "")) != work
            or info.get("iteration_cap", 0) != iteration_cap
        ):
            raise ValueError("复跑记录与目录不一致")
        if info["state"] == "fields_read":
            try:
                stamps = evidence_hashes(work, info)
                if "solver_files" in info and info["solver_files"] != stamps:
                    raise ValueError("复跑证据已变化")
            except (OSError, ValueError, TypeError, KeyError):
                return dict(
                    run=run,
                    case=case,
                    state="evidence_changed",
                    native_verified=False,
                    reason="复跑证据发生变化或缺失，停止引用记录值",
                )
        if info["state"] in ("running", "queued"):
            if time.time() - info["started"] > 30:
                try:
                    p = psutil.Process(info.get("pid", -1))
                    active = abs(p.create_time() - info["process_time"]) < 1
                except (ValueError, KeyError, psutil.Error):
                    active = False
                if not active:
                    info["state"] = "interrupted"
            log = work / "solver.log"
            if log.is_file() and log.resolve() == log:
                with log.open("rb") as stream:
                    stream.seek(max(0, log.stat().st_size - 12000))
                    matches = re.findall(rb"(?m)^Time = (\d+)", stream.read())
                    if matches:
                        info["iteration"] = int(matches[-1])
        return info
    entries = status(run)["cases"]
    if not any(
        c["case"] == case
        and c["matched"]
        and c["state"] == "no_mesh"
        and c.get("queue_ended")
        and c.get("queue_cells") == 0
        for c in entries
    ):
        raise ValueError("仅重算本次提交且没有网格的工况")
    plan = dict(
        case=case,
        run=run,
        state="preview",
        folder=str(work),
        native_verified=False,
        scope="仅复跑单进程稳态风场，复用 VENT 原生输入及随附程序，不调用队列或生成原生报告",
    )
    if iteration_cap:
        meta, _ = comparison(run, case, iteration_cap)
        plan.update(
            iteration_cap=iteration_cap,
            comparison=meta,
            scope="独立迭代上限对照。复用原复跑网格，从第 1 步重算，仅改 controlDict 的 endTime。"
            "保留原始队列、参数和复跑结果，不生成斯维尔报告。",
        )
    if not execute:
        return plan
    if restart is not None:
        plan["restarted_from"] = restart
    work.mkdir()
    plan.update(state="queued", started=time.time())
    b.save(work / "state.json", plan)
    with (work / "solver.log").open("xb") as log:
        subprocess.Popen(
            [sys.executable, "-X", "utf8", str(Path(__file__).resolve()), run, case, str(iteration_cap)],
            cwd=b.BASE,
            creationflags=subprocess.CREATE_NO_WINDOW,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
    return plan


def compute(run, case, iteration_cap=0):
    import ctypes
    import vent_runtime
    import shutil
    import subprocess
    import tempfile

    if not re.fullmatch(r"[0-9]{10}[ASW]", case):
        raise ValueError("算例编号错误")
    root = b.BASE / "studies" / b.valid(run)
    work = recovery_path(run, case, iteration_cap)
    if work.resolve() != work:
        raise ValueError("路径异常")
    state = work / "state.json"
    if state.resolve() != state:
        raise ValueError("状态文件路径异常")
    info = b.read(state)
    if (
        info["state"] != "queued"
        or info.get("iteration_cap", 0) != iteration_cap
        or info["run"] != run
        or info["case"] != case
        or info["folder"] != str(work)
    ):
        raise ValueError("未排队")

    def update(**kw):
        info.update(**kw, updated=time.time())
        b.save(state, info)

    try:
        import psutil

        me = psutil.Process()
        update(state="running", step="inputs", pid=me.pid, process_time=me.create_time())
        r = b.read(root / "parameters.json")
        entries = status(run)["cases"]
        if not any(
            c["case"] == case
            and c.get("queue_ended")
            and c.get("queue_cells") == 0
            and c["state"] == "no_mesh"
            and c["matched"]
            for c in entries
        ):
            raise ValueError("队列状态已变，取消本次副本求解")
        path = h.case_path("VENT", r["drawing"])
        src = path.parent / "ov_cases" / path.stem / case
        if src not in folders(path) or manifest(src) != r["inputs"][case]:
            raise ValueError("算例已改变")
        if iteration_cap:
            meta, control = comparison(run, case, iteration_cap)
            if meta != info["comparison"]:
                raise ValueError("对照基准在启动前发生改变")
            if any(x.name.isdigit() for x in work.iterdir()):
                raise ValueError("对照目录已存在计算步")
        for rel, digest in r["inputs"][case].items():
            if (src / rel).resolve() != src / rel or not (src / rel).is_relative_to(src):
                raise ValueError("算例文件异常")
            p = work / rel
            p.parent.mkdir(exist_ok=True, parents=True)
            if iteration_cap and rel == "constant/polyMesh/boundary":
                continue
            if iteration_cap and rel == "system/controlDict":
                with p.open("xb") as stream:
                    stream.write(control)
                if h.digest(p) != meta["control_sha256"]:
                    raise ValueError("对照文件复制失败")
                continue
            with (src / rel).open("rb") as inp, p.open("xb") as out:
                shutil.copyfileobj(inp, out)
            if h.digest(p) != digest:
                raise ValueError("复制期间输入已改变")
        if iteration_cap:
            previous = recovery_path(run, case)
            for name in ("faces", "points", "owner", "neighbour", "boundary"):
                rel = "constant/polyMesh/" + name
                source = previous / rel
                if source.resolve() != source:
                    raise ValueError("原始网格路径异常")
                with source.open("rb") as inp, (work / rel).open("xb") as out:
                    shutil.copyfileobj(inp, out)
                if h.digest(work / rel) != meta["baseline_files"][rel]:
                    raise ValueError("原始网格在复制期间发生变化")
        ctypes.windll.kernel32.SetErrorMode(0x0001 | 0x0002 | 0x8000)
        inventory = vent_runtime.catalog()
        update(runtime_sha256=inventory[2], runtime_libraries=len(inventory[0])-len(vent_runtime.PROGRAMS))
        programs = {
            "surfaceFeatureEdges": [
                "-angle",
                "15",
                "constant/triSurface/entities.stl",
                "constant/triSurface/entities.fms",
            ],
            "cartesianMesh": [],
            "improveMeshQuality": [],
            "porousSimpleFoam": [],
        }
        if iteration_cap:
            programs = {"porousSimpleFoam": []}
        with tempfile.TemporaryDirectory(prefix="vent-", dir=work) as td:
            stage = Path(td)
            vent_runtime.stage(stage, programs, inventory)
            env = vent_runtime.environment(stage)
            for name, args in programs.items():
                target = stage / (name + ".exe")
                if h.digest(target) != inventory[1][target.name]:
                    raise ValueError(vent_runtime.FAILED)
                update(state="running", step=name)
                code = subprocess.run(
                    [str(target), *args],
                    env=env,
                    cwd=work,
                    stdin=subprocess.DEVNULL,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                    timeout=1800,
                ).returncode
                if code:
                    detail = vent_runtime.CODES.get(code & 0xFFFFFFFF, "请检查求解日志")
                    raise RuntimeError(f"{name} 退出码 0x{code & 0xFFFFFFFF:08X}，{detail}")
        report = inspect(work)
        log = (work / "solver.log").read_bytes()[-32000:]
        report["solver_reported_convergence"] = bool(
            re.search(rb"SIMPLE solution converged in [0-9]+ iterations", log)
        )
        if report["state"] == "fields_read":
            report["solver_files"] = evidence_hashes(work, report)
        update(**report)
    except Exception as exc:
        update(state="blocked", reason=str(exc))


def evidence_hashes(folder, result):
    """Pin the solver log, fields, controls and actual mesh without saving vendor binaries."""
    k = result["iteration"]
    if type(k) is not int or not 0 < k < 100_000_000:
        raise ValueError("风场步数异常")
    names = ["solver.log", "system/fvSolution", "system/controlDict", f"{k}/U", f"{k}/p"]
    names.extend("constant/polyMesh/" + p for p in ("faces", "owner", "neighbour", "points", "boundary"))
    stamps = {}
    for name in names:
        p = folder / name
        if p.resolve() != p or not p.is_file() or not p.stat().st_size:
            raise ValueError("复跑证据路径异常或为空")
        stamps[name] = h.digest(p)
    if stamps[f"{k}/U"] != result["velocity"]["sha256"] or stamps[f"{k}/p"] != result["pressure"]["sha256"]:
        raise ValueError("风场在核对期间已变更")
    return stamps


if __name__ == "__main__":
    import sys

    compute(sys.argv[1], sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 0)
