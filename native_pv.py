"""Read and validate the paired native BPV outputs and the corresponding OEM business forms."""

from __future__ import annotations

from contextlib import ExitStack
import csv
import math
from pathlib import Path
import re
import subprocess
import sys
import time
import uuid

from defusedxml import ElementTree as ET

import bridge as b
import handoff as h
import native_tasks as tasks

PV = "LJ_RZ_GFFD"
ECON = "LJ_RZ_JJXY"
TITLES = {PV: "光伏发电计算", ECON: "经济效益分析"}


def layout(record):
    """Read only visible numeric settings and fixed labels in the bound BPV calculation form."""
    import win32gui as g
    from native_report import form, n

    path = h.case_path("BPV", record["drawing"])
    command = record["command"]
    if record["module"] != "BPV" or command not in TITLES or h.digest(path) != record["drawing_sha256"]:
        raise ValueError("光伏图纸或命令发生变化")
    host = record["host"]
    tasks.same_host(host, "BPV")
    w, title = form("BPV", path)
    if not w or title != TITLES[command] or g.GetAncestor(w, 3) != host["hwnd"]:
        return None
    details = {}

    def parse(c, _):
        kind = g.GetClassName(c)
        if not g.IsWindowVisible(c) or kind not in ("Static", "Button", "ComboBox", "Edit"):
            return
        ident = g.GetDlgCtrlID(c)
        if kind == "Edit" and g.GetWindowLong(c, -16) & 0x20:
            raise ValueError("光伏设置出现不支持的字段类型")
        value = n.read_text(c).strip()
        if kind == "Edit" and not re.fullmatch(r"[-+0-9.]{1,20}", value):
            value = ""
        if kind == "Static" and (not value or len(value) > 60):
            return
        details.setdefault(ident, []).append(
            (kind, value, g.IsWindowEnabled(c), n.api(c, 240) if kind == "Button" else None)
        )

    g.EnumChildWindows(w, parse, None)
    if form("BPV", path) != (w, title):
        raise ValueError("光伏窗口已变化")
    return w, details


def field(info, ident, kind, label=None, tick=None):
    found = [x for x in info.get(ident, []) if x[0] == kind]
    if (
        len(found) != 1
        or not found[0][2]
        or (label is not None and found[0][1] != label)
        or (tick is not None and found[0][3] != tick)
    ):
        raise ValueError("光伏业务窗口不匹配或选项已变化 " + str(ident))
    return found[0][1]


def economics_settings(info):
    field(info, 1891, "Button", "快速估算", 1)
    field(info, 1892, "Button", "造价参数(元/W）", 0)
    field(info, 1819, "Button", "分时电价", 0)
    field(info, 1884, "Button", "计算经济效益")
    field(info, 4, "Button", "导出Excel报告")
    values = dict(
        share_percent=field(info, 1899, "ComboBox"),
        discount_percent=field(info, 1900, "ComboBox"),
        maintenance=field(info, 1890, "Edit"),
        loan_percent=field(info, 1886, "Edit"),
        years=field(info, 1887, "Edit"),
        rate_percent=field(info, 1852, "Edit"),
    )
    for key, value in values.items():
        if not re.fullmatch(r"\d{1,3}(?:\.\d{1,6})?", value) or not 0 <= float(value) <= 100:
            raise ValueError("经济效益参数不完整 " + key)
    if not float(values["share_percent"]) or not values["years"].isdigit() or not int(values["years"]):
        raise ValueError("经济效益估算参数异常")
    return dict(values, method="快速估算", repayment=field(info, 1901, "ComboBox", "等额本息"))


def business_action(record, action, *, expected_settings=None):
    """One fixed action with a second check of the bound dialog; never changes an economic input."""
    import win32gui as g
    from native_params import WM_COMMAND, read_text

    if record.get("state") not in ("dispatching", "working"):
        raise ValueError("光伏计算不在运行中")
    result = layout(record)
    if not result:
        raise ValueError("找不到匹配的光伏业务窗口")
    w, info = result
    if record["command"] == ECON and action in ("calculate", "excel"):
        settings = economics_settings(info)
        ident, label = (1884, "计算经济效益") if action == "calculate" else (4, "导出Excel报告")
    elif record["command"] == PV and action == "precision":
        settings, ident, label = generation_settings(info, record["weather_site"])
    else:
        raise ValueError("光伏操作超出范围")
    if expected_settings is not None and settings != expected_settings:
        raise ValueError("原生经济参数已变化")
    c = g.GetDlgItem(w, ident)
    if not c or g.GetClassName(c) != "Button" or read_text(c).strip() != label or layout(record) != result:
        raise ValueError("光伏控件已变化，未执行")
    g.PostMessage(w, WM_COMMAND, ident, c)
    return settings


