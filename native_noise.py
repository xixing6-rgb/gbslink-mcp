"""Bound SEDU 2025 outdoor noise solver support. No global keys or coordinate input."""

from __future__ import annotations

import re
import time
from pathlib import Path

import psutil

import bridge as b
import cad_binding
import handoff as h
import native_tasks as tasks

CALC = "LJ_ZS_ZSJS"
KERNEL = "NoriseCalKernal.exe"
TITLE = "场地环境噪声计算（北京绿建软件股份有限公司）"
OPTIONS = {1017: ("平面网格", 1), 1018: ("命名建筑物", 1), 1022: ("精算▲", 1), 1023: ("粗算△", 0)}


def _host(rec, kernel=None):
    import cad_runtime

    if rec["module"] != "SEDU" or rec["command"] != CALC or b.CAT["SEDU"]["actions"].get(CALC) != "噪声计算":
        raise ValueError("仅处理 SEDU 噪声计算")
    host = rec["host"]
    tasks.same_host(host, "SEDU")
    path = h.case_path("SEDU", rec["drawing"])
    if kernel:
        import noise_input

        if (
            _kernel(rec) != kernel
            or kernel != rec.get("kernel_identity")
            or noise_input.read(rec, kernel) != rec.get("noise_input")
            or h.digest(path) != rec["drawing_sha256"]
        ):
            raise ValueError("噪声求解输入、图纸或进程已变化")
    info = cad_runtime.window_state(host["pid"], path)
    if (
        any(info.get(key) for key in ("login", "protected", "license_disconnected", "license_missing"))
        or info.get("main_hwnd") != host["hwnd"]
        or not (
            cad_binding.matches("SEDU", path, host["pid"], host["hwnd"])
            or kernel
            and _kernel(rec) == kernel
            and cad_binding.waiting_on_noise_kernel(
                path,
                host["pid"],
                host["hwnd"],
                rec.get("noise_mdi"),
            )
        )
    ):
        raise ValueError("未核实噪声计算原图与宿主")
    return path, host


def _kernel(rec):
    base = b.SUITE / "SEDU2025" / "Noise" / KERNEL
    if base.resolve() != base or not base.is_file():
        raise ValueError("噪声计算程序路径异常")
    parent = psutil.Process(rec["host"]["pid"])
    allowed = []
    for child in parent.children(recursive=False):
        try:
            if child.name().casefold() != KERNEL.casefold():
                continue
            if (
                Path(child.exe()) != base
                or child.create_time() < rec["sent"] - 0.1
                or child.ppid() != parent.pid
            ):
                raise ValueError("噪声进程并非本次启动")
            allowed.append((child.pid, child.create_time()))
        except psutil.NoSuchProcess:
            continue
    if len(allowed) > 1:
        raise ValueError("有多个噪声计算进程")
    return allowed[0] if allowed else None


def _windows(pid):
    import win32gui as g
    import win32process as wp

    wins = []

    def visit(win, _):
        if (
            wp.GetWindowThreadProcessId(win)[1] == pid
            and g.IsWindowVisible(win)
            and g.GetClassName(win) == "#32770"
        ):
            wins.append(win)

    g.EnumWindows(visit, None)
    if len(wins) != 1 or not g.IsWindowEnabled(wins[0]) or g.GetWindowText(wins[0]) != TITLE:
        return None
    return wins[0]


def _item(win, i, kind, label=None):
    import win32gui as g

    import native_params as n

    c = g.GetDlgItem(win, i)
    if (
        not c
        or g.GetParent(c) != win
        or g.GetClassName(c) != kind
        or not g.IsWindowVisible(c)
        or not g.IsWindowEnabled(c)
        or (g.GetDlgCtrlID(c) & 65535) != i
        or label is not None
        and n.read_text(c) != label
    ):
        raise ValueError("噪声计算控件与预期不符")
    return c


