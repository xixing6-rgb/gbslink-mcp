"""MCP adapter for named Swell business dialogs of a local OEM case only.

No input injection, screen coordinates, activation, clipboard, registry or login controls.
"""

import ctypes as ct
import re
import time
import uuid
from ctypes import wintypes as wt
from pathlib import Path

import bridge as b
import cad_binding
import handoff as h
import vent_native
from suite_profiles import SETTINGS, TITLES, PROFILES, ROW_LABELS
from cad_connect import hosts

SUN = "日照标准"
VENT = "工程设置"
SELECT = "选择目标建筑群的方法"
WIND = "参数设置"
PRESETS = {"coarse": 1553, "normal": 1551, "fine": 1554, "custom": 1611}
DALI = "采光设置"
REFLECT = {"ceiling": 203, "floor": 204, "wall": 205, "balcony": 211, "outside": 206}
FIELDS = {
    DALI: {
        **{k: (ident, "Edit") for k, ident in REFLECT.items()},
        "grid_mm": (233, "Edit"),
        "offset_mm": (234, "Edit"),
        "city": (213, "ComboBox"),
        "zone": (200, "ComboBox"),
        "standard": (342, "ComboBox"),
        "precision": (231, "ComboBox"),
    },
    WIND: {
        k: (ident, "Edit")
        for k, ident in dict(
            arc_m=1478,
            max_m=1474,
            min_m=1475,
            surface_m=1480,
            far_m=1481,
            near_m=1483,
            offset_m=1487,
            height_m=1488,
            roughness_exponent=1486,
            iterations=1476,
        ).items()
    },
    SELECT: {"site_frame": (1556, "Button"), "wind_domain": (1558, "Button")},
    VENT: {"city": (213, "ComboBox"), "project": (1399, "Edit"), "number": (224, "Edit")},
    SUN: {
        "start": (1245, "Edit"),
        "end": (1246, "Edit"),
        "step_minutes": (1116, "Edit"),
        "required_minutes": (1047, "Edit"),
        "warning_minutes": (1048, "Edit"),
        "standard": (1244, "ComboBox"),
        "season": (1009, "ComboBox"),
    },
}
MODULES = {SUN: "SUN", VENT: "VENT", SELECT: "VENT", WIND: "VENT", DALI: "DALI"}
LIMITS = {
    DALI: {"grid_mm": (100, 2000), "offset_mm": (0, 1000)},
    WIND: {"iterations": (10, 5000)},
    VENT: {},
    SUN: {"step_minutes": (1, 30), "required_minutes": (1, 600), "warning_minutes": (0, 60)},
}
CAPTIONS = {
    DALI: {201: "居住建筑", 214: "公共建筑", 202: "工业建筑", 253: "特别网格", 344: "采光计算流程"},
    WIND: {
        1: "确定(&O)",
        2: "取消(&C)",
        1684: "最大网格尺寸(m)",
        1685: "最小网格尺寸(m)",
        1615: "地面糙度指数",
        1611: "自定义",
        1553: "粗略(高速)",
        1551: "一般(中速)",
        1554: "精细(低速)",
    },
    SELECT: {
        1: "确定(&O)",
        2: "取消(&C)",
        1556: "用总图框确定建筑群，自动确定风场范围",
        1558: "选择已有的风场范围，用风场范围确定建筑群",
    },
    VENT: {1762: "工程名称", 1763: "设计编号", 1766: "项目概况"},
    SUN: {1091: "开始时刻:", 1095: "结束时刻:", 1190: "计算间隔:"},
}
ROOT = b.BASE / "studies"
WM_GETTEXT, WM_SETTEXT, WM_COMMAND = 13, 12, 273


def validated(name, updates, previous=None):
    if name not in FIELDS:
        raise ValueError("未适配的窗口")
    values = {}
    for k, v in updates.items():
        if not isinstance(v, str):
            raise ValueError("请使用字符串")
        if name == SUN and k in ("start", "end"):
            if not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", v):
                raise ValueError("时间需要 HH:MM 格式")
        elif name == DALI and k in REFLECT:
            if not re.fullmatch(r"0(?:\.[0-9]{1,3})?|1(?:\.0{1,3})?", v):
                raise ValueError("反射比范围为 0 至 1")
        elif name == WIND and k in FIELDS[WIND] and k != "iterations":
            if not re.fullmatch(r"(?:0|[1-9][0-9]{0,2})(?:\.[0-9]{1,4})?", v):
                raise ValueError("请输入正的小数或整数")
            if not (0 < float(v) <= (1 if k == "roughness_exponent" else 200)):
                raise ValueError("超出试算范围 " + k)
        elif name in TITLES and k in ('wall_absorptance','roof_absorptance') and k in FIELDS[name]:
            if not re.fullmatch(r'0(?:\.[0-9]{1,3})?|1(?:\.0{1,3})?',v):
                raise ValueError('吸收系数需要在 0 到 1 之间')
        elif (name == VENT or name in TITLES) and k in ('project','number','owner','designer') and k in FIELDS[name]:
            if not re.fullmatch(r"[\u4e00-\u9fffA-Za-z0-9 ._()（）-]{0,48}", v) or v != v.strip():
                raise ValueError("工程名或设计编号格式错误")
        elif k in LIMITS[name]:
            lo, hi = LIMITS[name][k]
            if not re.fullmatch(r"0|[1-9][0-9]{0,4}", v) or not lo <= int(v) <= hi:
                raise ValueError(f"{k} 需要 {lo} 至 {hi} 的整数")
        else:
            raise ValueError("字段只读或未适配 " + k)
        values[k] = v
    if name == SUN and {"start", "end"} <= values.keys() and values["start"] >= values["end"]:
        raise ValueError("结束时刻须晚于开始时刻")
    if previous is not None:
        merged = {**previous, **values}
        if name == WIND and float(merged["min_m"]) > float(merged["max_m"]):
            raise ValueError("最小网格不能大于最大网格")
        if name == SUN and merged["start"] >= merged["end"]:
            raise ValueError("结束时刻须晚于开始时刻")
    return values