def generation_settings(info, site):
    """Only the OEM precise whole-drawing branch with a matching city. No preselected extras."""
    buttons = []
    labels = set()
    for i, rows in info.items():
        for kind, text, enabled, checked in rows:
            item = re.sub(r"[\s　]+", "", text)
            if kind == "Button" and enabled and item == "★精算":
                buttons.append((i, text))
            if kind in ("ComboBox", "Static") and item:
                labels.add(re.sub(r"^(?:分析地点|气象数据来源|气象数据|工程地点|地理位置)[：:]", "", item))
            if kind == "Button" and checked and any(x in item for x in ("彩图", "输出报告", "逐时发电量")):
                raise ValueError("出现额外输出分支，请使用默认精算设置的空白测试副本")
    if len(buttons) != 1 or not site or site not in labels or "中国气象局" not in labels:
        raise ValueError("未匹配唯一光伏精算入口、指定地点或中国气象局数据源，未修改设置")
    ident, caption = buttons[0]
    field(info, ident, "Button", caption)
    return dict(weather_site=site, dataset="中国气象局", method="精算"), ident, caption


def report_question(record):
    """Recognize only a standard message owned by an active BPV report on its exact drawing."""
    from native_report import form, n
    import win32gui as g

    path = h.case_path("BPV", record["drawing"])
    host = record["host"]
    if (
        record["module"] != "BPV"
        or record["command"] != "LJ_RZ_GFBG"
        or record["state"] not in ("dispatching", "working")
        or h.digest(path) != record["drawing_sha256"]
    ):
        raise ValueError("非本次报告任务")
    tasks.same_host(host, "BPV")
    w, title = form("BPV", path)
    if not w or title != "ZWCAD" or g.GetAncestor(w, 3) != host["hwnd"]:
        return ""
    text = []

    def collect(c, _):
        if g.IsWindowVisible(c) and g.GetClassName(c) == "Static" and g.GetDlgCtrlID(c) in (-1, 65535):
            caption = n.read_text(c).strip()
            if caption:
                text.append(caption)

    g.EnumChildWindows(w, collect, None)
    if len(text) == 1 and form("BPV", path) == (w, title):
        return text[0]
    return ""


def loss_warning(text):
    pattern = (
        r"经济评价指标如下：\s*投资回收期：(-?\d{1,8}\.\d\d)年\s*"
        r"净现值\(NPV\)：(-?\d{1,12}\.\d\d)万元\s*内部收益率\(IRR\)：(-?\d{1,8}\.\d\d)%\s*"
        r"经济效益评估结果极低，强烈建议重新评估项目可行性。\s*是否仍要输出报告书？"
    )
    match = re.fullmatch(pattern, text)
    if not match:
        raise ValueError("未识别的光伏报告提示，未自动处理")
    return dict(
        zip(("payback_raw_years", "npv_wan", "irr_raw_percent"), match.groups()),
        warning="原生软件提示经济效益评估结果极低。零回收期不代表立即回本，原始假设需另行复核。",
    )


def report_allowed(record):
    """Only the exact, read-only report export prompt. Do not change a warning or its parameters."""
    result = loss_warning(report_question(record))
    record["economics_warning"] = result
    return bool(record.get("export_despite_pv_warning"))


def selection_count(prompt):
    m = re.fullmatch(r"找到\s*([1-9]\d{0,6})\s*个(?:[，,]\s*已过滤\s*\d+\s*个)?", prompt.strip())
    if not m:
        raise ValueError("光伏对象计数未确认，未送出结束选取指令")
    return int(m[1])


