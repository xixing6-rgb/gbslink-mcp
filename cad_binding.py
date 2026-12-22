"""Pin the active ZWCAD document before a modal command obscures its COM interface.

OEM 2021 shortens a minimized caption to e.g. [P~.dwg]. An abbreviation is never
an identifier. Match it only inside a command that has just bound the actual COM
document and can still prove its MDI child window and owner.
"""

from __future__ import annotations

import ctypes as ct
import re
from contextlib import contextmanager
from contextvars import ContextVar
from ctypes import wintypes as wt
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Binding:
    module: str
    path: Path
    pid: int
    root: int
    child: int


_current: ContextVar[Binding | None] = ContextVar("cad_document", default=None)


def active_child(pid, root):
    """Bound WM_MDIGETACTIVE. Do not enter COM while a modal form owns the thread."""
    import win32gui as gui
    import win32process as wp

    def ours(window):
        return window and gui.IsWindow(window) and wp.GetWindowThreadProcessId(window)[1] == pid

    if not ours(root):
        return 0
    mdi = gui.FindWindowEx(root, 0, "MDIClient", None)
    if not ours(mdi) or gui.FindWindowEx(root, mdi, "MDIClient", None):
        return 0
    send = ct.WinDLL("user32").SendMessageTimeoutW
    send.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM, wt.UINT, wt.UINT, ct.POINTER(ct.c_size_t)]
    send.restype = ct.c_ssize_t
    result = ct.c_size_t()
    if not send(mdi, 0x0229, 0, 0, 0x22, 300, ct.byref(result)):
        return 0
    child = result.value
    return child if ours(child) and gui.GetParent(child) == mdi else 0


def abbreviated(title):
    return bool(re.search(r"\[[^\\/\[\]~]~\.dwg\*?\]$", title, re.IGNORECASE))


def _short_for(title, filename):
    return bool(re.search(r"\[" + re.escape(filename[:1]) + r"~\.dwg\*?\]$", title, re.IGNORECASE))


def _caption(root):
    import win32gui as gui

    return gui.GetWindowText(root), bool(gui.IsIconic(root))


def _trusted(title, minimized, path):
    return bool(re.search(r"\[" + re.escape(str(path)) + r"\*?\]$", title, re.IGNORECASE)) or (
        minimized and _short_for(title, path.name)
    )


@contextmanager
def bound(module, path, doc):
    """Only use the COM object from the worker's exact, idle, writable drawing."""
    import win32process as wp

    app = doc.Application
    root, child = int(app.HWND), int(doc.HWND)
    pid = wp.GetWindowThreadProcessId(root)[1]
    active = app.ActiveDocument
    if (
        not child
        or int(active.HWND) != child
        or Path(active.FullName) != path
        or Path(doc.FullName) != path
        or doc.ReadOnly
        or str(doc.GetVariable("CPROFILE")).upper() != module + "2025"
        or doc.GetVariable("CMDACTIVE")
        or active_child(pid, root) != child
        or not _trusted(*_caption(root), path)
    ):
        raise ValueError("无法确认当前图纸的完整路径和活动文档窗口，未派发")
    token = _current.set(Binding(module, path, pid, root, child))
    # The context needs only inert IDs. Release COM references before starting
    # a synchronous solver, otherwise COM Release can itself wait on CAD.
    del app, active, doc
    try:
        yield
    finally:
        _current.reset(token)


def matches(module, path, pid, root):
    """A switched document, even one with the same short filename, must not match."""
    try:
        title, minimized = _caption(root)
        binding = _current.get()
        if binding is None:
            return _trusted(title, False, path)
        if (binding.module, binding.path, binding.pid, binding.root) != (module, path, pid, root):
            return False
        return (
            _trusted(title, minimized, path)
            and binding.child != 0
            and active_child(pid, root) == binding.child
        )
    except Exception:  # noqa: BLE001 - fail closed on Win32, COM or ctypes errors
        # The host or the MDI child may have gone away between the two reads.
        return False


def waiting_on_noise_kernel(path, pid, root, child):
    """Only for an independently verified SEDU child process blocking the CAD MDI thread."""
    import win32gui as gui
    import win32process as wp

    if not child or _current.get() != Binding("SEDU", path, pid, root, child):
        return False
    if (not gui.IsWindow(child) or not gui.IsWindow(root) or
            wp.GetWindowThreadProcessId(child)[1] != pid or wp.GetWindowThreadProcessId(root)[1] != pid or
            gui.GetAncestor(child, 2) != root or gui.GetClassName(gui.GetParent(child)) != "MDIClient"):
        return False
    active = active_child(pid, root)
    if active:
        return active == child and _trusted(*_caption(root), path)
    title, minimized = _caption(root)
    if _trusted(title, False, path):
        return True
    # Caller has independently checked the newly born kernel, the fresh input
    # written after range confirmation, and the checksum of the bound drawing.
    if not minimized or not _short_for(title, path.name) or not gui.IsWindowVisible(child):
        return False
    short = gui.GetWindowText(child)
    return _short_for("[" + short + "]", path.name) and title.endswith("[" + short + "]")


def blank_matches(pid, root, child):
    """Only during Documents.Open on the previously verified, unmodified Drawing1."""
    title, minimized = _caption(root)
    blank = title.endswith("[Drawing1.dwg]") or (minimized and title.endswith("[D~.dwg]"))
    return bool(blank and child and active_child(pid, root) == child)


def opening_from(pid, root, child, previous=None):
    """Guard only the duration of opening another drawing, including its SHX prompt."""
    if previous is None:
        return blank_matches(pid, root, child)
    return bool(child and active_child(pid, root) == child and _trusted(*_caption(root), previous))