def api(hwnd, msg, wp=0, lp=0):
    # Only documented system messages to standard edit controls. Bound waits.
    f = ct.WinDLL("user32", use_last_error=True).SendMessageTimeoutW
    f.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM, wt.UINT, wt.UINT, ct.POINTER(ct.c_size_t)]
    f.restype = ct.c_ssize_t
    out = ct.c_size_t()
    if not f(hwnd, msg, wp, lp, 0x20, 5500, ct.byref(out)):
        raise RuntimeError("参数窗口未响应或已经关闭，请检查本机状态")
    return out.value


def read_text(ctrl):
    buf = ct.create_unicode_buffer(256)
    api(ctrl, WM_GETTEXT, len(buf), ct.addressof(buf))
    return buf.value


def dialog_handle(name, drawing):
    import win32gui as g
    import win32process as proc

    module = MODULES[name]
    path = h.case_path(module, drawing)
    targets = hosts(module)
    if len(targets) != 1:
        raise ValueError("需要唯一的对应斯维尔进程")
    pid = targets[0]
    windows = []

    def inspect(hwnd, _):
        if proc.GetWindowThreadProcessId(hwnd)[1] != pid or not g.IsWindowVisible(hwnd):
            return
        if g.GetClassName(hwnd) != "#32770" or g.GetWindowText(hwnd) != TITLES.get(name,name):
            return
        root = g.GetAncestor(hwnd, 3)
        if not root or root == hwnd or proc.GetWindowThreadProcessId(root)[1] != pid:
            return
        if not cad_binding.matches(module, path, pid, root):
            return
        if g.IsWindowEnabled(root) or not g.IsWindowEnabled(hwnd):
            return
        windows.append(hwnd)

    g.EnumWindows(inspect, None)
    if len(windows) != 1:
        raise ValueError("未匹配唯一业务窗口和测试图纸，请检查模块、DWG 路径与窗口标题")
    return windows[0], pid


def match(name, drawing):
    import win32gui as g
    import win32process as proc

    dialog, pid = dialog_handle(name, drawing)

    def item(ident):
        if name in TITLES:
            found=[]
            def scan(c,_):
                if g.IsWindowVisible(c) and g.GetDlgCtrlID(c)==ident and g.GetClassName(g.GetParent(c))=='#32770':
                    found.append(c)
            g.EnumChildWindows(dialog,scan,None)
            if len(found)!=1:raise ValueError('参数控件不唯一 '+str(ident))
            child=found[0]
        else:
            child = g.GetDlgItem(dialog, ident)
        if not child or not g.IsWindowVisible(child) or proc.GetWindowThreadProcessId(child)[1] != pid:
            raise ValueError("参数控件不存在或不可见")
        return child

    for ident, label in {1: "确定", 2: "取消", **CAPTIONS[name]}.items():
        if read_text(item(ident)).strip() != label:
            raise ValueError("窗口布局与已验证版本不符")
    ctrls = {}
    for k, (ident, kind) in FIELDS[name].items():
        ctrl = item(ident)
        if g.GetClassName(ctrl) != kind or (kind == "Edit" and g.GetWindowLong(ctrl, -16) & 0x20):
            raise ValueError("参数控件类型不匹配")
        ctrls[k] = ctrl
    if name in ROW_LABELS:
        labels = {}
        def caption(c, _):
            if g.IsWindowVisible(c) and g.GetClassName(c) == "Static" and g.GetDlgCtrlID(c) == -1:
                labels.setdefault(read_text(c).strip(), []).append(c)
        g.EnumChildWindows(dialog, caption, None)
        for field, label in ROW_LABELS[name].items():
            matches = labels.get(label, [])
            if len(matches) != 1 or g.GetParent(matches[0]) != g.GetParent(ctrls[field]):
                raise ValueError("参数字段标签不匹配")
            _, top, right, bottom = g.GetWindowRect(matches[0])
            left, y, _, end = g.GetWindowRect(ctrls[field])
            if right > left or max(top, y) >= min(bottom, end):
                raise ValueError("参数字段与标签不在同一行")
    return dialog, ctrls


def interact(name, drawing, updates, action="read", expected=None):
    import win32gui as g

    if action not in ("read", "test", "apply", "cancel"):
        raise ValueError("不支持的操作")
    if action in ("test", "apply") and not updates:
        raise ValueError("请提供实际参数")
    if updates and action in ("read", "cancel"):
        raise ValueError("此操作不接受写入值")
    validated(name, updates)
    dlg, ctrls = match(name, drawing)

    def guard():
        if match(name, drawing) != (dlg, ctrls):
            raise ValueError("窗口已切换，停止操作")

    def read():
        guard()
        return {k: read_text(ctrl).strip() for k, ctrl in ctrls.items()}

    before = read()
    if expected and any(before.get(k) != v for k, v in expected.items()):
        raise ValueError("现值与期望不符，停止操作")
    values = validated(name, updates, before)
    preset = None
    if name == WIND:
        active = [k for k, v in PRESETS.items() if api(g.GetDlgItem(dlg, v), 240) == 1]
        if len(active) != 1:
            raise ValueError("无法确认网格模式")
        preset = active[0]
        if set(values) - {"roughness_exponent"} and preset != "custom":
            guard()
            control = g.GetDlgItem(dlg, PRESETS["custom"])
            api(control, 245)  # BM_CLICK on the exact radio button only
            time.sleep(0.2)
            guard()
            if api(control, 240) != 1:
                raise ValueError("未进入自定义网格模式")
    for key in values:
        if not g.IsWindowEnabled(ctrls[key]) or g.GetWindowLong(ctrls[key], -16) & 0x800:
            raise ValueError("参数只读 " + key)
    for key, value in values.items():
        guard()
        buf = ct.create_unicode_buffer(value)
        if api(ctrls[key], WM_SETTEXT, 0, ct.addressof(buf)) != 1:
            raise ValueError("写入失败 " + key)
    if values:
        time.sleep(0.25)
    after = read()
    if after != {**before, **values}:
        raise ValueError("窗口回读与计划不一致，没有确认")
    result = dict(
        dialog=name,
        before=before,
        readback=after,
        action=action,
        native_verified=False,
        persisted=False,
        state="read",
    )
    if name == WIND:
        result.update(initial_preset=preset, custom=bool(api(g.GetDlgItem(dlg, 1611), 240)))
    if action != "read":
        guard()
        ident = 1 if action == "apply" else 2
        button = g.GetDlgItem(dlg, ident)
        if not g.IsWindowEnabled(button):
            raise ValueError("按钮不可用")
        g.PostMessage(dlg, WM_COMMAND, ident, button)
        for _ in range(40):
            if not g.IsWindow(dlg) or not g.IsWindowVisible(dlg):
                break
            time.sleep(0.1)
        else:
            raise ValueError("窗口未关闭，请检查软件提示，禁止盲目重试")
        result["state"] = {
            "test": "readback_then_cancelled",
            "apply": "accepted_pending_reopen",
            "cancel": "cancelled",
        }[action]
    return result


