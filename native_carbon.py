"""CEEB 2025 native calculation. Only handle the load prompt for one known drawing."""

from __future__ import annotations

import time

import bridge as b
import cad_binding
import handoff as h
import native_tasks as tasks

CALC = "LJ_TPJS"
REPORT = "LJ_TPBG"
NEED_LOAD = "未进行过【负荷计算】，是否现在计算负荷？"


def _load_question(path, host):
    """Do not use a generic 'yes'. Require the exact question, both buttons and the MDI owner."""
    import win32gui as gui

    import native_params as n
    import native_report as report
    from cad_runtime import window_state

    tasks.same_host(host, "CEEB")
    info = window_state(host["pid"], path)
    if (
        info.get("login")
        or info.get("protected")
        or not info.get("modal")
        or info.get("main_hwnd") != host["hwnd"]
        or info.get("license_disconnected")
    ):
        return None
    window, title = report.form("CEEB", path)
    if title != "ZWCAD" or not window or gui.GetAncestor(window, 3) != host["hwnd"]:
        return None

    def child(ident, kind, text):
        ctrl = gui.GetDlgItem(window, ident)
        if not (
            ctrl
            and gui.GetParent(ctrl) == window
            and (gui.GetDlgCtrlID(ctrl) & 0xFFFF) == ident
            and gui.GetClassName(ctrl) == kind
            and gui.IsWindowVisible(ctrl)
            and gui.IsWindowEnabled(ctrl)
            and n.read_text(ctrl) == text
        ):
            raise ValueError("不是已核实的碳排负荷计算询问，未确认")
        return ctrl

    child(65535, "Static", NEED_LOAD)
    yes = child(6, "Button", "是(&Y)")
    child(7, "Button", "否(&N)")
    mdi = cad_binding.active_child(host["pid"], host["hwnd"])
    if not mdi or report.form("CEEB", path) != (window, title):
        raise ValueError("当前图纸或碳排窗口已切换")
    return window, yes, mdi


def _accept_load(path, host, target, folder):
    import win32gui as gui

    from native_params import WM_COMMAND

    if not target or _load_question(path, host) != target:
        raise ValueError("补算前图纸或负荷窗口已改变，未确认")
    window, yes, _ = target
    (folder / "ceeb-load.once").touch(exist_ok=False)
    gui.PostMessage(window, WM_COMMAND, 6, yes)


def result_window(path, host):
    """Recognize the simple CEEB 2025 results page, not an arbitrary ZWCAD question."""
    import re

    import win32gui as gui
    import win32process as proc

    import native_params as n
    from cad_runtime import window_state

    tasks.same_host(host, "CEEB")
    pid, frame = host["pid"], host["hwnd"]
    info = window_state(pid, path)
    if (
        info.get("login")
        or info.get("protected")
        or not info.get("modal")
        or info.get("main_hwnd") != frame
        or info.get("license_disconnected")
        or not cad_binding.matches("CEEB", path, pid, frame)
    ):
        return None
    matches = []

    def locate(win, _):
        if (
            proc.GetWindowThreadProcessId(win)[1] == pid
            and gui.IsWindowVisible(win)
            and gui.IsWindowEnabled(win)
            and gui.GetWindowText(win) == "碳排放"
            and gui.GetClassName(win) == "#32770"
            and gui.GetAncestor(win, 3) == frame
        ):
            matches.append(win)

    gui.EnumWindows(locate, None)
    if len(matches) != 1:
        return None
    win = matches[0]

    def control(ident, kind):
        ctrl = gui.GetDlgItem(win, ident)
        if not (
            ctrl
            and gui.GetParent(ctrl) == win
            and gui.GetDlgCtrlID(ctrl) == ident
            and gui.GetClassName(ctrl) == kind
            and gui.IsWindowVisible(ctrl)
            and gui.IsWindowEnabled(ctrl)
            and proc.GetWindowThreadProcessId(ctrl)[1] == pid
        ):
            raise ValueError("碳排结果控件不匹配")
        return ctrl

    control(367, "SysTabControl32")
    label = n.read_text(control(368, "Static"))
    summary = re.fullmatch(
        r"建筑面积：([0-9]{1,10}\.[0-9]{1,3})㎡; 建筑寿命：([1-9][0-9]{0,2})年", label
    )
    mdi = cad_binding.active_child(pid, frame)
    if not summary or n.read_text(control(353, "Button")) != "输出报告" or not mdi:
        raise ValueError("无法读取碳排结果的面积和寿命")
    return win, mdi, float(summary[1]), int(summary[2])