def solver(rec):
    import native_params as n

    process = _kernel(rec)
    if not process:
        return None
    path, host = _host(rec, process)
    win = _windows(process[0])
    if not win:
        return None
    for i, (label, expected) in OPTIONS.items():
        if n.api(_item(win, i, "Button", label), 240) != expected:
            raise ValueError("噪声计算选项有变化")
    autoclose = n.api(_item(win, 1019, "Button", "计算后关闭"), 240)
    if autoclose not in (0, 1):
        raise ValueError("噪声计算完成选项不确定")
    start = _item(win, 1006, "Button", "计算")
    _item(win, 2, "Button", "取消")
    message = n.read_text(_item(win, 1015, "RichEdit20W"))
    match = re.search(r"平面网格点间距\[([0-9.]+)\]米\s+距地面高度\[([0-9.]+)\]米", message)
    if (
        not match
        or "计算参数" not in message
        or "计算模型" not in message
        or "立面网格点间距[3]米" not in message
    ):
        raise ValueError("未确认噪声原生网格及模型")
    if (float(match[1]), float(match[2])) != (20, 1.5):
        raise ValueError("噪声网格与已实测样例不同")
    mdi = cad_binding.active_child(host["pid"], host["hwnd"])
    if (mdi and mdi != rec["noise_mdi"]) or h.digest(path) != rec["drawing_sha256"]:
        raise ValueError("噪声计算图纸已变化")
    return (process, win, start, rec["noise_mdi"], autoclose)


def start_solver(folder, rec, target):
    import win32gui as gui

    from native_params import WM_COMMAND

    if not target or solver(rec) != target:
        raise ValueError("噪声求解窗口或模型已切换")
    (folder / "sound-solver.once").touch(exist_ok=False)
    gui.PostMessage(target[1], WM_COMMAND, 1006, target[2])


def completed(rec, process):
    import ctypes as ct

    import native_params as n

    if _kernel(rec) != process or not process:
        return None
    win = _windows(process[0])
    if not win:
        return None
    import win32gui as g

    ctrl = g.GetDlgItem(win, 1006)
    if not ctrl or not g.IsWindowEnabled(ctrl) or n.read_text(ctrl) != "关闭":
        return None
    close = _item(win, 1006, "Button", "关闭")
    status = _item(win, 1015, "RichEdit20W")
    length = n.api(status, 14)
    if not 0 < length < 4096:
        raise ValueError("噪声求解摘要长度异常")
    buf = ct.create_unicode_buffer(4097)
    n.api(status, n.WM_GETTEXT, len(buf), ct.addressof(buf))
    match = re.search(r"计算完成，共用时：(\d{1,5}) 秒\s*$", buf.value)
    if not match or "计算开始时间" not in buf.value or any(x in buf.value for x in ("失败", "错误", "中断")):
        raise ValueError("噪声求解器未报告计算完成")
    return win, close, int(match[1])


def finish_solver(folder, rec, process, done):
    import win32gui as gui

    from native_params import WM_COMMAND

    path, _ = _host(rec, process)
    if (
        not done
        or not (folder / "sound-solver.once").is_file()
        or h.digest(path) != rec["drawing_sha256"]
        or completed(rec, process) != done
    ):
        raise ValueError("噪声求解记录或结束窗口改变")
    (folder / "sound-finished.once").touch(exist_ok=False)
    gui.PostMessage(done[0], WM_COMMAND, 1006, done[1])


def display(rec):
    import native_params as n
    import native_report as report

    path, host = _host(rec)
    w, title = report.form("SEDU", path)
    if not w or title != "显示设置":
        return None
    yes = _item(w, 1, "Button", "确定")
    _item(w, 2, "Button", "取消")
    values = {}
    for i, label in (
        (256, "昼"),
        (257, "夜"),
        (320, "平面"),
        (322, "建筑物"),
        (324, "计算后不显示此窗口"),
        (325, "计算后不显示彩图"),
    ):
        values[i] = n.api(_item(w, i, "Button", label), 240)
    if values[256] + values[257] != 1 or not values[322] or values[324] or values[325]:
        raise ValueError("请核对显示时段、建筑物和彩图设置")
    msg = n.read_text(_item(w, 327, "Static"))
    q = re.search(r"输出点数\[(\d{1,7})\]个", msg)
    if not q or not int(q[1]) or "不标注DWG结果" not in msg:
        raise ValueError("未识别噪声输出点数")
    mdi = cad_binding.active_child(host["pid"], host["hwnd"])
    if not mdi:
        raise ValueError("未核实噪声图纸窗口")
    return w, yes, mdi, int(q[1]), "day" if values[256] else "night", bool(values[320])