def _active_document(module, path):
    import win32com.client
    import win32process

    ids = hosts(module)
    if len(ids) != 1:
        raise ValueError("需要唯一的对应斯维尔进程")
    import pythoncom

    # Bind by the DWG moniker when several OEM profiles run simultaneously.
    rot = pythoncom.GetRunningObjectTable()
    ctx = pythoncom.CreateBindCtx(0)
    names = []
    blank = []
    for entry in rot:
        try:
            moniker = Path(entry.GetDisplayName(ctx, None))
            if moniker == path:
                names.append(entry)
            elif moniker == b.SUITE / (module + "2025") / "Drawing1.dwg":
                blank.append(entry)
        except pythoncom.com_error:
            continue
    if not names:
        names = blank
    if len(names) > 1:
        raise ValueError("工作副本绑定不唯一")
    if names:
        obj = rot.GetObject(names[0]).QueryInterface(pythoncom.IID_IDispatch)
        app = win32com.client.Dispatch(obj).Application
    else:
        app = win32com.client.GetActiveObject("ZwCAD.Application")
    if win32process.GetWindowThreadProcessId(int(app.HWND))[1] != ids[0]:
        raise ValueError("COM 指向另一模块，不派发")
    return app.ActiveDocument


def _shx_dialog(pid, hwnd, blank_child, previous=None):
    """Allow a single exact OEM missing-font prompt during our own Documents.Open."""
    import win32gui as g
    import win32process as wp
    if (not g.IsWindow(hwnd) or wp.GetWindowThreadProcessId(hwnd)[1] != pid
            or g.IsWindowEnabled(hwnd) or not cad_binding.opening_from(pid, hwnd, blank_child, previous)):
        return
    found = []
    def check(w, _):
        if (wp.GetWindowThreadProcessId(w)[1] == pid and g.GetClassName(w) == "#32770"
                and g.IsWindowVisible(w) and g.IsWindowEnabled(w) and g.GetAncestor(w, 3) == hwnd):
            found.append(w)
    g.EnumWindows(check, None)
    if len(found) != 1 or g.GetWindowText(found[0]) != "缺少 SHX 文件":
        return
    w, = found
    texts = {1: "为每个 SHX 文件指定替换文件", 2: "忽略缺少的 SHX 文件并继续",
             14014: "始终执行我的当前选择"}
    for i, caption in texts.items():
        c = g.GetDlgItem(w, i)
        if (not c or g.GetClassName(c) != "Button" or not g.IsWindowVisible(c)
                or not g.IsWindowEnabled(c) or read_text(c).splitlines()[:1] != [caption]):
            return
    if api(g.GetDlgItem(w, 14014), 240) == 0:
        return w


def _ignore_once(pid, hwnd, blank_child, window, stop, previous=None):
    """Revalidate the exact message and leave the remember-choice checkbox off."""
    import win32gui as g
    if (window and _shx_dialog(pid, hwnd, blank_child, previous) == window
            and not stop.is_set()):
        g.PostMessage(window, WM_COMMAND, 2, g.GetDlgItem(window, 2))
        return True
    return False


def _open_copy(app, path, ignore_missing_shx, warnings, previous=None):
    import threading
    import win32gui as g
    import win32process as wp
    stop = threading.Event()
    hwnd = int(app.HWND)
    pid = wp.GetWindowThreadProcessId(hwnd)[1]
    current = app.ActiveDocument
    child = int(current.HWND)
    if previous is None:
        if (current.Name != "Drawing1.dwg" or current.FullName or app.Documents.Count != 1
                or current.GetVariable("DBMOD")):
            raise ValueError("空白文档状态已改变，未打开图纸")
    elif Path(current.FullName) != previous or current.GetVariable("SDI") != 0:
        raise ValueError("前一个文档已改变或宿主处于单文档模式，停止打开")
    if (current.GetVariable("CMDACTIVE") or not cad_binding.opening_from(pid, hwnd, child, previous)
            or not g.IsWindowEnabled(hwnd)):
        raise ValueError("无法确认打开前的活动窗口，未打开图纸")
    if not ignore_missing_shx:
        app.Documents.Open(str(path))
        return

    def watch():
        while not stop.wait(.2):
            try:
                w = _shx_dialog(pid, hwnd, child, previous)
                if _ignore_once(pid, hwnd, child, w, stop, previous):
                    warnings.append("missing_shx")
                    return
            except Exception:
                return

    thread = threading.Thread(target=watch, daemon=True)
    thread.start()
    try:
        app.Documents.Open(str(path))
    finally:
        stop.set()
        thread.join(timeout=1)