def leave_result(path, host, target, folder):
    """Close only the read-only summary to permit the dedicated TPBG report command."""
    import win32gui as gui

    if not target or result_window(path, host) != target:
        raise ValueError("已切换碳排结果或图纸")
    (folder / "ceeb-result.once").touch(exist_ok=False)
    gui.PostMessage(target[0], 16, 0, 0)


def _energy_question(path, host):
    import win32gui as gui

    import native_params as n
    import native_report as report
    from cad_runtime import window_state

    tasks.same_host(host, "CEEB")
    window, title = report.form("CEEB", path)
    if not window or title != "能耗可选项配置":
        return None
    info = window_state(host["pid"], path)
    if (
        info.get("login")
        or info.get("protected")
        or not info.get("modal")
        or info.get("main_hwnd") != host["hwnd"]
        or gui.GetAncestor(window, 3) != host["hwnd"]
    ):
        raise ValueError("当前能耗窗口无法确认")
    for ident, text in ((1, "确定"), (2, "取消"), (345, None)):
        ctrl = gui.GetDlgItem(window, ident)
        if (
            not ctrl
            or gui.GetParent(ctrl) != window
            or gui.GetDlgCtrlID(ctrl) != ident
            or not gui.IsWindowVisible(ctrl)
            or not gui.IsWindowEnabled(ctrl)
        ):
            raise ValueError("能耗配置控件缺失")
        if text:
            if gui.GetClassName(ctrl) != "Button" or n.read_text(ctrl) != text:
                raise ValueError("能耗确定按钮已变化")
        elif not gui.GetClassName(ctrl).startswith("Afx:"):
            raise ValueError("能耗可选项样式不匹配")
    mdi = cad_binding.active_child(host["pid"], host["hwnd"])
    if not mdi or report.form("CEEB", path) != (window, title):
        raise ValueError("能耗配置窗口已切换")
    return window, gui.GetDlgItem(window, 1), mdi


def _accept_energy(path, host, target, folder):
    import win32gui as gui

    from native_params import WM_COMMAND

    if not target or _energy_question(path, host) != target:
        raise ValueError("确认能耗选项前图纸已切换")
    (folder / "ceeb-energy.once").touch(exist_ok=False)
    gui.PostMessage(target[0], WM_COMMAND, 1, target[1])


def send(out, record):
    import carbon_data
    import native_report as report

    if (
        record.get("module") != "CEEB"
        or record.get("calculate") is not True
        or record.get("command") != (CALC if record.get("ceeb_book") else REPORT)
        or report.config("CEEB", True,record.get("ceeb_book","")) != record.get("command")
        or record.get("report_phase") != "carbon_start"
    ):
        raise ValueError("碳排子任务未获确认")
    path = h.case_path("CEEB", record["drawing"])
    doc = tasks.idle_document(record["host"], "CEEB", path)
    if h.digest(path) != record.get("drawing_sha256"):
        raise ValueError("碳排工作图改变")
    carbon_data.require_empty(path)
    (out / "ceeb-send.once").touch(exist_ok=False)
    doc.SendCommand(CALC + "\n")