def draw(folder, rec, target):
    import win32gui as gui

    from native_params import WM_COMMAND

    if not target or not (folder / "sound-finished.once").is_file() or display(rec) != target:
        raise ValueError("噪声显示设置或图纸已经改变")
    (folder / "sound-draw.once").touch(exist_ok=False)
    gui.PostMessage(target[0], WM_COMMAND, 1, target[1])


def colour(rec):
    import native_params as n
    import native_report as report

    p, host = _host(rec)
    w, title = report.form("SEDU", p)
    if not w or title.casefold() != f"【{p.stem}】场地噪声彩图".casefold():
        return None
    save = _item(w, 1394, "Button", "存图")
    _item(w, 354, "Button", "计算参数")
    period = [n.api(_item(w, i, "Button", label), 240) for i, label in ((256, "昼"), (257, "夜"))]
    mdi = cad_binding.active_child(host["pid"], host["hwnd"])
    if not mdi or sum(period) != 1:
        raise ValueError("噪声彩图的图纸或时段无法核对")
    return w, save, mdi, "day" if period[0] else "night"


def request_map(folder, rec, target):
    import win32gui as gui

    from native_params import WM_COMMAND

    if not target or not (folder / "sound-draw.once").is_file() or colour(rec) != target:
        raise ValueError("噪声彩图未绑定本次计算")
    (folder / ("sound-map-" + target[3] + ".once")).touch(exist_ok=False)
    gui.PostMessage(target[0], WM_COMMAND, 1394, target[1])


def map_path(path, period):
    if period not in ("day", "night"):
        raise ValueError("未知时段")
    result = path.parent / ("Noise-" + period + ".bmp")
    if result.resolve() != result or result.exists() or len(str(result)) > 235:
        raise ValueError("噪声图已经存在或目标路径异常，不覆盖")
    return result


def default_map_name(value, stem, period, started):
    from datetime import datetime

    if period not in ("day", "night"):
        return False
    label = "昼间" if period == "day" else "夜间"
    prefix = re.escape(stem) + "_噪声分析彩图_" + label
    m = re.fullmatch(
        prefix + r"_([0-9]{4}-[0-9]{1,2}-[0-9]{1,2}_[0-9]{1,2}-[0-9]{1,2}-[0-9]{1,2})\.bmp", value, re.I
    )
    if not m:
        return False
    try:
        stamp = datetime.strptime(m[1], "%Y-%m-%d_%H-%M-%S").timestamp()
    except (ValueError, OSError, OverflowError):
        return False
    return started - 3 <= stamp <= time.time() + 3


def save_panel(rec, target, *, filled=False):
    import win32gui as g
    import win32process

    import native_params as n
    import native_report as report

    path, host = _host(rec)
    win, title = report.form("SEDU", path)
    if not win or title != "另存为":
        return None
    owner, _, mdi, period = target
    if (
        g.GetWindow(win, 4) != owner
        or g.IsWindowEnabled(owner)
        or g.GetAncestor(win, 3) != host["hwnd"]
        or win32process.GetWindowThreadProcessId(owner)[1] != host["pid"]
        or g.GetWindowText(owner).casefold() != f"【{path.stem}】场地噪声彩图".casefold()
        or cad_binding.active_child(host["pid"], host["hwnd"]) != mdi
    ):
        raise ValueError("另存为窗口不属于当前场地噪声彩图")
    ok = _item(win, 1, "Button", "保存(&S)")
    _item(win, 2, "Button", "取消")
    edits = []
    kinds = []

    def check(c, _):
        if not (g.IsWindowVisible(c) and g.IsWindowEnabled(c)):
            return
        if (
            g.GetClassName(c) == "Edit"
            and (g.GetDlgCtrlID(c) & 65535) == 1001
            and g.GetClassName(g.GetParent(c)) == "ComboBox"
        ):
            edits.append(c)
        if g.GetClassName(c) == "ComboBox" and n.read_text(c).strip() == "图片文件(*.bmp)":
            kinds.append(c)

    g.EnumChildWindows(win, check, None)
    if len(edits) != 1 or len(kinds) != 1:
        raise ValueError("未确认 BMP 文件名框和格式")
    dest = map_path(path, period)
    value = n.read_text(edits[0])
    match = (
        (value == str(dest)) if filled else default_map_name(value, path.stem, period, rec["noise_started"])
    )
    if not match:
        raise ValueError("存图默认名称、时段或回读有误")
    return win, edits[0], ok, dest