def selection(record, phase):
    """Only on the active generation command started for this exact project. Two different prompts."""
    import native_params as n

    path = h.case_path("BPV", record["drawing"])
    host = record["host"]
    if (
        record["module"] != "BPV"
        or record["command"] != PV
        or record["state"] not in ("dispatching", "working")
        or h.digest(path) != record["drawing_sha256"]
        or phase not in ("modules", "obstacles")
    ):
        raise ValueError("非本次光伏选取任务")
    tasks.same_host(host, "BPV")
    doc = n.document("BPV", path)

    def prompt():
        tasks.same_host(host, "BPV")
        if (
            int(doc.Application.HWND) != host["hwnd"]
            or Path(doc.Application.ActiveDocument.FullName) != path
            or doc.GetVariable("CMDNAMES") != PV
            or doc.GetVariable("CMDACTIVE") != 1
            or str(doc.GetVariable("CPROFILE")).upper() != "BPV2025"
        ):
            raise ValueError("光伏命令、图纸或模块状态已改变")
        return str(doc.GetVariable("LASTPROMPT")).strip()

    current = prompt()
    if phase == "modules":
        if not re.fullmatch(r"(?:命令[:：]\s*)?LJ_RZ_GFFD", current):
            raise ValueError("尚未确认光伏组件选取提示")
    else:
        site = record["settings"]["weather_site"]
        if not site or not re.fullmatch(r"分析地点[:：]\s*" + re.escape(site), current):
            raise ValueError("光伏遮挡物选取提示或分析地点不符")
    doc.SendCommand("_ALL\n")
    time.sleep(0.45)
    count = selection_count(prompt())
    if count > doc.ModelSpace.Count:
        raise ValueError("光伏选取数量与图纸模型不匹配")
    return doc, count, prompt


def confirm_selection(record, phase, file):
    doc, count, prompt = selection(record, phase)
    with file.with_suffix(".once").open("x"):
        b.save(file, dict(phase=phase, count=count))
    if count != selection_count(prompt()):
        raise ValueError("对象数量已变动，停止选取")
    doc.SendCommand("\n")


def case_files(dwg):
    directory = dwg.parent / dwg.stem
    if directory.resolve() != directory:
        raise ValueError("光伏算例目录异常")
    return (
        directory / "project.xml",
        directory / "electricity_hourly_generation.csv",
        directory / "economic_analysis.xml",
    )


def xml(file, tag):
    if file.resolve() != file or not file.is_file() or not 0 < file.stat().st_size <= 4_000_000:
        raise ValueError("缺少或无法读取原生光伏 XML")
    data = file.read_bytes()
    declared = re.search(rb"""encoding\s*=\s*["'](GB(?:2312|K|18030))["']""", data[:100], re.I)
    if declared:
        data = data.decode("gb18030", errors="strict")
    root = ET.fromstring(data, forbid_dtd=True)
    if root.tag != tag:
        raise ValueError("原生光伏 XML 文件类型不符")
    return root


def scalar(root, key):
    matches = root.findall(key)
    if len(matches) != 1 or len(matches[0]) or not (matches[0].text or "").strip():
        raise ValueError("原生光伏字段缺失或重复 " + key)
    return matches[0].text.strip()


def numeric(text, low=0, high=1e12):
    if not re.fullmatch(r"[+-]?\d{1,16}(?:\.\d{1,20})?(?:[eE][+-]?\d{1,3})?", text):
        raise ValueError("原生光伏数值无效")
    value = float(text)
    if not math.isfinite(value) or not low <= value <= high:
        raise ValueError("原生光伏数值超出读取范围")
    return value


def series(root, key, size):
    fields = root.findall(key)
    if len(fields) != size:
        raise ValueError("原生光伏序列长度不符 " + key)
    return [numeric((node.text or "").strip()) for node in fields]


def hourly_values(file):
    if file.resolve() != file or not file.is_file() or not 0 < file.stat().st_size <= 1_000_000:
        raise ValueError("缺少或无法读取光伏逐时文件")
    raw = file.read_text(encoding="utf-8-sig").splitlines()
    if len(raw) not in (8760, 8784):
        raise ValueError("光伏逐时数据需要 8760 或 8784 行")
    amounts = [numeric(row.strip()) for row in raw]
    if not any(amounts):
        raise ValueError("未发现有效非零发电量")
    return amounts