def calculate(out, rec, save, script):
    """Run either the two-building comparison or the explicit residential results-page route."""
    import subprocess
    import sys

    import carbon_data
    import report_progress as progress
    from cad_runtime import window_state

    path = h.case_path("CEEB", rec["drawing"])
    host = rec["host"]
    carbon_data.require_empty(path)
    rec.update(state="working", carbon_started=time.time())
    residential=None
    if rec.get("ceeb_book"):
        import carbon_scope
        residential=carbon_scope.Export(out,rec)

    def mark(phase, text):
        rec["steps"].append(text)
        progress.mark(rec, phase, save, force=True)

    mark("carbon_start", "碳排计算 / 仅本次新副本")
    with subprocess.Popen(
        [sys.executable, "-X", "utf8", str(script), "ceeb_send", rec["run"]],
        cwd=b.BASE,
        creationflags=subprocess.CREATE_NO_WINDOW,
        stdin=subprocess.DEVNULL,
    ) as client:
        try:
            started = time.monotonic()
            last = None
            while time.monotonic() - started < 870:
                time.sleep(0.7)
                tasks.same_host(host, "CEEB")
                phase = rec["report_phase"]
                progress.mark(rec, phase, save)
                if client.poll() not in (None, 0):
                    raise ValueError("碳排计算派发失败，未重发")
                if not (out / "ceeb-send.once").is_file():
                    continue
                info = window_state(host["pid"], path)
                if (
                    info.get("login")
                    or info.get("protected")
                    or info.get("license_disconnected")
                    or info.get("title_match") is False
                    or info.get("main_hwnd") != host["hwnd"]
                ):
                    raise ValueError("当前碳排宿主状态已变化，停止操作")
                if phase == "carbon_start":
                    target = _load_question(path, host)
                    if target:
                        _accept_load(path, host, target, out)
                        mark("carbon_load", "负荷计算 / 是")
                    elif time.monotonic() - started > 45:
                        raise ValueError("未观察到负荷计算询问，未重发或采用旧结果")
                elif residential is not None:
                    if phase=="carbon_return" and client.poll()==0 and not info.get("modal"):
                        residential.finish(path)
                        progress.mark(rec,"exported",save,force=True)
                        return
                    residential.step(path,mark)
                elif phase == "carbon_load":
                    target = _energy_question(path, host)
                    if not target:
                        import native_report
                        if native_report.form("CEEB",path)[1]=="计算设置":
                            raise ValueError("出现住宅计算设置，需先指定 ceeb_book，未自动采用其他模板")
                    if target:
                        _accept_energy(path, host, target, out)
                        mark("carbon_energy", "能耗可选项配置 / 沿用当前选项")
                elif phase == "carbon_energy":
                    panel = result_window(path, host)
                    if panel:
                        pair = carbon_data.read_pair(path, rec["carbon_started"])
                        if (panel, pair) != last:
                            last = (panel, pair)
                            continue
                        totals = carbon_data.project(pair, panel[2], panel[3])
                        rec.update(
                            carbon_sources=pair["sources"], carbon_summary=totals
                        )
                        leave_result(path, host, panel, out)
                        mark(
                            "carbon_results",
                            "碳排放 / 结果页面积、寿命与两套数据已核对",
                        )
                elif (
                    phase == "carbon_results"
                    and client.poll() == 0
                    and not info.get("modal")
                ):
                    tasks.idle_document(host, "CEEB", path)
                    if (
                        carbon_data.read_pair(path, rec["carbon_started"])["sources"]
                        != rec["carbon_sources"]
                    ):
                        raise ValueError("碳排数据写入后发生变化")
                    return
            raise ValueError("等待碳排负荷、能耗或结果页超时，保留原窗口，未重发")
        finally:
            tasks.stop_client(client, rec["run"], script)


def resume_result(run, execute=False):
    """Recover only a bounded, interrupted artifact probe. Never reissue the CAD command."""
    import artifact_tools as artifacts

    rec = artifacts.status(run)
    if (
        rec.get("module") != "CEEB"
        or rec.get("command") != CALC
        or not rec.get("sent")
        or b.CAT["CEEB"]["actions"].get(CALC) != "碳排计算"
        or not 0 <= time.time() - rec["sent"] <= 900
        or not (
            rec.get("state") == "worker_interrupted"
            and rec.get("last_state") == "dispatching"
            or rec.get("state") == "blocked"
            and "操作等待超时" in rec.get("reason", "")
        )
    ):
        raise ValueError("只可接续 15 分钟内在派发时中断的 CEEB 碳排计算探测任务")
    folder = artifacts.ROOT / b.valid(run)
    path = h.case_path("CEEB", rec["drawing"])
    host = rec["host"]
    if (folder / "ceeb-result.once").exists():
        raise ValueError("本任务已经请求关闭结果页，禁止重复确认")
    with tasks.cad_lock(artifacts.ROOT):
        if h.digest(path) != rec["drawing_sha256"]:
            raise ValueError("原图纸已改变")
        panel = result_window(path, host)
        if not panel:
            raise ValueError("未见原副本的碳排结果页，未关闭")
        import carbon_data

        pair = carbon_data.read_pair(path, rec["sent"])
        totals = carbon_data.project(pair, panel[2], panel[3])
        result = {
            "run": run,
            "state": "preview",
            "module": "CEEB",
            "command_resent": False,
            "simulation_verified": False,
            "drawing": str(path),
            "results": totals,
            "sources": pair["sources"],
        }
        if execute:
            if carbon_data.read_pair(path, rec["sent"]) != pair:
                raise ValueError("碳排计算文件有变化")
            leave_result(path, host, panel, folder)
            result.update(state="result_close_requested", time=time.time())
            b.save(folder / "ceeb-resume.json", result)
        return result