def document(module, path, allow_blank=False, ignore_missing_shx=False, warnings=None):
    import pythoncom

    # During startup ROT may still resolve to the previously launched profile.
    # Retry only this read-only lookup. Open or send at most once.
    deadline = time.monotonic() + (12 if allow_blank else 0)
    while True:
        try:
            doc = _active_document(module, path)
            break
        except (ValueError, pythoncom.com_error) as exc:
            if isinstance(exc, ValueError) and str(exc) != "COM 指向另一模块，不派发":
                raise
            if time.monotonic() >= deadline:
                raise ValueError("COM 尚未绑定目标模块，未派发。请稍后重新检查。") from exc
            time.sleep(0.35)
    app = doc.Application
    if str(doc.GetVariable("CPROFILE")).upper() != module + "2025":
        raise ValueError("当前中望配置与目标模块不同，未切换图纸")
    if (
        allow_blank
        and not doc.FullName
        and doc.Name == "Drawing1.dwg"
        and app.Documents.Count == 1
        and not doc.GetVariable("DBMOD")
        and not doc.GetVariable("CMDACTIVE")
    ):
        _open_copy(app, path, ignore_missing_shx, warnings if warnings is not None else [])
        doc = app.ActiveDocument
    if (Path(doc.FullName) != path or doc.ReadOnly
            or str(doc.GetVariable("CPROFILE")).upper() != module + "2025"):
        raise ValueError("请核对对应模块和工作副本")
    return doc


COMMANDS = {SUN: "LJ_RZ_RZBZ", VENT: "LJ_V_GCSZ", WIND: "LJ_V_SWFC", DALI: "LJ_CG_CGSZ"}


for mod,(fields,captions) in PROFILES.items():
    alias=mod+'/工程设置'
    MODULES[alias]=mod
    FIELDS[alias]=fields
    CAPTIONS[alias]=captions
    COMMANDS[alias]=SETTINGS[mod]
    LIMITS[alias]={}


def capabilities(module):
    """Describe the installed menu and adapter contract, not this machine's simulation status."""
    from suite_profiles import REPORTS, report_route
    from sponge_profile import FIELDS as SPONGE_FIELDS
    m = b.module(module)
    actions = b.CAT[m]["actions"]
    dialogs = []
    for name, cmd in COMMANDS.items():
        if MODULES[name] != m:
            continue
        fields = FIELDS[name]
        modes = ["preview", "read", "test"]
        modes.extend(["submit"] if name == WIND else ["apply", "roundtrip"])
        dialogs.append(dict(dialog=name, title=TITLES.get(name, name), command=cmd,
                            menu_detected=cmd in actions, modes=modes,
                            writable=[k for k, (_, cls) in fields.items() if cls == "Edit"],
                            read_only=[k for k, (_, cls) in fields.items() if cls != "Edit"],
                            limits=LIMITS[name], region_mm=name == SUN))
    report_menu = report_route(m, actions)[0]
    calculation = report_route(m, actions, True)
    formats = ["excel","word"] if m == "BECH" else ["word"]
    # Only mark combinations with verified real reports, never just a matching menu.
    sampled = m in ("BECH", "PHES", "SPON", "BPV", "TERA", "BECS", "BESI", "ITES", "CEEB", "SEDU", "SUN")
    return dict(parameters=dialogs, expected_required_for=["apply", "roundtrip", "submit"],
                report=dict(command=REPORTS[m], menu_detected=report_menu["matched"],
                            menu=report_menu, calculation_route=calculation,
                            calculate_command=calculation[0]["command"] if calculation else None,
                            calculate_required=m == "PHES",
                            calculate_menu_detected=bool(calculation) and all(x["matched"] for x in calculation),
                            calculate_experimental=m in ("BPV", "CEEB", "SEDU"),
                            requires_noise_area_m2=m=="SEDU",
                            noise_scope="新副本，沿用已确认的矩形范围，20 米网格，离地 1.5 米" if m=="SEDU" else "",
                            requires_weather_site_for_calculation=m=="BPV",
                            continuous_bpv_sample=m=="BPV",
                            continuous_ceeb_sample=m=="CEEB",
                            continuous_sedu_sample=m=="SEDU",
                            sun_report_from_tables=m=="SUN",
                            sun_scope="需同一工作图中三张已完成统计的原生表，不重算" if m=="SUN" else "",
                            carbon_scope="公共建筑快速计算，独立新副本，保留原生能耗可选项" if m=="CEEB" else "",
                            sponge_overview={k: caption for k, (_, caption) in SPONGE_FIELDS.items()}
                            if m == "SPON" else {},
                            report_image_formats=["png", "jpeg", "bmp"],
                            formats=formats, sample_exports=formats if sampled else [],
                            pdf_via="WPS" if sampled else None,
                            evidence="sample_export" if sampled else "not_yet_verified"),
                note="sample_exports 为示例实测记录。当前副本请用 native_doctor 与具体任务的回执核验。")


def prior_report(module, path, after_report, *, artifact=False):
    """Only a terminal report or an explicitly dispatched artifact job can bind a prior tab."""
    import native_tasks as tasks

    r = tasks.read_state(ROOT, after_report, "artifacts.json" if artifact else "report.json")
    allowed = ("files_captured", "no_new_artifact", "blocked") if artifact else ("exported", "blocked")
    if artifact and (not r.get("sent") or r.get("command") not in b.CAT[module]["actions"]):
        raise ValueError("成果任务未派发或对应命令不可用")
    if (r.get("module") != module or r.get("state") not in allowed
            or not r.get("ended") or not r.get("host")):
        raise ValueError("上一任务未结束、无宿主记录或模块不一致")
    previous = h.case_path(module, r["drawing"])
    if previous.parent == path.parent or previous.name.casefold() == path.name.casefold():
        raise ValueError("下一份样图需要不同的目录和图名")
    if h.digest(previous) != r.get("drawing_sha256"):
        raise ValueError("上一任务的工作图已经改变，未打开下一份图纸")
    return r, previous