def pv_series(project, values):
    """Both source files are needed. Never apply degradation twice or assume a timestamp."""
    rows = project.findall("组件参数/组件类型")
    if len(rows) != numeric(scalar(project, "组件参数/类型数量"), 1, 5000):
        raise ValueError("光伏组件类型数与配置不符")
    rates = {numeric(scalar(row, "首年衰减"), 0, 99.9999) for row in rows}
    quantities = [numeric(scalar(row, "数量"), 1, 10_000_000) for row in rows]
    if not all(k.is_integer() for k in quantities):
        raise ValueError("组件数量必须为整数")
    capacity = (
        math.fsum(n * numeric(scalar(row, "峰值功率"), 0.01, 1e6) for row, n in zip(rows, quantities)) / 1000
    )
    amounts = series(project, "首年逐月发电量/发电量", 12)
    radiation = series(project, "首年逐月辐照量/辐照量", 12)
    if not sum(amounts) or not sum(radiation):
        raise ValueError("原生光伏月度结果全零")
    if len(values) not in (8760, 8784):
        raise ValueError("逐时行数异常")
    feb = 29 if len(values) == 8784 else 28
    start = 0
    monthly = []
    for i, days in enumerate((31, feb, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31), 1):
        end = start + days * 24
        block = values[start:end]
        monthly.append(
            dict(
                month=i,
                hours=len(block),
                raw_kwh=round(math.fsum(block), 7),
                first_year_mwh=amounts[i - 1],
                irradiation_kwh_m2=radiation[i - 1],
            )
        )
        start = end

    def differences(multiplier):
        return [round(abs(m["raw_kwh"] * multiplier - m["first_year_mwh"] * 1000), 6) for m in monthly]

    def matches(diff):
        # Native text values have six significant digits, even in large models.
        return all(
            delta <= max(0.005, m["first_year_mwh"] * 1000 * 1.2e-5) for m, delta in zip(monthly, diff)
        )

    raw = differences(1)
    rate = next(iter(rates)) if len(rates) == 1 else None
    after = differences(1 - rate / 100) if rate is not None else None
    if matches(raw) and (not rate or not matches(after)):
        basis = "direct"
        diff = raw
    elif rate and matches(after) and not matches(raw):
        basis = "before_degradation"
        diff = after
    else:
        raise ValueError("逐时数据与首年逐月发电量不匹配或衰减口径不明确，请核对同次导出和组件参数")
    return dict(
        weather_site=scalar(project, "项目设置/工程地点"),
        dataset=scalar(project, "太阳能资源/气象数据来源"),
        modules=int(sum(quantities)),
        capacity_kwp=round(capacity, 6),
        hours=len(values),
        first_year_loss_pct=rate,
        basis=basis,
        max_delta_kwh=max(diff),
        first_year_mwh=round(math.fsum(amounts), 7),
        raw_kwh=round(math.fsum(values), 6),
        monthly=monthly,
        months_checked=12,
        hourly_peak_kwh=max(values),
        peak_row=1 + values.index(max(values)),
        hourly_verified=True,
        simulation_verified=False,
        note="逐时 CSV 无时间戳。按原文件顺序每 24 行分日，以 XML 核对 12 个月合计。无法据此证明小时顺序或模型正确。",
    )


def economics(root, totals, settings=None):
    cells = root.findall("计算输出/年发电量/发电量")
    if not 1 <= len(cells) <= 100:
        raise ValueError("经济分析中没有可用的年发电量")
    annual = series(root, "计算输出/年发电量/发电量", len(cells))
    if not math.isclose(annual[0], totals["first_year_mwh"] * 1000, rel_tol=1.5e-5, abs_tol=0.01):
        raise ValueError("经济分析与本次首年发电量不符")
    fields = {
        "share_percent": "组件占比",
        "discount_percent": "贴现率",
        "rate_percent": "贷款参数/贷款利率",
        "years": "贷款参数/贷款年限",
        "loan_percent": "贷款参数/贷款比例",
        "maintenance": "运维单价",
    }
    numbers = {k: numeric(scalar(root, "计算设置/" + name)) for k, name in fields.items()}
    numbers["repayment"] = scalar(root, "计算设置/贷款参数/还款方式")
    if settings and any(
        str(settings[k]) != str(v)
        if isinstance(v, str)
        else not math.isclose(float(settings[k]), v, abs_tol=1e-6)
        for k, v in numbers.items()
    ):
        raise ValueError("经济参数与原生回读不符")
    return dict(
        horizon_years=len(annual),
        generation_kwh=annual,
        settings=numbers,
        note="经济指标沿用厂商原文，零值不可用于推断回收期或内部收益率。",
    )


