"""Common local CAD task guards. A stale or interrupted job is never replayed."""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
import os
import subprocess
import sys
import time

import psutil

import bridge as b


class Busy(RuntimeError):
    pass


class HostUnavailable(ValueError):
    """A recoverable state that should reach the client without exception text or a new job."""

    def __init__(self, state, hint):
        super().__init__(state + " / " + hint)
        self.state = state
        self.hint = hint

    def result(self, preview):
        return dict(preview, state=self.state, reason=self.hint, dispatched=False)


@contextmanager
def cad_lock(root):
    """Same one-byte lease as the legacy run and parameter workers."""
    import msvcrt

    root.mkdir(exist_ok=True)
    if root.resolve() != root:
        raise ValueError("任务目录异常")
    with (root / "cad.lock").open("a+b") as f:
        f.seek(0)
        try:
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            raise Busy("已有 CAD 任务，请查询原任务，不要并发派发") from exc
        yield


def read_state(root, run, filename):
    folder = root / b.valid(run)
    path = folder / filename
    if path.resolve() != path or not path.is_file():
        raise ValueError("任务不存在或目录异常")
    r = b.read(path)
    if r.get("run") != run:
        raise ValueError("任务记录不匹配")
    return worker_state(r)


def worker_state(record, *, active=None):
    """Derive a live state without changing or rewriting the stored receipt."""
    r = record.copy()
    if active is None:
        active = r.get("state") in {
            "queued",
            "dispatching",
            "dispatched",
            "working",
            "waiting_document",
            "waiting_files",
            "starting",
        }
    if active:
        missing = time.time() - r.get("time", r.get("updated", 0)) > 60
        if r.get("pid"):
            try:
                missing = abs(psutil.Process(r["pid"]).create_time() - r["born"]) > 0.01
            except psutil.NoSuchProcess:
                missing = True
            except psutil.AccessDenied:
                missing = False
        if missing:
            r.update(
                last_state=r["state"],
                state="worker_interrupted",
                reason="后台进程已退出或未按时启动，保留现场。核对原生窗口和文件，禁止盲目重发。",
            )
    return r


def spawn(file, record, script):
    b.save(file, record)
    try:
        with (file.parent / "worker.log").open("xb") as log:
            process = subprocess.Popen(
                [sys.executable, "-X", "utf8", str(Path(script).resolve()), "run", record["run"]],
                cwd=b.BASE,
                creationflags=subprocess.CREATE_NO_WINDOW,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
            )
            for _ in range(50):
                if (file.parent / "started").exists():
                    break
                if process.poll() is not None:
                    raise OSError("worker exited before startup")
                time.sleep(0.05)
    except OSError as exc:
        record.update(state="blocked", reason="未启动后台程序 " + type(exc).__name__)
        b.save(file, record)
    return record


def begin(file, r):
    # An exclusive marker prevents replay even if only the client process was interrupted.
    (file.parent / "started").touch(exist_ok=False)
    r.update(state="starting", pid=os.getpid(), born=psutil.Process().create_time())
    b.save(file, r)


def pin(module, path, report=False):
    from cad_runtime import doctor

    info = doctor(module, str(path))["modules"][0]
    if info["state"] == "license_disconnected":
        import cad_notice

        cad_notice.persist(info["pids"][0])
    if info["state"] not in ("ready", "loaded"):
        raise HostUnavailable(info["state"], info["next_step"])
    if report and info["report_components_missing"]:
        raise HostUnavailable(
            "module_not_ready", "缺少报告组件 " + " ".join(info["report_components_missing"])
        )
    (pid,) = info["pids"]
    return dict(pid=pid, born=psutil.Process(pid).create_time(), hwnd=info["window"]["main_hwnd"])


def same_host(host, module):
    from cad_connect import hosts
    from cad_runtime import HINTS, window_state, access_state
    import cad_notice

    if hosts(module) != [host["pid"]] or abs(psutil.Process(host["pid"]).create_time() - host["born"]) > 0.01:
        raise ValueError("宿主进程已切换，未重发指令")
    current = window_state(host["pid"])
    if current.get("main_hwnd") != host["hwnd"]:
        raise ValueError("宿主主窗口已切换，未重发指令")
    reason = access_state(current)
    if not reason and current.get("modal") and cad_notice.disconnected(host["pid"], host["hwnd"]):
        reason = "license_disconnected"
    if reason == "license_disconnected":
        cad_notice.persist(host["pid"])
    if reason:
        raise HostUnavailable(reason,HINTS[reason])


def idle_document(host, module, path):
    import native_params

    same_host(host, module)
    doc = native_params.document(module, path)
    if (
        int(doc.Application.HWND) != host["hwnd"]
        or doc.GetVariable("CMDACTIVE")
        or Path(doc.Application.ActiveDocument.FullName) != path
    ):
        raise ValueError("进程、窗口或工作副本已变化，或 CAD 正忙")
    return doc


def owned_client(cmd, run, script):
    """Match an exact Python command, including Windows' venv launcher child."""
    if len(cmd) < 4 or Path(cmd[0]).name.lower() not in ("python.exe", "pythonw.exe", "python", "python3"):
        return False
    if cmd[-1] != run or cmd[-2] not in ("execute", "dispatch", "pv_send", "pv_select", "ceeb_send", "noise_send"):
        return False
    if cmd[-2] in ("ceeb_send", "noise_send") and Path(cmd[-3]) != b.BASE / "native_report.py":
        return False
    return Path(cmd[-3]) in {Path(script).resolve(), b.BASE / "native_pv.py"} and cmd[1:-3] in (
        [],
        ["-X", "utf8"],
    )


def stop_client(proc, run, script):
    """End only our run-specific Python children. Do not close the application or a solver."""
    if proc.poll() is not None:
        return
    try:
        children = psutil.Process(proc.pid).children(recursive=True)
    except psutil.Error:
        children = []
    for child in reversed(children):
        try:
            if child.is_running() and owned_client(child.cmdline(), run, script):
                child.terminate()
        except psutil.Error:
            continue
    if proc.poll() is None:
        proc.terminate()


def watch(file, record, seconds):
    """Put a hard deadline around the COM client, never around CAD, Office or the solver."""
    with subprocess.Popen(
        [sys.executable, "-X", "utf8", str(Path(file).resolve()), "execute", record["run"]],
        cwd=b.BASE,
        creationflags=subprocess.CREATE_NO_WINDOW,
        stdin=subprocess.DEVNULL,
    ) as child:
        try:
            code = child.wait(timeout=seconds)
        except subprocess.TimeoutExpired as exc:
            stop_client(child, record["run"], file)
            raise RuntimeError(
                "操作等待超时，已停止本地连接进程。请查原窗口和文件，未关闭软件或重新派发。"
            ) from exc
        if code:
            raise RuntimeError("连接进程异常退出，请查 worker.log 和原窗口。未重发命令。")


def supervise(root, run, filename, script, timeout):
    file = root / b.valid(run) / filename
    record = read_state(root, run, filename)
    if record["state"] != "queued":
        return
    try:
        begin(file, record)
    except FileExistsError:
        return
    try:
        with cad_lock(root):
            watch(script, record, timeout)
    except Exception as exc:
        latest = b.read(file)
        if latest["state"] in ("exported", "files_captured"):
            return
        latest.update(
            state="busy" if isinstance(exc, Busy) else "blocked", reason=str(exc)[:240], ended=time.time()
        )
        b.save(file, latest)
