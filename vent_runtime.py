"""Isolated, fixed-argument VENT solver startup diagnostics and verified runtime staging."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import bridge as b
import handoff as h

PROGRAMS = ("surfaceFeatureEdges", "cartesianMesh", "improveMeshQuality", "porousSimpleFoam")
PLATFORM = "platforms/linuxmingw-w64DPOpt"
LOCATION = "只从本机 VENT2025 的 core-2017-2 读取求解程序及运行库。"
SCOPE = "只测试固定程序的 -help。未启动 CAD、提交求解、修改安装文件或系统环境。"
FAILED = "不能确认本机 VENT 求解器及运行库，请核对正规安装和程序版本。"
CODES = {
    0xC0000135: "缺少可加载的运行库",
    0xC000007B: "程序或运行库格式不匹配",
    0xC0000139: "运行库入口不匹配",
    0xC0000142: "运行库初始化失败",
}


def places():
    suite = b.SUITE / "VENT2025" / "cfd" / "core-2017-2"
    proj = suite / "ofcore-2.1"
    platform = proj / PLATFORM
    third = suite / "ThirdParty-2.1" / PLATFORM / "lib"
    lib = platform / "lib"
    return (
        suite,
        proj,
        platform / "bin",
        (third / "MS-MPI-8.1", platform / "mingw64", lib / "MS-MPI-8.1", lib, third),
    )


def catalog():
    suite, proj, bin_dir, libs = places()
    if suite.resolve() != suite or any(d.resolve() != d or not d.is_dir() for d in (bin_dir, *libs)):
        raise ValueError(FAILED)
    paths = {k + ".exe": bin_dir / (k + ".exe") for k in PROGRAMS}
    for folder in libs:
        for src in sorted(folder.glob("*.dll")):
            paths.setdefault(src.name, src)
    if not 5 <= len(paths) <= 500 or any(
        not s.is_file()
        or s.resolve() != s
        or not s.is_relative_to(suite)
        or not 0 < s.stat().st_size <= 300_000_000
        for s in paths.values()
    ):
        raise ValueError(FAILED)
    digests = {k: h.digest(src) for k, src in paths.items()}
    identity = hashlib.sha256(json.dumps(digests, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return paths, digests, identity


def stage(folder, programs, inventory):
    chosen = set(programs)
    if (
        not chosen
        or not chosen <= set(PROGRAMS)
        or folder.resolve() != folder
        or not folder.is_dir()
        or any(folder.iterdir())
    ):
        raise ValueError(FAILED)
    paths, digests, _ = inventory
    for key, src in paths.items():
        if key.endswith(".exe") and src.stem not in chosen:
            continue
        if src.resolve() != src or not src.is_file():
            raise ValueError(FAILED)
        dest = folder / key
        if dest.parent != folder or dest.resolve() != dest:
            raise ValueError(FAILED)
        import shutil

        with src.open("rb") as inp, dest.open("xb") as out:
            shutil.copyfileobj(inp, out, 1024 * 1024)
        if h.digest(dest) != digests[key]:
            raise ValueError("复制期间求解器或运行库发生变化")


def environment(folder=None):
    suite, proj, bin_dir, libs = places()
    paths = [folder] if folder is not None else [*libs, bin_dir]
    if folder is None:
        mpi = suite / "ThirdParty-2.1" / "platforms" / "linuxmingw-w64" / "MS-MPI-8.1" / "bin"
        if mpi.is_dir() and mpi.resolve() == mpi:
            paths.insert(2, mpi)
    system = Path(os.environ["SYSTEMROOT"])
    env = {
        key: os.environ[key]
        for key in (
            "SYSTEMROOT",
            "WINDIR",
            "COMSPEC",
            "TEMP",
            "TMP",
            "PROCESSOR_ARCHITECTURE",
            "PATHEXT",
            "NUMBER_OF_PROCESSORS",
            "OS",
        )
        if key in os.environ
    }
    env.update(
        PATH=os.pathsep.join(str(path) for path in [*paths, system / "System32", system]),
        WM_PROJECT="ofcore",
        WM_PROJECT_VERSION="2.1",
        WM_PROJECT_INST_DIR=str(suite),
        WM_PROJECT_DIR=str(proj),
        FOAM_LIBBIN=str(folder or libs[3]),
        FOAM_APPBIN=str(folder or bin_dir),
        FOAM_INST_DIR=str(suite),
        HOME=str(suite),
        WM_OPTIONS="linuxmingw-w64DPOpt",
        WM_ARCH="linux",
        WM_OS="MSwindows",
        WM_PRECISION_OPTION="DP",
        proc_num="1",
    )
    return env


def outcome(name, rc, raw):
    rc = rc & 0xFFFFFFFF
    verified = rc == 0 and (b"Usage: " + name.encode("ascii") + b" ") in raw
    return {
        "program": name,
        "started": verified,
        "exit_code": f"0x{rc:08X}",
        "note": "已核对帮助输出" if verified else CODES.get(rc, "未收到匹配的帮助输出"),
    }


def probe_entries(root, inventory, staged):
    table, digests, _ = inventory
    dst = root / "stage"
    if staged:
        dst.mkdir()
        stage(dst, PROGRAMS, inventory)
    env = environment(dst if staged else None)
    rows = []
    for name in PROGRAMS:
        exe = dst / (name + ".exe") if staged else table[name + ".exe"]
        if exe.resolve() != exe or h.digest(exe) != digests[exe.name]:
            raise ValueError(FAILED)
        try:
            res = subprocess.run(
                [str(exe), "-help"],
                cwd=root / "empty",
                env=env,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                creationflags=subprocess.CREATE_NO_WINDOW,
                timeout=12,
            )
            rows.append(outcome(name, res.returncode, res.stdout + res.stderr))
        except subprocess.TimeoutExpired:
            rows.append({"program": name, "started": False, "exit_code": None, "note": "启动自检超时"})
        except OSError as exc:
            rows.append(
                {
                    "program": name,
                    "started": False,
                    "exit_code": None,
                    "note": f"无法启动程序，系统错误 {getattr(exc, 'winerror', exc.errno)}",
                }
            )
    return rows


def probe():
    # The error mode is scoped to this short-lived command-line probe and its -help children.
    import ctypes

    ctypes.windll.kernel32.SetErrorMode(0x0001 | 0x0002 | 0x8000)
    inv = catalog()
    if b.BASE.resolve() != b.BASE:
        raise ValueError(FAILED)
    with TemporaryDirectory(dir=b.BASE, prefix=".vent-probe-") as tmp:
        root = Path(tmp)
        (root / "empty").mkdir()
        direct = probe_entries(root, inv, False)
        staged = probe_entries(root, inv, True)
    if catalog() != inv:
        raise ValueError(FAILED)
    return {"installed": direct, "isolated": staged, "runtime_sha256": inv[2]}


def diagnostic(execute=False):
    result = {
        "module": "VENT",
        "state": "preview",
        "programs": list(PROGRAMS),
        "scope": SCOPE,
        "note": LOCATION + "安装位置检查使用限定的依赖目录，不能代替现场队列检查。",
        "native_verified": False,
        "simulation_verified": False,
    }
    try:
        _, checks, identity = catalog()
    except (OSError, ValueError):
        return dict(result, state="unavailable", reason=FAILED)
    result.update(runtime_sha256=identity, libraries=len(checks) - len(PROGRAMS))
    if not execute:
        return result
    try:
        r = subprocess.run(
            [sys.executable, "-X", "utf8", str(Path(__file__).resolve()), "probe"],
            cwd=b.BASE,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
            timeout=120,
        )
        if r.returncode or len(r.stdout) > 32000:
            raise ValueError(FAILED)
        data = json.loads(r.stdout)
        if data["runtime_sha256"] != identity or any(
            [i["program"] for i in data[k]] != list(PROGRAMS) for k in ("installed", "isolated")
        ):
            raise ValueError(FAILED)
    except (OSError, subprocess.TimeoutExpired, ValueError, TypeError, KeyError):
        return dict(result, state="probe_failed", reason=FAILED)
    direct, isolated = (all(i["started"] for i in data[k]) for k in ("installed", "isolated"))
    state = "ready" if direct and isolated else "isolated_only" if isolated else "isolated_failed"
    result.update(data, state=state, installed_ok=direct, isolated_ok=isolated)
    return result


if __name__ == "__main__" and sys.argv[1:] == ["probe"]:
    print(json.dumps(probe(), ensure_ascii=True))
