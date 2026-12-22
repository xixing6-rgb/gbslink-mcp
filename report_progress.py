"""Read-only status for the report client; never infer completion from elapsed time."""

from __future__ import annotations

import time

import bridge as b
import handoff as h

_ACTIVE = {"queued", "starting", "dispatching", "working", "waiting_document"}
_PHASES = {
    "sun_read": "从日照工作图读取三张原生表",
    "sun_ready": "已核对分栋、时数和遮挡关系，准备生成报告",
    "sun_shade": "正在核对遮挡关系表",
    "sun_window": "正在核对窗照分析表",
    "sun_units": "正在核对建筑统计表",
    "noise_start": "等待核实声环境原图范围",
    "noise_area": "已确认计算范围，等待专用求解器",
    "noise_solver": "正在原生精算昼夜噪声",
    "noise_display": "已读取求解完成记录，等待显示设置",
    "noise_render": "正在生成场地噪声彩图",
    "noise_map": "正在分别存档昼夜原生 BMP",
    "noise_check": "正在核对原生网格、楼栋、参数和报告图",
    "carbon_start": "正在启动碳排计算",
    "carbon_load": "已请求计算负荷，等待本次计算设置",
    "carbon_scope":"住宅计算设置已确认，等待设计数据和结果页",
    "carbon_select":"住宅结果页已请求输出，等待报告选项",
    "carbon_switch":"正在核对住宅报告类型和模板",
    "carbon_book":"正在等待新住宅文稿及原生数据复核",
    "carbon_return":"住宅报告已核对，等待返回同一图纸",
    "carbon_energy": "沿用原图能耗可选项，等待原生碳排结果",
    "carbon_results": "已核对结果页和两组原生数据，等待返回图纸",
    "preparing": "检查图纸、工况及已有文稿",
    "command": "等待 CAD 命令返回",
    "dialog": "已处理已知窗口，等待软件继续",
    "document": "命令已返回，查找新文稿",
    "file": "发现新文件，等待写入稳定并核对内容",
    "office": "查找本次新开的 Office 文稿",
    "checking": "正在核对文件、文稿和图纸",
    "exported": "已核对并存档文稿",
}


def mark(rec, phase, save, *, force=False):
    """A heartbeat proves only that the connector advanced through its polling loop."""
    if phase not in _PHASES:
        raise ValueError("未知报告步骤")
    now = time.time()
    if rec.get("report_phase") != phase:
        rec.update(report_phase=phase, phase_started=now)
        force = True
    if force or now - rec.get("last_poll", 0) >= 15:
        rec["last_poll"] = now
        save()


def _elapsed(end, begin):
    if type(begin) in (int, float) and 0 < begin <= end:
        return round(end - begin, 1)
    return None


def describe(rec):
    now = time.time()
    state = rec["state"]
    active = state in _ACTIVE
    end = rec.get("ended") or now
    phase = rec.get("report_phase")
    if state == "exported" and rec.get("export_verified") is True:
        phase = "exported"
    elif state == "waiting_document" and not phase:
        phase = "document"
    if state == "evidence_changed":
        phase = None
    if phase not in _PHASES:
        phase = None
    if state == "worker_interrupted" and not rec.get("ended"):
        end = rec.get("last_poll") or rec.get("updated") or rec.get("time") or now
    stale = _elapsed(now, rec.get("last_poll")) if active else None
    info = {
        "active": active,
        "elapsed_s": _elapsed(end, rec.get("time")),
        "phase": phase,
        "phase_text": _PHASES.get(phase, "缺少可核对的步骤记录"),
        "last_poll_age_s": stale,
        "poll_delayed": bool(stale is not None and stale >= 45),
        "client_timeout_s": rec.get("timeout_s"),
        "step_count": len(rec.get("steps", [])),
        "simulation_verified": False,
        "dispatched": False,
    }
    if active:
        info["poll_after_s"] = 10
        info["next_step"] = "用当前任务号继续查询。轮询时间只反映连接器状态，不代表计算进度。"
        if info["poll_delayed"]:
            info["next_step"] = "连接器超过 45 秒未记录轮询。核对原窗口和 native_doctor，不要重发。"
    elif state == "exported" and rec.get("export_verified") is True:
        if rec.get("sun_sources_current") is False:
            info["next_step"] = "日照工作图、表格或原生报告无法复核。请保留原件，暂停归档。"
            return info
        if rec.get("noise_sources_current") is False:
            info["next_step"] = "Word 导出记录仍在，当前噪声图纸、结果或报告复核未通过。请保留原件，暂停归档。"
            return info
        if rec.get("carbon_sources_current") is False:
            info["next_step"] = "Word 导出记录仍在，当前碳排文稿或原始文件复核未通过。请保留原件，暂停归档。"
            return info
        if (rec.get("module") == "CEEB"
                and rec.get("report", {}).get("carbon_totals", {}).get("review_reference")):
            info["next_step"] = "该报告参照强度非正，不能判断降碳比例。先检查原图模型和负荷，在新副本上显式开启 calculate。"
            return info
        info["next_step"] = "原文稿已导出。需要归档时先用 native_delivery 预览。"
    elif state == "evidence_changed":
        info["next_step"] = "原文稿已改变或缺失，不能按已核验报告交付。"
    elif state == "busy":
        info["next_step"] = "另有 CAD 任务占用。先用 native_history 查询运行中任务。"
    elif (rec.get("module") == "CEEB" and rec.get("command") == "LJ_BSBB"
          and any("选择模版" in s for s in rec.get("steps", []))):
        info["next_step"] = (
            "已处理碳排放专篇模版窗口。旧版选择的是 DWG 模版，可能仍在等待插入点。"
            "用 native_doctor 核对原图。命令结束后，Word 报告书应使用 LJ_TPBG。不要重复提交。"
        )
    else:
        info["next_step"] = "保留现场。先检查原任务、软件窗口和磁盘文稿，切勿盲目重发。"
    return info


def inspect_files(rec, root):
    """Only count files in the two authorized locations, without activating Office."""
    from native_report import document_files

    def result(state, **values):
        return {"state": state, "dispatch_attempted": False, "adopted": False, **values}

    if rec["state"] in _ACTIVE:
        return result("running")
    try:
        m = b.module(rec["module"])
        dwg = h.case_path(m, rec["drawing"])
        folder = root / b.valid(rec["run"])
        if not folder.is_dir() or folder.resolve() != folder or not folder.is_relative_to(b.BASE):
            return result("invalid_folder")
        if h.digest(dwg) != rec["drawing_sha256"]:
            return result("drawing_changed")
        fmt = rec.get("format", "word")
        if fmt not in ("excel", "word"):
            return result("unknown_format")
        epoch = rec["time"]
        if type(epoch) not in (int, float) or epoch <= 0:
            return result("unknown_start")
        candidates = document_files(dwg.parent, fmt)
        files = sum(p.stat().st_mtime >= epoch - 2 for p in candidates)
        archive = document_files(folder, fmt)
        if h.digest(dwg) != rec["drawing_sha256"]:
            return result("drawing_changed")
        return result(
            "counted",
            case_documents=len(candidates),
            modified_since_start=files,
            task_documents=len(archive),
            note="按工作副本和任务目录统计同格式文件，时间允许两秒文件系统误差。未打开未保存的 Office 文稿，未改变原任务结论，时间相近不能证明归属。",
        )
    except (OSError, ValueError, KeyError, TypeError, RuntimeError):
        return result("unavailable")
