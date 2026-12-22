"""Classify OEM service notices without recording command text or querying sign-in fields."""

from __future__ import annotations

import re
from collections import deque

import psutil

# A command bar gets overwritten as soon as a prompt is cancelled. Remember the process
# incarnation, never the PID alone. Only a dispatched tool's preflight can persist it.
_seen = deque(maxlen=64)

# The command bar can contain a pending CAD prompt before the service notice.
_NETWORK_STOP = re.compile(
    r"(?:没有发现网络服务[，,]禁止使用|网络服务程序已经断开[，,]请退出软件并检查网络服务程序)"
    r"[!！。]?(?:\*取消\*)?$"
)


def network_stop(line):
    return isinstance(line, str) and bool(_NETWORK_STOP.search(line.strip()))


def in_status_area(root_rect, box):
    """Bound the probe to a wide, single-line command bar near the foot of the frame."""
    left, top, right, bottom = root_rect
    x1, y1, x2, y2 = box
    w, h = right - left, bottom - top
    return (
        w >= 420
        and h >= 280
        and left <= x1 < x2 <= right
        and top + 0.60 * h <= y1 < y2 <= bottom
        and x2 - x1 >= 0.32 * w
        and 8 <= y2 - y1 <= 0.09 * h
    )


def _identity(pid):
    if type(pid) is not int or pid <= 0:
        raise ValueError("无效的 CAD 进程")
    return pid, round(psutil.Process(pid).create_time() * 1_000_000)


def _stop_path(identity):
    import bridge as b

    return b.BUS / f"network-{identity[0]}.stop"


def marked(identity):
    if identity in _seen:
        return True
    import bridge as b

    path = _stop_path(identity)
    if path.is_symlink() or path.resolve() != path:
        raise ValueError("网络服务状态文件异常")
    if not path.exists():
        return False
    if not path.is_file() or not 0 < path.stat().st_size <= 256:
        raise ValueError("网络服务状态文件异常")
    try:
        value = b.read(path)
    except ValueError:
        raise ValueError("网络服务状态文件异常") from None
    if (
        type(value) is not dict
        or value.keys() != {"pid", "born_us"}
        or any(type(v) is not int or v <= 0 for v in value.values())
        or value["pid"] != identity[0]
    ):
        raise ValueError("网络服务状态文件异常")
    return value["born_us"] == identity[1]


def persist(pid):
    """Only record a block actually observed on this exact process by this client."""
    import bridge as b

    identity = _identity(pid)
    if identity not in _seen:
        return
    path = _stop_path(identity)
    if path.resolve() != path:
        raise ValueError("网络服务状态文件异常")
    path.parent.mkdir(parents=True, exist_ok=True)
    b.save(path, {"pid": identity[0], "born_us": identity[1]})


def disconnected(pid, frame):
    identity = _identity(pid)
    if marked(identity):
        return True
    if _prompt(pid, frame):
        if identity != _identity(pid):
            raise ValueError("宿主进程已切换，未重发指令")
        _seen.append(identity)
        return True
    return False


def _prompt(pid, frame):
    """Check the matching visible OEM frame only. Never query dialog or password fields."""
    import ctypes as ct
    from ctypes import wintypes as wt

    import win32gui as gui
    import win32process as wp

    def ours(w):
        return w and wp.GetWindowThreadProcessId(w)[1] == pid and gui.IsWindowVisible(w)

    if not ours(frame) or not gui.IsWindowEnabled(frame) or gui.IsIconic(frame):
        return False
    if (
        not gui.GetClassName(frame).startswith("Afx:")
        or gui.GetAncestor(frame, 3) != frame
    ):
        return False
    root = gui.GetWindowRect(frame)
    targets = []

    def inspect(w, _):
        if len(targets) > 1 or not ours(w):
            return
        if not in_status_area(root, gui.GetWindowRect(w)):
            return
        if gui.GetDlgCtrlID(w) != 2 or not gui.GetClassName(w).startswith("Afx:"):
            return
        parent = gui.GetParent(w)
        if not ours(parent) or gui.GetClassName(parent) != "AfxWnd140u":
            return
        # The adjacent output pane identifies the OEM command bar. Never read its history.
        history = gui.FindWindowEx(parent, 0, None, None)
        for _ in range(12):
            if not history or gui.GetDlgCtrlID(history) == 500:
                break
            history = gui.FindWindowEx(parent, history, None, None)
        else:
            return
        if not ours(history) or not gui.GetClassName(history).startswith("Afx:"):
            return
        for _ in range(8):
            if parent == frame:
                targets.append(w)
                return
            if not ours(parent) or gui.GetClassName(parent) in ("#32770", "MDIClient"):
                return
            parent = gui.GetParent(parent)

    gui.EnumChildWindows(frame, inspect, None)
    if len(targets) != 1:
        return False
    send = ct.WinDLL("user32").SendMessageTimeoutW
    send.argtypes = [
        wt.HWND,
        wt.UINT,
        wt.WPARAM,
        wt.LPARAM,
        wt.UINT,
        wt.UINT,
        ct.POINTER(ct.c_size_t),
    ]
    send.restype = ct.c_ssize_t
    bar = targets[0]
    if (
        not ours(bar)
        or not gui.IsWindowEnabled(frame)
        or gui.GetAncestor(bar, 2) != frame
    ):
        return False
    buf = ct.create_unicode_buffer(257)
    length = ct.c_size_t()
    return bool(
        send(bar, 13, len(buf), ct.addressof(buf), 0x22, 100, ct.byref(length))
        and 0 < length.value < len(buf) - 1
        and network_stop(buf.value)
    )
