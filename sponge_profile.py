"""Validate project facts for the six text fields in 海绵专篇. No inferred values."""

import ctypes as ct
import re

FIELDS = {
    "address": (1098, "项目地址"),
    "land_use": (1099, "用地性质"),
    "building_use": (1100, "建设功能"),
    "floor_area_m2": (1101, "总建筑面积"),
    "green_percent": (1102, "绿地率"),
    "standard": (1103, "设计目标制定依据的标准"),
}
NUMBERS = {"floor_area_m2", "green_percent"}


def valid(key, value):
    if (
        not isinstance(value, str)
        or not value
        or len(value) > 120
        or not value.isprintable()
        or value.strip() != value
    ):
        return False
    if key not in NUMBERS:
        return True
    return bool(re.fullmatch(r"[0-9]{1,10}(?:\.[0-9]{1,5})?", value)) and (
        float(value) > 0 if key == "floor_area_m2" else 0 <= float(value) <= 100
    )


def validate(module, provided):
    from handoff import clean

    if not isinstance(provided, dict) or (provided and module != "SPON") or set(provided) - FIELDS.keys():
        raise ValueError("工程概况只允许 SPON 海绵专篇的六项资料")
    for key, value in provided.items():
        if not valid(key, value):
            raise ValueError("请核对海绵专篇字段 " + key + " / " + FIELDS[key][1])
        clean(value)
    return provided


def plan(before, provided, zone, record):
    """All-or-none validation before the first write. Existing values must agree."""
    validate("SPON", provided)
    updates = {}
    missing = []
    for key, (_, label) in FIELDS.items():
        value = before[key]
        if value and key in provided and provided[key] != value:
            raise ValueError("已有" + label + "与输入不同，未覆盖原值")
        if value and not valid(key, value):
            raise ValueError("原有" + label + "无法核对，未覆盖原值")
        if not value:
            if key in provided:
                updates[key] = provided[key]
            else:
                missing.append(key)
    if not zone:
        missing.append("zone")
    if missing:
        labels = {k: FIELDS[k][1] if k != "zone" else "年径流总量控制率区域" for k in missing}
        record["missing_inputs"] = labels
        raise ValueError("海绵专篇缺少" + "、".join(labels.values()) + "。未填入或保存任何值。")
    return updates


def read_fields(controls, guard):
    import native_params as n

    guard()
    return {k: n.read_text(c).strip() for k, c in controls.items()}


def leave_empty(window, controls, guard):
    """Exit only an entirely blank, untouched project form. Do not save a partial draft."""
    import win32gui as gui

    import native_params as n

    if set(controls) != set(FIELDS) or any(read_fields(controls, guard).values()):
        return False
    button = gui.GetDlgItem(window, 2)
    guard()
    if (
        not button
        or not gui.IsWindowEnabled(button)
        or gui.GetClassName(button) != "Button"
        or n.read_text(button) != "退出"
        or any(read_fields(controls, guard).values())
    ):
        return False
    gui.PostMessage(window, n.WM_COMMAND, 2, button)
    return True


def fill(controls, guard, provided, zone, record):
    import native_params as n

    before = read_fields(controls, guard)
    updates = plan(before, provided, zone, record)
    expected = dict(before)
    record["overview_filled"] = []
    for key, value in updates.items():
        if read_fields(controls, guard) != expected:
            raise ValueError("当前海绵专篇已变化，未继续填写")
        buf = ct.create_unicode_buffer(value)
        guard()
        if n.api(controls[key], n.WM_SETTEXT, 0, ct.addressof(buf)) != 1:
            raise ValueError("不能写入" + FIELDS[key][1] + "，已停止")
        expected[key] = value
        record["overview_filled"].append(key)
        if read_fields(controls, guard) != expected:
            raise ValueError("海绵专篇回读不一致，已停止，请核对窗口")
    return expected