def read_results(dwg, require_econ=False, expected=None):
    project, hourly, econ = case_files(dwg)
    files = [project, hourly]
    if require_econ or econ.exists():
        files.append(econ)
    for f in files:
        if f.resolve() != f or not f.is_file() or not 0 < f.stat().st_size <= 4_000_000:
            raise ValueError("未找到完整、安全的光伏成果 " + f.name)
    sources = {f.name: h.digest(f) for f in files}
    values = hourly_values(hourly)
    summary = pv_series(xml(project, "工程设置"), values)
    if econ in files:
        summary["economics"] = economics(xml(econ, "经济效益"), summary, expected)
    if any(f.resolve() != f or h.digest(f) != sources[f.name] for f in files):
        raise ValueError("光伏数据在核对时发生变化")
    return dict(summary, sources=sources), values


def report_match(text, summary):
    """Verify that the Word data agree to the precision displayed by the vendor."""
    text = re.sub(r"\s+", "", text)
    if (
        not all(k in text for k in ("经济效益分析", "减排效益分析", "年总发电量", "首年发电量"))
        or "工程地点" + summary["weather_site"] not in text
    ):
        raise ValueError("光伏报告缺少章节或计算地点不一致")
    for pattern, key in [
        (r"年总发电量(\d+(?:\.\d+)?)MWh", "first_year_mwh"),
        (r"装机容量kWp(\d+(?:\.\d+)?)", "capacity_kwp"),
    ]:
        m = re.search(pattern, text)
        if not m or not math.isclose(float(m[1]), summary[key], abs_tol=0.0052, rel_tol=1e-5):
            raise ValueError("原生光伏报告与数据文件不一致 " + key)
    return dict(word_totals_match=True, payback_unrecovered="静态投资回收期为未收回" in text)


def yield_summary(drawing, report_run="", export_csv=False, export_board=False):
    import native_report
    import zipfile

    dwg = h.case_path("BPV", drawing)
    signature = h.digest(dwg)
    info, values = read_results(dwg)
    info.update(
        drawing_sha256=signature, report_run=report_run, word_totals_match=False,
        word_months_checked=0, word_years_checked=0, word_tables_match=False,
        continuous_report=False,
    )
    if report_run:
        r = native_report.read(report_run)
        if (
            not r.get("export_verified")
            or r["module"] != "BPV"
            or r.get("format") != "word"
            or Path(r["drawing"]) != dwg
            or r["drawing_sha256"] != signature
        ):
            raise ValueError("指定报告不属于当前光伏副本")
        report = Path(r["report"]["path"])
        if (
            report.parent != native_report.n.ROOT / report_run
            or report.resolve() != report
            or report.suffix.lower() != ".docx"
        ):
            raise ValueError("光伏报告路径异常")
        from pv_tables import compare

        native_report.verify(report, "BPV")
        with zipfile.ZipFile(report) as z:
            root = ET.fromstring(z.read("word/document.xml"), forbid_dtd=True)
        text = "".join(k.text or "" for k in root.iter() if k.tag.split("}")[-1] == "t")
        info.update(report_match(text, info))
        info.update(compare(root, info))
        if h.digest(report) != r["report"]["sha256"]:
            raise ValueError("光伏报告核对过程中被修改")
        if r.get("pv_sources") and r["pv_sources"] != info["sources"]:
            raise ValueError("原生计算后的数据文件已变化")
        info.update(
            word_sha256=r["report"]["sha256"],
            source_bound=bool(r.get("pv_sources")),
            continuous_report=bool(r.get("calculate") and r.get("pv_sources") and r.get("pv_data_checked")),
            native_economic_warning=bool(r.get("economics_warning")),
        )
    if h.digest(dwg) != signature:
        raise ValueError("图纸发生变化")
    if not export_csv and not export_board:
        return info
    folder = b.BASE / "exports" / uuid.uuid4().hex
    if folder.resolve() != folder:
        raise ValueError("光伏导出目录异常")
    folder.mkdir(parents=True)
    outputs = []
    if export_csv:
        for name, rows in [
            ("pv_monthly", info["monthly"]),
            ("pv_hourly", ({"row": i + 1, "raw_kwh": v} for i, v in enumerate(values))),
            ("pv_word_months", info.get("word_months")),
            ("pv_word_years", info.get("word_years")),
        ]:
            if not rows:
                continue
            file = folder / (name + ".csv")
            with file.open("x", encoding="utf-8-sig", newline="") as out:
                for i, row in enumerate(rows):
                    if not i:
                        writer = csv.DictWriter(out, fieldnames=list(row))
                        writer.writeheader()
                    writer.writerow(row)
            outputs.append(file)
    if export_board:
        from pv_board import render

        charts = render(folder, info, values)
        outputs.extend(charts)
        if len(charts) == 1:
            info["warning"] = "未检测到微软雅黑字体，仅输出矢量 SVG。"
    info.update(
        outputs=[dict(file=str(p), sha256=h.digest(p)) for p in outputs],
        summary=str(folder / "summary.json"),
        export_id=folder.name,
    )
    b.save(folder / "summary.json", info)
    return info