def write_map(folder, rec, target, panel):
    import ctypes as ct

    import native_params as n

    if (
        not panel
        or not (folder / ("sound-map-" + target[3] + ".once")).is_file()
        or save_panel(rec, target) != panel
    ):
        raise ValueError("噪声存图窗口或图纸已切换")
    win, ctrl, ok, dest = panel
    value = ct.create_unicode_buffer(str(dest))
    if n.api(ctrl, n.WM_SETTEXT, 0, ct.addressof(value)) != 1:
        raise ValueError("噪声图文件名回读不符")
    time.sleep(0.65)
    commit_map(folder, rec, target, panel)


def commit_map(folder, rec, target, panel):
    import win32gui as gui

    import native_params as n

    if (
        not panel
        or not (folder / ("sound-map-" + target[3] + ".once")).is_file()
        or save_panel(rec, target, filled=True) != panel
    ):
        raise ValueError("噪声彩图文件名或窗口回读不符")
    win, _, ok, _ = panel
    (folder / ("sound-write-" + target[3] + ".once")).touch(exist_ok=False)
    gui.PostMessage(win, n.WM_COMMAND, 1, ok)


def select_map(folder, rec, previous, period):
    import native_params as n

    if not previous or previous != colour(rec) or period not in ("day", "night") or previous[3] == period:
        raise ValueError("噪声彩图页或时段已切换")
    i, label = (256, "昼") if period == "day" else (257, "夜")
    radio = _item(previous[0], i, "Button", label)
    (folder / ("sound-select-" + period + ".once")).touch(exist_ok=False)
    n.api(radio, 245)  # BM_CLICK on the verified time-period radio.


def leave_colour(folder, rec, target):
    import win32gui as gui

    p = h.case_path("SEDU", rec["drawing"])
    if not target or target != colour(rec):
        raise ValueError("噪声彩图窗口已切换")
    images = [p.with_name("Noise-" + x + ".bmp") for x in ("day", "night")]
    if any(t.resolve() != t or not t.is_file() or t.stat().st_mtime < rec["sent"] - 2 for t in images):
        raise ValueError("未找到本次昼夜彩图")
    if not all((folder / ("sound-write-" + x + ".once")).is_file() for x in ("day", "night")):
        raise ValueError("缺少昼夜存图回执")
    (folder / "sound-map-close.once").touch(exist_ok=False)
    gui.PostMessage(target[0], 16, 0, 0)


def range_value(message):
    from decimal import Decimal

    import noise_data

    found = re.fullmatch(
        r"计算范围：([0-9]{1,3}(?:\.[0-9]{1,2})?)万㎡\s+注：总图框内的可见模型均参与计算", message.strip()
    )
    if not found:
        raise ValueError("未识别场地噪声计算范围")
    return noise_data.area_input(int(Decimal(found[1]) * 10_000))


def previous_area(rec):
    import win32gui as g

    import native_params as n
    import native_report as report

    path, host = _host(rec)
    win, title = report.form("SEDU", path)
    if not win or title != "使用上次范围":
        return None
    if g.GetAncestor(win, 3) != host["hwnd"]:
        raise ValueError("声环境范围与主窗口不匹配")
    yes = _item(win, 6, "Button", "是(&Y)")
    _item(win, 7, "Button", "否(&N)")
    matches = []

    def visit(c, _):
        if (
            g.GetParent(c) == win
            and g.IsWindowVisible(c)
            and g.GetClassName(c) == "Static"
            and (g.GetDlgCtrlID(c) & 65535) == 65535
        ):
            v = n.read_text(c)
            if v.startswith("计算范围："):
                matches.append(range_value(v))

    g.EnumChildWindows(win, visit, None)
    mdi = cad_binding.active_child(host["pid"], host["hwnd"])
    if matches != [rec["noise_area_m2"]] or not mdi or mdi != rec["noise_mdi"]:
        raise ValueError("声环境上次范围不等于指定面积或当前图纸已切换")
    return win, yes, mdi, matches[0]


