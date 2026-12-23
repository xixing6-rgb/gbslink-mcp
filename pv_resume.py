"""Complete only the pending export step of an interrupted BPV economic analysis."""

from __future__ import annotations

import hashlib
import json
import time

import bridge as b
import native_params as n
import native_pv as pv
import native_tasks as tasks


def pending(r, out):
    if not (
        r.get("module") == "BPV"
        and r.get("state") in {"blocked", "worker_interrupted"}
        and r.get("command") == "LJ_RZ_GFBG"
        and r.get("calculate") is True
        and r.get("pv_phase") == pv.ECON
        and r.get("pv_data_checked") is True
        and r.get("economic_settings")
        and not r.get("export_verified")
        and not r.get("pv_pictures")
        and r.get("steps", [])[-1:] == ["计算经济效益"]
    ):
        raise ValueError("仅支持发电量已核验、经济计算后尚未导出的中断任务")
    # Older builds did not leave an export marker. Only the known pre-export
    # read failure can be identified unambiguously on an older receipt.
    if not r.get("pv_export_guard") and r.get("reason") != "'NoneType' object is not subscriptable":
        raise ValueError("旧任务无法证明尚未请求导出，未重发")
    if any((out / name).exists() for name in ("pv_export.once", "pv_resume.json")):
        raise ValueError("已请求过经济导出或已有独立回执，未重发")
    for name in (pv.ECON + "-pv_send.once", "modules.json", "report.json"):
        file = out / name
        if file.resolve() != file or not file.is_file():
            raise ValueError("缺少原生经济分析或组件选取记录")
    path = pv.h.case_path("BPV", r["drawing"])
    if pv.h.digest(path) != r["drawing_sha256"] or pv.case_files(path)[2].exists():
        raise ValueError("图纸已改变或已有经济分析 XML，未重发")
    totals, _ = pv.read_results(path)
    if (
        totals["sources"] != r["pv_sources"]
        or totals["weather_site"] != r["weather_site"]
        or totals["modules"] != b.read(out / "modules.json")["count"]
    ):
        raise ValueError("原生发电量、地点或组件数量已变化，未重发")
    control = pv.phase_record(r, pv.ECON)
    tasks.same_host(r["host"], "BPV")
    start = max(r["born"], (out / (pv.ECON + "-pv_send.once")).stat().st_mtime)
    previous = pv.verify_pictures(path, start)
    time.sleep(0.75)
    images = pv.verify_pictures(path, start)
    if not pv.export_ready(control, r["economic_settings"], images, previous):
        raise ValueError("未核对到四张稳定原图和原经济窗口。请保留当前实例，核对窗口是否最小化或仍在计算。")
    if any(
        (pv.case_files(path)[0].parent / "ReportPics" / item["name"]).stat().st_mtime
        > r.get("ended", r["updated"]) + 180
        for item in images
    ):
        raise ValueError("图像时间超出原计算范围")
    data = dict(
        run=r["run"],
        report_sha256=pv.h.digest(out / "report.json"),
        drawing_sha256=r["drawing_sha256"],
        sources=totals["sources"],
        settings=r["economic_settings"],
        images=images,
        host=r["host"],
        weather_site=totals["weather_site"],
    )
    plan = hashlib.sha256(
        json.dumps(data, sort_keys=True, separators=(",", ":")).encode("utf8")
    ).hexdigest()
    return (
        path,
        control,
        dict(
            data,
            state="preview",
            plan_sha256=plan,
            requested=False,
            xml_verified=False,
            scope="仅请求当前窗口导出一次。保留原中断状态，不重算，不确认 Excel 或报告。",
        ),
    )


def resume(run, execute=False, expected_plan_sha256=""):
    out = n.ROOT / b.valid(run)
    with tasks.cad_lock(n.ROOT):
        r = tasks.read_state(n.ROOT, run, "report.json")
        path, control, result = pending(r, out)
        if not execute:
            return result
        if expected_plan_sha256 != result["plan_sha256"]:
            raise ValueError("请先预览并核对本次经济导出计划")
        if (
            pv.read_results(path)[0]["sources"] != result["sources"]
            or pv.h.digest(out / "report.json") != result["report_sha256"]
            or pv.verify_pictures(path, r["born"]) != result["images"]
        ):
            raise ValueError("经济导出前原资料有变化，未请求")
        # Never modify the original report receipt. Commit an independent,
        # fail-closed intent before the only permitted asynchronous message.
        target = out / "pv_resume.json"
        with target.open("x", encoding="utf-8") as f:
            result.update(state="dispatching", time=time.time())
            json.dump(result, f)
        pv.request_economics(out, dict(control, state="working"), result["settings"])
        result.update(state="unconfirmed", requested=True)
        b.save(target, result)
        end = time.monotonic() + 22
        while time.monotonic() < end:
            time.sleep(0.5)
            tasks.same_host(r["host"], "BPV")
            if not pv.case_files(path)[2].is_file():
                continue
            try:
                totals, _ = pv.read_results(path, True, result["settings"])
            except (ValueError, OSError):
                continue
            if any(totals["sources"].get(k) != v for k, v in result["sources"].items()):
                raise ValueError("核对经济 XML 时发电文件有变化")
            if (
                pv.h.digest(path) != r["drawing_sha256"]
                or pv.verify_pictures(path, r["born"]) != result["images"]
            ):
                raise ValueError("核对经济 XML 时图纸或原图有变化")
            result.update(
                state="xml_verified",
                xml_verified=True,
                verified_sources=totals["sources"],
                next_step="主机空闲后，可用 native_report(calculate=false) 校验并导出既有结果。",
            )
            break
        result.update(ended=time.time())
        b.save(target, result)
        return result
