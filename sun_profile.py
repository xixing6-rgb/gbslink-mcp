"""SUN 2025 report cover. Only named fields, no personal contact details."""

from __future__ import annotations

import ctypes as ct

import handoff as h
import native_params as n

FIELDS = {"project": (1399, "工程名称"), "address": (1400, "工程地址")}
EDIT_IDS = (1399, 1400, *range(1401, 1407), *range(1408, 1415))
CHANGE = "日照报告窗口、工作图或工程资料已改变，已停止"
MISMATCH = "日照报告已有资料与输入不同，未覆盖"
MISSING = "缺少日照报告工程名称，请用 sun_overview.project 提供原项目名称"


def validate(module, fields):
    if not isinstance(fields, dict) or (fields and module != "SUN") or set(fields) - FIELDS.keys():
        raise ValueError("sun_overview 只支持 SUN 的工程名称与工程地址")
    for value in fields.values():
        if (
            not isinstance(value, str)
            or not value
            or value.strip() != value
            or not value.isprintable()
            or len(value.encode("utf-16-le")) > 160
        ):
            raise ValueError("请核对日照报告工程资料，要求非空的单行文本")
        h.clean(value)
    return fields


def plan(before, provided):
    validate("SUN", provided)
    if set(before) != set(FIELDS):
        raise ValueError(CHANGE)
    if any(before[k] and before[k] != v for k, v in provided.items()):
        raise ValueError(MISMATCH)
    if not (before["project"] or provided.get("project")):
        raise ValueError(MISSING)
    return {k: v for k, v in provided.items() if not before[k]}


def cover(window, path, rec):
    import win32gui as gui

    from native_report import form

    title = "日照报告"
    if (
        rec.get("module") != "SUN"
        or rec.get("command") != "LJ_RZ_RZBG"
        or rec.get("format") != "word"
        or rec.get("calculate")
        or rec.get("cover_accepted")
        or rec.get("drawing_sha256") != h.digest(path)
    ):
        raise ValueError(CHANGE)

    def get(i, kind):
        c = gui.GetDlgItem(window, i)
        if (
            not c
            or gui.GetParent(c) != window
            or not gui.IsWindowVisible(c)
            or not gui.IsWindowEnabled(c)
            or gui.GetClassName(c) != kind
        ):
            raise ValueError(CHANGE)
        return c

    def controls():
        if form("SUN", path) != (window, title):
            raise ValueError(CHANGE)
        if n.read_text(get(1, "Button")) != "确  定" or n.read_text(get(2, "Button")) != "取  消":
            raise ValueError(CHANGE)
        edits = {i: get(i, "Edit") for i in EDIT_IDS}
        if any(gui.GetWindowLong(c, -16) & (0x20 | 0x800) for c in edits.values()):
            raise ValueError(CHANGE)
        return edits

    edits = controls()
    labels = set()

    def label(c, _):
        if (
            gui.GetParent(c) == window
            and gui.IsWindowVisible(c)
            and gui.GetClassName(c) in ("Static", "Button")
        ):
            labels.add(n.read_text(c))

    gui.EnumChildWindows(window, label, None)
    if not {"工程名称", "工程地址", "建设单位", "设计单位", "资质证书编号"} <= labels:
        raise ValueError(CHANGE)

    def read():
        if controls() != edits:
            raise ValueError(CHANGE)
        return {k: n.read_text(edits[i]) for k, (i, _) in FIELDS.items()}

    before = read()
    want = dict(before)
    changes = plan(before, rec.get("sun_overview", {}))
    for key, value in changes.items():
        if read() != want:
            raise ValueError(CHANGE)
        text = ct.create_unicode_buffer(value)
        if n.api(edits[FIELDS[key][0]], n.WM_SETTEXT, 0, ct.addressof(text)) != 1:
            raise ValueError(CHANGE)
        want[key] = value
    if read() != want:
        raise ValueError(CHANGE)
    rec.update(cover_filled=sorted(changes), cover_accepted=True)
    return "确  定"