def accept_area(folder, rec, target):
    import win32gui as g

    from native_params import WM_COMMAND

    if (
        not target
        or not (folder / "sound-send.once").is_file()
        or previous_area(rec) != target
        or _kernel(rec)
    ):
        raise ValueError("噪声范围提示、图纸或计算进程已切换")
    (folder / "sound-area.once").touch(exist_ok=False)
    g.PostMessage(target[0], WM_COMMAND, 6, target[1])


def send(out, record):
    import native_report as report
    import noise_data

    if (
        record.get("module") != "SEDU"
        or record.get("calculate") is not True
        or record.get("command") != "LJ_ZS_ZSBG"
        or report.config("SEDU", True) != record["command"]
        or record.get("report_phase") != "noise_start"
    ):
        raise ValueError("声环境计算未获确认")
    path = h.case_path("SEDU", record["drawing"])
    noise_data.area_input(record["noise_area_m2"])
    doc = tasks.idle_document(record["host"], "SEDU", path)
    if (
        h.digest(path) != record.get("drawing_sha256")
        or int(doc.HWND) != record["noise_mdi"]
        or doc.GetVariable("DBMOD")
        or _kernel({**record, "sent": record["noise_started"]})
    ):
        raise ValueError("噪声原图有改动、进程或窗口不符")
    noise_data.require_empty(path)
    with cad_binding.bound("SEDU", path, doc):
        (out / "sound-send.once").touch(exist_ok=False)
        doc.SendCommand(CALC + "\n")


def check_stages(out, rec, path):
    import noise_data

    keys = (
        "send",
        "area",
        "solver",
        "finished",
        "draw",
        "map-day",
        "write-day",
        "map-night",
        "write-night",
        "map-close",
    )
    marks = [out / ("sound-" + k + ".once") for k in keys]
    if any(not p.is_file() or p.resolve() != p for p in marks):
        raise ValueError("声环境阶段不完整")
    digests, summary, _ = noise_data.read_sources(path, rec["noise_started"], rec["noise_area_m2"])
    if digests != rec["noise_sources"] or summary != rec["noise_summary"]:
        raise ValueError("声环境原始数据已改变，未调用报告")


def ready_colour(case, expected=None):
    # SEDU opens a temporary view while preparing the 3D preview. It can be
    # replaced by a second HWND with the very same caption. Never re-click.
    a = colour(case)
    if not a or (expected and a != expected):
        return None
    time.sleep(1)
    b = colour(case)
    if a != b or b[2] != case["noise_mdi"]:
        return None
    return b


def archive_maps(out, case, wait, mark):
    first = wait(lambda: ready_colour(case), 90, "未找到稳定的本次声环境彩图窗口", 1.3)
    view = first
    for period in (first[3], "night" if first[3] == "day" else "day"):
        if period != view[3]:
            select_map(out, case, view, period)
            time.sleep(1.2)
            target = (*first[:3], period)
            view = wait(lambda: ready_colour(case, target), 18, "无法核实时段")
        if view[3] != period or view[:3] != first[:3]:
            raise ValueError("声环境彩图未切换到预期时段")
        label = "昼间" if period == "day" else "夜间"
        request_map(out, case, view)
        mark("noise_map", "原生存图 / " + label)
        time.sleep(1.5)
        panel = wait(lambda: save_panel(case, view), 25, "未找到本次 BMP 存图窗口")
        write_map(out, case, view, panel)
        dest = panel[-1]
        wait(lambda: dest.is_file() and dest.stat().st_size > 54, 30, "未找到本次 BMP")
        wait(lambda: ready_colour(case, view), 20, "未返回同一声环境彩图窗口")
        import noise_data

        digest = h.digest(dest)
        noise_data.check_image(dest)
        if digest != h.digest(dest):
            raise ValueError("噪声存图尚未稳定")
    leave_colour(out, case, view)


