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
        (mesh / k).is_file() and (mesh / k).stat().st_size > 0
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
    r = b.read(b.BASE / "studies" / b.valid(run) / "parameters.json")
    if r.get("state") != "inputs_verified" or r["module"] != "VENT" or r["command"] != "LJ_V_SWFC":
        raise ValueError("仅支持已核验输入的室外风场记录")
    path = h.case_path("VENT", r["drawing"])
    items = []
    for c in r["cases"]:
        d = path.parent / "ov_cases" / path.stem / c["case"]
        if d not in folders(path) or check(d, r["values"]) != c:
            raise ValueError("输入已改变或丢失")
        items.append({**c, **queue_state(d), **inspect(d)})
    return dict(
        cases=items, run=run, native_verified=False, note="只核对原生输入和场文件，不推断收敛或报告合格。"
    )


def recover(run, case, execute=False):
    import subprocess
    import sys

    root = b.BASE / "studies" / b.valid(run)
    if not re.fullmatch(r"[0-9]{10}[ASW]", case):
        raise ValueError("算例编号错误")
    work = root / ("retry-" + case)
    if work.exists():
        if work.resolve() != work:
            raise ValueError("路径异常")
        import psutil

        info = b.read(work / "state.json")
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
        c["case"] == case and c["state"] == "no_mesh" and c.get("queue_ended") and c.get("queue_cells") == 0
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
    if not execute:
        return plan
    work.mkdir()
    plan.update(state="queued", started=time.time())
    b.save(work / "state.json", plan)
    with (work / "solver.log").open("wb") as log:
        subprocess.Popen(
            [sys.executable, "-X", "utf8", str(Path(__file__).resolve()), run, case],
            cwd=b.BASE,
            creationflags=subprocess.CREATE_NO_WINDOW,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
    return plan


def compute(run, case):
    import os
    import shutil
    import subprocess
    import tempfile

    if not re.fullmatch(r"[0-9]{10}[ASW]", case):
        raise ValueError("算例编号错误")
    root = b.BASE / "studies" / b.valid(run)
    work = root / ("retry-" + case)
    if work.resolve() != work:
        raise ValueError("路径异常")
    state = work / "state.json"
    info = b.read(state)
    if info["state"] != "queued":
        raise ValueError("未排队")

    def update(**kw):
        info.update(**kw, updated=time.time())
        b.save(state, info)

    try:
        import psutil

        me = psutil.Process()
        update(state="running", step="inputs", pid=me.pid, process_time=me.create_time())
        r = b.read(root / "parameters.json")
        status(run)
        path = h.case_path("VENT", r["drawing"])
        src = path.parent / "ov_cases" / path.stem / case
        if src not in folders(path) or manifest(src) != r["inputs"][case]:
            raise ValueError("算例已改变")
        for rel, digest in r["inputs"][case].items():
            if (src / rel).resolve() != src / rel or not (src / rel).is_relative_to(src):
                raise ValueError("算例文件异常")
            p = work / rel
            p.parent.mkdir(exist_ok=True, parents=True)
            with (src / rel).open("rb") as inp, p.open("xb") as out:
                shutil.copyfileobj(inp, out)
            if h.digest(p) != digest:
                raise ValueError("复制期间输入已改变")
        suite = b.SUITE / "VENT2025/cfd/core-2017-2"
        proj = suite / "ofcore-2.1"
        plat = "platforms/linuxmingw-w64DPOpt"
        lib = proj / plat / "lib"
        third = suite / "ThirdParty-2.1" / plat / "lib"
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
        with tempfile.TemporaryDirectory(prefix="vent-", dir=work) as td:
            stage = Path(td)
            for directory in [
                third / "MS-MPI-8.1",
                proj / plat / "mingw64",
                lib / "MS-MPI-8.1",
                lib,
                third,
            ]:
                for file in directory.glob("*.dll"):
                    if file.resolve() != file:
                        raise ValueError("运行库路径异常")
                    if not (stage / file.name).exists():
                        shutil.copyfile(file, stage / file.name)
            env = dict(
                os.environ,
                WM_PROJECT="ofcore",
                WM_PROJECT_VERSION="2.1",
                WM_PROJECT_INST_DIR=str(suite),
                WM_PROJECT_DIR=str(proj),
                FOAM_LIBBIN=td,
                FOAM_APPBIN=td,
                FOAM_INST_DIR=str(suite),
                HOME=str(suite),
            )
            for name, args in programs.items():
                exe = proj / plat / "bin" / (name + ".exe")
                if exe.resolve() != exe:
                    raise ValueError("程序路径异常")
                target = stage / exe.name
                shutil.copyfile(exe, target)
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
                    raise RuntimeError(f"{name} 退出码 {code}")
        report = inspect(work)
        log = (work / "solver.log").read_bytes()[-32000:]
        report["solver_reported_convergence"] = bool(
            re.search(rb"SIMPLE solution converged in [0-9]+ iterations", log)
        )
        update(**report)
    except Exception as exc:
        update(state="blocked", reason=str(exc))


if __name__ == "__main__":
    import sys

    compute(*sys.argv[1:])