def open_following(module, path, after_report, expected_hash, ignore_missing_shx, notices, *, artifact=False):
    """Add a new tab without closing, saving, or modifying the previous document."""
    import native_tasks as tasks

    r, previous = prior_report(module, path, after_report, artifact=artifact)
    doc = tasks.idle_document(r["host"], module, previous)
    app = doc.Application
    with cad_binding.bound(module, previous, doc):
        existing = {int(d.HWND): str(d.FullName) for d in app.Documents}
        if (int(doc.HWND) not in existing or current_name_conflict(existing, path)
                or len(existing) != app.Documents.Count or doc.GetVariable("SDI") != 0):
            raise ValueError("同名图纸已打开或宿主不支持多文档，已停止")
        if h.digest(path) != expected_hash or h.digest(previous) != r["drawing_sha256"]:
            raise ValueError("图纸发生变化，已停止")
        if doc.GetVariable("DBMOD"):
            notices.append("previous_modified")
        _open_copy(app, path, ignore_missing_shx, notices, previous)
    tasks.same_host(r["host"], module)
    current = {int(d.HWND): str(d.FullName) for d in app.Documents}
    if (len(current) != len(existing) + 1 or not existing.items() <= current.items()
            or int(app.ActiveDocument.HWND) in existing or Path(app.ActiveDocument.FullName) != path):
        raise ValueError("未确认同一宿主新增正确图纸，保留窗口，不重新打开")
    tasks.idle_document(r["host"], module, path)


def existing_tab(module, path, digest, notices):
    """Activate only the second, identified work copy next to an untouched Drawing1."""
    import native_tasks as tasks

    host = tasks.pin(module, path)
    doc = _active_document(module, path)
    app = doc.Application
    tasks.same_host(host, module)
    if int(app.HWND) != host["hwnd"] or h.digest(path) != digest:
        raise ValueError("目标副本或宿主已变化，未切换标签")
    if doc.FullName and Path(doc.FullName) == path:
        tasks.idle_document(host, module, path)
        notices.append("already_active")
        return

    def pair():
        if app.Documents.Count != 2:
            raise ValueError("仅支持空白图与目标副本共两个标签，未切换")
        docs = [app.Documents.Item(i) for i in range(2)]
        known = {int(d.HWND): str(d.FullName) for d in docs}
        target = [d for d in docs if d.FullName and Path(d.FullName) == path and not d.ReadOnly]
        if len(known) != 2 or len(target) != 1 or known.get(int(doc.HWND)) != "":
            raise ValueError("未找到唯一可写的目标副本，未切换标签")
        return known, target[0]

    def untouched():
        current = app.ActiveDocument
        return (int(current.HWND) == int(doc.HWND) and not current.FullName and current.Name == "Drawing1.dwg"
                and not current.GetVariable("DBMOD") and not current.GetVariable("CMDACTIVE")
                and current.GetVariable("SDI") == 0
                and str(current.GetVariable("CPROFILE")).upper() == module + "2025"
                and cad_binding.blank_matches(host["pid"], host["hwnd"], int(current.HWND)))

    before, target = pair()
    if not untouched():
        raise ValueError("当前标签不是空闲且未改动的初始空白图，未切换")
    tasks.same_host(host, module)
    if (h.digest(path) != digest or pair()[0] != before or not untouched()
            or int(target.Application.HWND) != host["hwnd"] or Path(target.FullName) != path):
        raise ValueError("副本或标签发生变化，未切换")
    target.Activate()
    active = tasks.idle_document(host, module, path)
    if (pair()[0] != before or int(active.HWND) != int(target.HWND)
            or h.digest(path) != digest):
        raise ValueError("切换后未能复核目标标签，请检查窗口，未重试")
    notices.append("activated")
    if active.GetVariable("DBMOD"):
        notices.append("target_modified")


def current_name_conflict(existing, path):
    return any(Path(p).name.casefold() == path.name.casefold() for p in existing.values())


def prepare_interruption(profile, before, after):
    """Do not misdiagnose a disappeared/replaced CAD process as an authorization failure."""
    from cad_runtime import HINTS
    prior=before.get("pids",[])
    current=after.get("pids",[])
    state=after.get("state")
    changed=(len(prior)==1 and (prior!=current or
             (before.get("window",{}).get("main_hwnd") and after.get("window",{}).get("main_hwnd")
              and before["window"]["main_hwnd"]!=after["window"]["main_hwnd"])))
    if changed:
        lost=not current
        return dict(**profile,state="host_exited" if lost else "host_changed",
            previous_pids=prior,current_pids=current,retried=False,open_verified=False,
            reason=("打开副本期间中望进程已退出，未重发。请保留工作目录和锁文件，重查宿主，在新目录准备副本。"
                    if lost else "打开副本期间宿主已改变，未重发。请核对当前图纸和进程。"))
    if state in ("license_missing","license_disconnected","license_review","waiting_login","operator_required","missing_shx","dialog_open"):
        return dict(**profile,state=state,reason=HINTS[state],retried=False,open_verified=False)
    return None