PICTURES = ("全周期发电量图.png", "太阳能总辐照量图.png", "收益平衡图.png", "首年发电量图.png")


def ensure_empty(dwg):
    folder = case_files(dwg)[0].parent
    if folder.exists() and (not folder.is_dir() or any(folder.iterdir())):
        raise ValueError("BPV 新计算要求同名输出目录为空，已有成果请用 native_pv_yield，重算请另建 DWG 副本")
    if dwg.with_suffix(".bmp").exists():
        raise ValueError("已有同名报告截面图，重算请另建副本")


def phase_record(record, command):
    return dict(record, command=command, settings={"weather_site": record["weather_site"]})


def stage_input(operation, run):
    """Only reached from a running, single-owner report worker. All inputs are fixed."""
    import native_params as n

    out = n.ROOT / b.valid(run)
    r = tasks.read_state(n.ROOT, run, "report.json")
    command = r.get("pv_phase")
    if (
        command not in TITLES
        or r["command"] != "LJ_RZ_GFBG"
        or r["module"] != "BPV"
        or r["state"] != "working"
        or not r["calculate"]
        or not r.get("weather_site")
        or command not in b.CAT["BPV"]["actions"]
    ):
        raise ValueError("光伏子任务未获确认")
    path = h.case_path("BPV", r["drawing"])
    if h.digest(path) != r["drawing_sha256"]:
        raise ValueError("光伏图纸已改变")
    (out / (command + "-" + operation + ".once")).touch(exist_ok=False)
    if operation == "pv_send":
        doc = tasks.idle_document(r["host"], "BPV", path)
        if command == PV:
            ensure_empty(path)
        else:
            if read_results(path)[0]["sources"] != r.get("pv_sources") or case_files(path)[2].exists():
                raise ValueError("经济分析前原始发电量文件改变")
        doc.SendCommand(command + "\n")
        return
    if command != PV or operation != "pv_select":
        raise ValueError("不支持的光伏步骤")
    # CAD returns from SendCommand at different times depending on the selection and form.
    # Do not assume the city message means the solver has started.
    record = phase_record(r, PV)
    for phase in ("modules", "obstacles"):
        until = time.monotonic() + (30 if phase == "modules" else 90)
        while time.monotonic() < until:
            from cad_runtime import window_state

            time.sleep(0.35)
            w = window_state(r["host"]["pid"], path)
            if w.get("license_disconnected"):
                import cad_notice
                from cad_runtime import HINTS

                cad_notice.persist(r["host"]["pid"])
                raise ValueError(HINTS["license_disconnected"])
            if w.get("protected") or w.get("login") or w.get("title_match") is False:
                raise ValueError("窗口变化，停止选取")
            if w.get("modal") or (phase == "obstacles" and not (out / "precision.once").is_file()):
                continue
            tasks.same_host(r["host"], "BPV")
            doc = n.document("BPV", path)
            if doc.GetVariable("CMDNAMES") != PV:
                continue
            if phase == "obstacles" and not str(doc.GetVariable("LASTPROMPT")).strip().startswith("分析地点"):
                continue
            confirm_selection(record, phase, out / (phase + ".json"))
            break
        else:
            raise ValueError("等待光伏选取超时，停止自动操作")


def verify_pictures(dwg, since):
    from artifact_tools import validate_file

    directory = case_files(dwg)[0].parent / "ReportPics"
    images = []
    for name in PICTURES:
        file = directory / name
        if file.resolve() != file or not file.is_file() or file.stat().st_mtime < since - 2 or not file.stat().st_size:
            return []
        try:
            item = validate_file(file, "BPV")
        except (OSError, ValueError):
            return []
        images.append({k: item[k] for k in ("name", "bytes", "sha256", "width", "height")})
    return images