def calculate(out, rec, save, script):
    import subprocess
    import sys

    import noise_data
    import report_progress as progress

    path = h.case_path("SEDU", rec["drawing"])
    host = rec["host"]
    noise_data.area_input(rec["noise_area_m2"])
    noise_data.require_empty(path)
    doc = tasks.idle_document(host, "SEDU", path)
    if doc.GetVariable("DBMOD") or h.digest(path) != rec["drawing_sha256"]:
        raise ValueError("声环境必须使用无未保存改动的独立副本")
    rec.update(state="working", noise_started=time.time(), noise_mdi=int(doc.HWND))
    del doc
    case = {**rec, "command": CALC, "sent": rec["noise_started"]}

    def mark(phase, text):
        rec["steps"].append(text)
        progress.mark(rec, phase, save, force=True)

    mark("noise_start", "噪声计算 / 仅本次新副本")
    with subprocess.Popen(
        [sys.executable, "-X", "utf8", str(script), "noise_send", rec["run"]],
        cwd=b.BASE,
        creationflags=subprocess.CREATE_NO_WINDOW,
        stdin=subprocess.DEVNULL,
    ) as client:
        try:

            def wait(f, timeout, hint, interval=0.7):
                end = time.monotonic() + timeout
                while time.monotonic() < end:
                    time.sleep(interval)
                    if client.poll() not in (None, 0):
                        raise ValueError("声环境计算派发失败，未重发")
                    progress.mark(rec, rec["report_phase"], save)
                    result = f()
                    if result:
                        return result
                raise ValueError(hint + "。已停止，不重发")

            wait(lambda: (out / "sound-send.once").is_file(), 30, "未获得噪声计算派发回执")
            prompt = wait(lambda: previous_area(case), 42, "未见本次使用上次范围询问")
            accept_area(out, case, prompt)
            mark("noise_area", f"沿用副本范围 / 窗口约 {prompt[3]} ㎡")
            process = wait(lambda: _kernel(case), 75, "未启动本次声环境求解器")
            time.sleep(1)
            import noise_input

            rec["noise_input"] = noise_input.read(case, process)
            case.update(noise_input=rec["noise_input"], kernel_identity=process)
            save()
            target = wait(lambda: solver(case), 40, "未检测到本次精算设置")
            if process != target[0] or target[4]:
                raise ValueError("声环境进程已切换或设置了自动关闭，不能核对完成记录")
            rec["noise_minimized_at_solver"] = cad_binding._caption(host["hwnd"])[1]
            start_solver(out, case, target)
            mark("noise_solver", "原生精算 / 平面 20×20 m，离地 1.5 m，立面 3×3 m")

            def current():
                if _kernel(case) != process:
                    raise ValueError("声环境求解器提前退出，未确认结果")
                return completed(case, process)

            done = wait(current, 840, "未核实声环境精算完成", 1.2)
            rec["noise_solver_seconds"] = done[2]
            finish_solver(out, case, process, done)
            mark("noise_display", "精算完成 / 关闭本次求解器")
            wait(lambda: _kernel(case) is None, 30, "等待声环境求解器正常退出超时")
            time.sleep(0.8)
            settings = wait(lambda: display(case), 60, "未出现噪声显示设置")
            rec.update(
                noise_display_points=settings[3],
                noise_display_period=settings[4],
                noise_display_plane=settings[5],
            )
            draw(out, case, settings)
            mark("noise_render", "显示设置 / 保留原图选项并生成彩图")
            time.sleep(4)
            archive_maps(out, case, wait, mark)
            mark("noise_check", "昼夜彩图已存档 / 核对原生数据与 4 张报告图")
            files = noise_data.source_files(path)
            wait(
                lambda: client.poll() == 0 and all(p.is_file() for p in files.values()),
                100,
                "未确认彩图及计算数据写入完成",
            )
            tasks.idle_document(host, "SEDU", path)
            hashes, summary, _ = noise_data.read_sources(path, rec["noise_started"], rec["noise_area_m2"])
            noise_input.compare(rec["noise_input"], summary)
            rec.update(noise_sources=hashes, noise_summary=summary)
            check_stages(out, rec, path)
            mark(
                "noise_check",
                f"已核对 {summary['point_count']} 个计算点及 {len(summary['buildings'])} 栋汇总",
            )
        finally:
            if client.poll() is None:
                tasks.stop_client(client, rec["run"], script)