def prepare(module, drawing, execute=False, ignore_missing_shx=False, after_report="", after_artifact="",
            activate_existing=False, expected_sha256=""):
    import native_tasks
    import subprocess
    import sys

    module = b.module(module)
    if module not in MODULES.values() and module not in SETTINGS:
        raise ValueError("没有适配该模块")
    path = h.case_path(module, drawing)
    profile = dict(module=module, drawing=str(path), native_verified=False, ignore_missing_shx=ignore_missing_shx)
    previous = path
    if after_report and after_artifact:
        raise ValueError("只能指定一个上一任务")
    prior = after_report or after_artifact
    if type(activate_existing) is not bool or (activate_existing and (prior or ignore_missing_shx)) or (expected_sha256 and not activate_existing):
        raise ValueError("切回已有标签不可与新开图纸、忽略字体或续接任务混用")
    if activate_existing:
        profile.update(open_mode="existing_tab", drawing_sha256=h.digest(path))
        if (execute or expected_sha256) and expected_sha256 != profile["drawing_sha256"]:
            raise ValueError("切回已有标签须传预览返回的目标图纸摘要")
    if prior:
        r, previous = prior_report(module, path, prior, artifact=bool(after_artifact))
        profile.update(open_mode="new_tab", drawing_sha256=h.digest(path))
        profile["after_artifact" if after_artifact else "after_report"] = prior
    if not execute:
        return dict(**profile, state="preview")
    with native_tasks.cad_lock(ROOT):
        from cad_runtime import doctor, launch, HINTS
        check = doctor(module, str(previous))["modules"][0]
        state = check["state"]
        if state in ("license_missing","license_review","waiting_login","operator_required"):
            return dict(**profile, state=state, reason=HINTS[state], dispatched=False)
        if state == "license_disconnected":
            import cad_notice

            cad_notice.persist(check["pids"][0])
            return dict(**profile, state=state, reason=HINTS[state], dispatched=False)
        if prior:
            if state not in ("ready", "loaded"):
                return dict(**profile, state=state, reason=HINTS[state])
            try:
                native_tasks.same_host(r["host"], module)
            except (ValueError, OSError):
                return dict(**profile, state="blocked", reason="上一任务宿主已改变，未打开图纸")
        if activate_existing and state not in ("ready", "loaded"):
            return dict(**profile, state=state, reason="目标模块未就绪，未启动或切换图纸", dispatched=False)
        if state == "not_running":
            method = launch(module)
            return dict(**profile, state="starting", launch_method=method,
                        note="已请求启动。用 native_doctor 查看进度，若软件提示登录请在软件内完成。")
        if state not in ("loaded", "ready", "module_not_ready"):
            return dict(**profile, state=state, reason=HINTS[state])
        if state == "module_not_ready" and (module in SETTINGS or "codex_package" in check["identities"]):
            return dict(**profile, state=state, reason=HINTS[state], missing_components=check["missing_components"])
        try:
            p = subprocess.run(
                [sys.executable, "-X", "utf8", str(Path(__file__).resolve()), "prepare", module, str(path),
                 "ignore_missing_shx" if ignore_missing_shx else "require_fonts",
                 *(["existing_tab", profile["drawing_sha256"]] if activate_existing else []),
                 *([prior, profile["drawing_sha256"]] if prior else []),
                 *(["artifact"] if after_artifact else [])],
                cwd=b.BASE,
                creationflags=subprocess.CREATE_NO_WINDOW,
                timeout=45,
                capture_output=True,
            )
            if not p.returncode:
                warnings = []
                if "missing_shx" in p.stdout.decode("utf8", "replace").splitlines():
                    warnings.append("本次忽略了缺失的 SHX。部分文字或符号可能不显示，出图前请补齐字体。")
                if "previous_modified" in p.stdout.decode("utf8", "replace").splitlines():
                    warnings.append("前一张测试图被中望标记为有改动，已保留原标签页，未保存或关闭。")
                if activate_existing:
                    seen = p.stdout.decode("utf8", "replace").splitlines()
                    if ("activated" in seen) == ("already_active" in seen):
                        return dict(**profile, state="unconfirmed", reason="未确认目标标签，未重发")
                    profile["switched"] = "activated" in seen
                    if "target_modified" in seen:
                        warnings.append("目标工作副本有未保存的改动，已保留。未执行保存、关闭或计算。")
                return dict(**profile, state="ready", warnings=warnings)
            stopped=prepare_interruption(profile,check,doctor(module,str(path))["modules"][0])
            if stopped:
                return stopped
            return dict(
                **profile,
                state="blocked",
                reason=p.stdout.decode("utf8", "replace").strip()[:160] or "请核对授权、当前图纸和模块依赖",
            )
        except subprocess.TimeoutExpired:
            stopped=prepare_interruption(profile,check,doctor(module,str(path))["modules"][0])
            if stopped:
                return stopped
            return dict(**profile, state="unconfirmed", reason="连接超时，未重发，请检查登录或插件提示")


def attach(module, path, ignore_missing_shx=False, warnings=None):
    import psutil
    import native_tasks
    from cad_runtime import HINTS, check_session

    (pid,) = hosts(module)
    unavailable = check_session(pid, path)
    if unavailable:
        raise native_tasks.HostUnavailable(unavailable, HINTS[unavailable])

    doc = document(module, path, True, ignore_missing_shx, warnings)
    if doc.GetVariable("CMDACTIVE"):
        raise ValueError("CAD 正忙")
    if hosts(module) != [pid]:
        raise ValueError("宿主进程已切换，未重发指令")
    required = {"SUN": "Sunlight", "DALI": "DaliSet", "VENT": "Vent","SPON":"Sponge","BPV":"Sunlight","TERA":"Tera","SEDU":"Sound"}.get(module,"SetBECS")
    target = b.SUITE / (module + "2025") / "SysZ21X64" / ("swr_" + required + ".zrx")

    def loaded(file):
        return any(Path(obj.path) == file for obj in psutil.Process(pid).memory_maps())

    if loaded(target):
        return
    if module in SETTINGS or not loaded(target.parent/"swr_StartUp.zrx"):
        raise ValueError("未确认对应模块正常启动，请先检查软件登录和授权")
    dll = b.BASE / "native/GBSParameters.dll"
    if not dll.is_file() or dll.resolve() != dll or '"' in str(dll):
        raise ValueError("请编译参数插件")
    if not loaded(dll):
        doc.SendCommand('(command "_NETLOAD" "' + dll.as_posix() + '")\n')
        time.sleep(0.5)
    if not loaded(dll):
        raise ValueError("未确认插件已加载")
    doc = document(module, path)
    if doc.GetVariable("CMDACTIVE"):
        raise ValueError("CAD 正忙")
    doc.SendCommand("GBSDEPS05\n")
    if not loaded(target):
        raise ValueError("业务模块未加载，请确认版本与登录")