def export_ready(control, expected, images, previous):
    """The final PNG may become readable while the calculation still owns the CAD thread."""
    if len(images) != len(PICTURES) or images != previous:
        return False
    result = layout(control)
    if result is None:
        return False
    if economics_settings(result[1]) != expected:
        raise ValueError("原生经济参数已变化")
    return True


def request_economics(out, control, expected):
    """One request across every client. Never retry a possibly posted business action."""
    (out / "pv_export.once").touch(exist_ok=False)
    business_action(control, "excel", expected_settings=expected)


def calculate(out, r, save):
    """Pilot: precise calculation, generation check, then fixed economic model on a new copy."""
    path = h.case_path("BPV", r["drawing"])
    ensure_empty(path)
    host = r["host"]

    def mark(description):
        r["steps"].append(description)
        save()

    for command in (PV, ECON):
        r.update(pv_phase=command, state="working", pv_export_guard=True)
        mark("整图光伏发电" if command == PV else "经济效益分析 / 沿用快速估算参数")
        control = phase_record(r, command)
        start = time.time()
        with ExitStack() as stack:
            workers = []

            def request(op):
                worker = stack.enter_context(
                    subprocess.Popen(
                        [sys.executable, "-X", "utf8", str(Path(__file__).resolve()), op, r["run"]],
                        cwd=b.BASE,
                        creationflags=subprocess.CREATE_NO_WINDOW,
                        stdin=subprocess.DEVNULL,
                    )
                )
                workers.append(worker)
                stack.callback(tasks.stop_client, worker, r["run"], __file__)

            request("pv_send")
            if command == PV:
                request("pv_select")
            deadline = time.monotonic() + (3300 if command == PV else 180)
            acted = exported = False
            previous = []
            while time.monotonic() < deadline:
                time.sleep(0.7)
                tasks.same_host(host, "BPV")
                if any(p.poll() not in (0, None) for p in workers):
                    raise ValueError("光伏步骤未完成，请核对原生命令、当前选取和 worker.log，未重发")
                if not acted and layout(control):
                    if command == PV:
                        if not (out / "modules.json").is_file():
                            raise ValueError("未找到本次光伏组件选取记录")
                        r["generation_settings"] = business_action(control, "precision")
                        (out / "precision.once").touch(exist_ok=False)
                        mark("精算 / 等待原生遮挡物选取")
                    else:
                        r["economic_settings"] = business_action(control, "calculate")
                        mark("计算经济效益")
                    acted = True
                if command == PV and "obstacles_selected" not in r and (out / "obstacles.json").is_file():
                    r["obstacles_selected"] = b.read(out / "obstacles.json")["count"]
                    mark("遮挡物选取已确认 / 等待逐时文件")
                if command == ECON and acted and not exported:
                    images = verify_pictures(path, start)
                    if export_ready(control, r["economic_settings"], images, previous):
                        if read_results(path)[0]["sources"] != r.get("pv_sources"):
                            raise ValueError("经济分析期间逐时文件发生变化")
                        request_economics(out, control, r["economic_settings"])
                        exported = True
                        r["pv_pictures"] = images
                        mark("原生图已核对 / 请求导出经济分析。未确认 Excel 文件")
                    previous = images
                if all(p.poll() == 0 for p in workers):
                    if not acted or (command == ECON and not exported):
                        if time.time() - start > 15:
                            raise ValueError("未观察到受支持的光伏业务窗口")
                        continue
                    if any(not f.is_file() for f in case_files(path)[: 2 if command == PV else 3]):
                        continue
                    tasks.idle_document(host, "BPV", path)
                    totals, _ = read_results(path, command == ECON, r.get("economic_settings"))
                    if (
                        totals["weather_site"] != r["weather_site"]
                        or totals["dataset"] != "中国气象局"
                        or totals["modules"] != b.read(out / "modules.json")["count"]
                    ):
                        raise ValueError("光伏地点、气象库或组件数量与选择不符")
                    if command == ECON and any(
                        totals["sources"].get(k) != v for k, v in r["pv_sources"].items()
                    ):
                        raise ValueError("经济分析期间逐时文件发生变化")
                    r.update(pv_sources=totals["sources"], pv_data_checked=True)
                    mark("核对 12 个月发电量" if command == PV else "经济分析 XML 与首年发电量相符")
                    break
            else:
                raise ValueError("原生光伏计算仍未确认，未重发，保留原窗口及输出")
    r.pop("pv_phase", None)


if __name__ == "__main__":
    stage_input(*sys.argv[1:])