def worker(path, dialog):
    doc = document(MODULES[dialog], path)
    if doc.GetVariable("CMDACTIVE"):
        raise ValueError("CAD 正忙")
    doc.SendCommand(COMMANDS[dialog] + "\n")


def open_read(name, path, values, action, expected, submit=False):
    module = MODULES[name]
    doc = document(module, path)
    if doc.GetVariable("CMDACTIVE"):
        raise ValueError("已有活动命令，保留现场")
    with cad_binding.bound(module, path, doc):
        return _read_bound(doc, name, path, values, action, expected, submit)


def _read_bound(doc, name, path, values, action, expected, submit):
    import subprocess
    import sys

    # The app can block the COM caller until the modal dialog closes.
    with subprocess.Popen(
        [sys.executable, "-X", "utf8", str(Path(__file__).resolve()), name, str(path)],
        cwd=b.BASE,
        creationflags=subprocess.CREATE_NO_WINDOW,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    ) as proc:
        try:
            selected = False
            for _ in range(390):
                time.sleep(0.15)
                try:
                    match(name, path)
                    break
                except (ValueError, RuntimeError):
                    if proc.poll() not in (None, 0):
                        raise RuntimeError("调用 CAD 参数命令失败")
                    if name == WIND and not selected:
                        try:
                            dlg, radios = match(SELECT, path)
                        except (ValueError, RuntimeError):
                            continue
                        import win32gui as g

                        if api(radios["site_frame"], 240) != 1:
                            interact(SELECT, path, {}, "cancel")
                            raise ValueError("仅适配默认总图框分支")
                        g.PostMessage(dlg, WM_COMMAND, 1, g.GetDlgItem(dlg, 1))
                        selected = True
            else:
                raise RuntimeError("未看到目标参数窗口，不重发。检查模块与授权状态。")
            time.sleep(0.35)
            try:
                record = interact(name, path, values, action, expected)
            except Exception:
                # Only dismiss the exact, newly opened, verified business dialog.
                try:
                    interact(name, path, {}, "cancel")
                except Exception:
                    pass
                raise
            if submit:
                record["state"] = "submitted_unverified"
                return record
            proc.wait(timeout=6)
            if proc.returncode:
                raise RuntimeError("CAD 命令返回异常")
            for _ in range(20):
                if not doc.GetVariable("CMDACTIVE"):
                    break
                time.sleep(0.1)
            else:
                raise RuntimeError("CAD 命令尚未退出")
            return record
        finally:
            if proc.poll() is None:
                proc.terminate()  # our own COM client only


def operate(name, drawing, values, mode, expected=None, region_mm=None):
    import native_tasks as tasks

    if mode not in ("preview", "read", "test", "apply", "submit", "roundtrip"):
        raise ValueError("操作类型错误")
    if name not in COMMANDS:
        raise ValueError("未适配的参数命令")
    if mode == "submit" and name != WIND:
        raise ValueError("仅室外风场支持 submit")
    if name == WIND and mode in ("apply", "roundtrip"):
        raise ValueError("风场确认会启动计算，请使用 test 试填或 submit 提交")
    if region_mm is not None:
        if name != SUN or mode not in ("roundtrip", "preview"):
            raise ValueError("仅日照 roundtrip 支持区域")
        if (
            len(region_mm) != 4
            or any(type(x) != int or abs(x) > 10000000 for x in region_mm)
            or not 0 < region_mm[2] - region_mm[0] <= 150000
            or not 0 < region_mm[3] - region_mm[1] <= 150000
        ):
            raise ValueError("请输入毫米坐标 [xmin,ymin,xmax,ymax]，试算限每边 150 米")
    if mode == "read" and values:
        raise ValueError("只读模式不接受参数")
    if mode in ("apply", "test", "submit", "roundtrip") and not values:
        raise ValueError("缺少写入值")
    validated(name, values)
    if expected is not None and not set(expected) <= set(FIELDS[name]):
        raise ValueError("核对字段名有误")
    if expected:
        validated(name, {k: v for k, v in expected.items() if FIELDS[name][k][1] == "Edit"})
        for k, v in expected.items():
            if FIELDS[name][k][1] != "Edit":
                h.clean(v)
    module = MODULES[name]
    path = h.case_path(module, drawing)
    result = dict(
        dialog=name,
        mode=mode,
        module=module,
        command=COMMANDS[name],
        drawing=str(path),
        values=values,
        region_mm=region_mm,
        native_verified=False,
        persisted=False,
        fields=list(FIELDS[name]),
        expected=expected,
        limits=LIMITS[name],
        scope="仅当前命令的参数框，标准可能由多个图纸共享。",
    )
    if mode == "preview":
        return result
    with tasks.cad_lock(ROOT):
        try:
            host = tasks.pin(module, path)
        except tasks.HostUnavailable as exc:
            return exc.result(result)
        tasks.idle_document(host,module,path)
        return exchange(result, path)


def exchange(result, path):
    name = result["dialog"]
    mode = result["mode"]
    values = result["values"]
    out = ROOT / uuid.uuid4().hex
    out.mkdir()
    result.update(
        run=out.name,
        state="pending",
        record=str(out / "parameters.json"),
        time=time.time(),
        dwg_sha256=h.digest(path),
    )
    def save():
        b.save(out / "parameters.json", result)

    save()
    try:
        if mode in ("apply", "submit", "roundtrip") and not set(values) <= set(result["expected"] or {}):
            raise ValueError("确认前请先读现值，expected 必须包含所有待改参数")
        if mode == "roundtrip":
            trial(result, path, save)
            return result
        if mode == "submit":
            prior = vent_native.folders(path)
        action = {"read": "cancel", "submit": "apply"}.get(mode, mode)
        first = open_read(name, path, values, action, result["expected"], submit=mode == "submit")
        if name == WIND:
            result.update(initial_preset=first["initial_preset"], custom=first["custom"])
        result.update(before=first["before"], readback=first["readback"], state=first["state"])
        save()
        if mode == "submit":
            vent_native.collect(path, prior, result)
            save()
            return result
        if mode != "read":
            reopened = open_read(name, path, {}, "cancel", None)
            check = reopened["before"]
            if name == WIND:
                result.update(reopened_preset=reopened["initial_preset"])
                if reopened["initial_preset"] != first["initial_preset"]:
                    raise ValueError("取消后网格模式变化")
            wanted = first["readback"] if mode == "apply" else first["before"]
            result.update(
                reopened=check, verified=(check == wanted), persisted=(mode == "apply" and check == wanted)
            )
            result["state"] = "reopened_match" if result["verified"] else "reopened_mismatch"
        else:
            result["state"] = "read"
        save()
        return result
    except Exception as exc:
        if result.get("state") != "restore_conflict":
            result.update(state="blocked", reason=str(exc))
        save()
        return result


def sun_region(path, rect):
    import subprocess
    import sys

    doc = document("SUN", path)
    if doc.GetVariable("CMDACTIVE") or int(doc.GetVariable("INSUNITS")) != 4:
        raise ValueError("需要空闲的毫米图纸")
    prior = doc.ModelSpace.Count
    command = "LJ_RZ_QYFX"

    def active():
        if Path(doc.Application.ActiveDocument.FullName) != path:
            raise ValueError("已经切换图纸")
        return doc.GetVariable("CMDNAMES")

    with subprocess.Popen(
        [sys.executable, "-X", "utf8", str(Path(__file__).resolve()), "region", str(path)],
        cwd=b.BASE,
        creationflags=subprocess.CREATE_NO_WINDOW,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    ) as child:
        try:
            for _ in range(40):
                if active() == command:
                    break
                time.sleep(0.2)
            else:
                raise RuntimeError("区域分析未启动")
            x, y, u, v = rect
            for arg, pattern in [
                ("_ALL", r"LJ_RZ_QYFX|选择遮挡物"),
                ("", r"找到\s*[1-9]\d*\s*个"),
                (f"{x},{y}", r"选择遮挡物"),
                (f"{u},{v}", r"窗口的第一点"),
            ]:
                time.sleep(0.45)
                if active() != command or not re.search(pattern, doc.GetVariable("LASTPROMPT")):
                    raise RuntimeError("区域分析提示与实测版本不符")
                doc.SendCommand(arg + "\n")
            child.wait(90)
            if active() or child.returncode:
                raise RuntimeError("区域分析未正常退出")
            count = doc.ModelSpace.Count
            if count <= prior:
                raise RuntimeError("未发现新增结果")

            def label(index):
                obj = doc.ModelSpace.Item(index)
                if obj.Layer != "日-结果" or obj.ObjectName != "AcDbText":
                    raise RuntimeError("未确认新增的日照文字")
                return dict(handle=obj.Handle, text=obj.TextString)

            return dict(added_entities=count - prior, first=label(prior), last=label(count - 1))
        finally:
            if child.poll() is None:
                try:
                    if active() == command:
                        doc.SendCommand("\x03")
                finally:
                    child.terminate()


def trial(result, path, save):
    name = result["dialog"]
    vals = result["values"]
    original = open_read(name, path, {}, "cancel", result["expected"])["before"]
    restore = validated(name, {k: original[k] for k in vals}, original)
    wanted = {**original, **vals}
    result.update(before=original, state="pending_change", restored=False)
    save()
    actual = None
    try:
        first = open_read(name, path, vals, "apply", original)
        result.update(readback=first["readback"], state="accepted_pending_reopen")
        save()
        actual = open_read(name, path, {}, "cancel", None)["before"]
        result.update(reopened=actual, verified=actual == wanted)
        if actual == wanted and result.get("region_mm"):
            result.update(state="calculating")
            save()
            result["region"] = sun_region(path, result["region_mm"])
    finally:
        current = actual if actual is not None and not result.get("region_mm") else open_read(name, path, {}, "cancel", None)["before"]
        if current == wanted and current != original:
            open_read(name, path, restore, "apply", wanted)
            current = open_read(name, path, {}, "cancel", None)["before"]
        result.update(restored=current == original, final=current)
        if current != original:
            result.update(state="restore_conflict", reason="窗口现值已变化，保留现值，请复核")
        else:
            result.update(state="restored" if result.get("verified") else "verification_failed")
        save()


if __name__ == "__main__":
    import sys

    key = sys.argv[1]
    if key == "region":
        d = document("SUN", h.case_path("SUN", sys.argv[2]))
        if d.GetVariable("CMDACTIVE"):
            sys.exit(1)
        d.SendCommand("LJ_RZ_QYFX\n")
    elif key == "prepare":
        try:
            notices = []
            module = b.module(sys.argv[2])
            path = h.case_path(module, sys.argv[3])
            ignore = sys.argv[4] == "ignore_missing_shx"
            if len(sys.argv) == 7 and sys.argv[5] == "existing_tab":
                import pythoncom
                try:
                    existing_tab(module, path, sys.argv[6], notices)
                except pythoncom.com_error as exc:
                    raise ValueError("无法确认标签切换，未重发。CAD COM 返回 0x%08X" % (exc.hresult & 0xffffffff)) from None
            elif len(sys.argv) == 7 or (len(sys.argv) == 8 and sys.argv[7] == "artifact"):
                open_following(module, path, sys.argv[5], sys.argv[6], ignore, notices, artifact=len(sys.argv) == 8)
            elif len(sys.argv) == 5:
                attach(module, path, ignore, notices)
            else:
                raise ValueError("打开参数异常，未打开图纸")
            for notice in notices:
                print(notice)
        except ValueError as e:
            print(e)
            sys.exit(1)
    else:
        worker(h.case_path(MODULES[key], sys.argv[2]), key)
