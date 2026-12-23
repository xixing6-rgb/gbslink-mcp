"""Run a fixed OEM report action on one test drawing, retaining the vendor's original output."""

import ctypes as ct
import re
import subprocess
import sys
import time
import uuid
import zipfile
from pathlib import Path
from defusedxml import ElementTree as ET
import native_params as n
import cad_binding
import native_tasks as tasks
import native_excel as excel
import report_progress as progress
from suite_profiles import REPORTS, report_menu_error, report_route

b, h = n.b, n.h
MARKERS = {
    "BECS": ("建筑节能设计报告书",),
    "TERA": ("住区热环境设计报告书",),
    "BESI": ("建筑能效测评报告书", "建筑能耗计算书"),
    "CEEB": ("碳排放计算专篇", "建筑碳排放", "建筑节能运行降碳报告书", "建筑可再生能源利用报告书", "建筑全能耗报告书"),
    "ITES": ("室内舒适温度达标比例报告", "自然室温", "室内热环境"),
    "SEDU": ("场地噪声", "室外噪声"),
    "BECH": ("全年负荷计算报告书",),
    "PHES": ("超低能耗", "近零能耗"),
    "BPV": ("光伏发电", "光伏分析"),
    "SPON": ("海绵城市设计专篇",),
    "VENT": ("室外通风", "室外风环境"),
    "SUN": ("日照分析",),
    "DALI": ("采光分析", "天然采光"),
}


def verify(file, module, settings=None):
    """Require readable Office XML and module-specific text, never a success message."""
    file = Path(file)
    if not file.is_file() or not 0 < file.stat().st_size <= excel.MAX_SIZE:
        raise ValueError("文件不存在、为空或过大")
    if module not in MARKERS:
        raise ValueError("报告模块不明确")
    if module == "BPV" and file.suffix.lower() == ".xls":
        import pv_excel

        stamp = h.digest(file)
        summary = pv_excel.verify(file)
        if h.digest(file) != stamp:
            raise ValueError("工作簿在核对时发生变化")
        return dict(path=str(file), sha256=stamp, bytes=file.stat().st_size, **summary)
    if module == "BECH" and file.suffix.lower() in (".xls", ".xlsx"):
        summary = excel.verify(file)
        return dict(path=str(file), sha256=h.digest(file), bytes=file.stat().st_size, **summary)
    if file.suffix.lower() != ".docx":
        raise ValueError("文件类型与模块不符")
    excel.office_zip(file)
    with zipfile.ZipFile(file) as z:
        if "word/document.xml" not in z.namelist():
            raise ValueError("缺少 Word 正文")
        files = ["word/document.xml"]
        words = []
        images = sum(
            item.filename.startswith("word/media/") and not item.is_dir() and item.file_size > 0
            for item in z.infolist()
        )
        for name in files:
            raw = z.read(name)
            if b"<!DOCTYPE" in raw:
                raise ValueError("文档声明异常")
            root = ET.fromstring(raw)
            words.extend(y.text or "" for y in root.iter() if y.tag.split("}")[-1] in ("t", "v"))
        text = re.sub(r"\s+", "", "".join(words))
        marker = next((k for k in MARKERS[module] if k in text), None)
        if not marker or len(text) < 100:
            raise ValueError("没有找到足够正文或模块标题")
        from report_content import carbon, template_check

        extra = template_check(module, text)
        if module == "SUN":
            import sun_tables
            extra["report_warnings"] = sun_tables.issues(text)
        if module == "SEDU":
            import noise_layout
            if noise_layout.oversized(root):
                extra["layout_warning"] = noise_layout.WARNING
        if module == "CEEB":
            import carbon_books
            book=next((k for k,v in carbon_books.TITLES.items() if text.startswith(v+"居住建筑")),None)
            extra.update(carbon_books.read(root,book) if book else carbon(root))
            if extra["carbon_totals"].get("review_reference"):
                extra["data_warning"] = "参照强度非正，不能据此判断降碳比例。请在新副本上核对负荷和能耗。"
            if "建筑运行碳排放指标不满足" in text:
                extra["native_conclusion"] = "不满足"
        if module == "BPV":
            from native_pv import report_match
            from pv_tables import compare

            if any(k not in text for k in ("经济效益分析", "减排效益分析", "年总发电量", "首年发电量")):
                raise ValueError("光伏报告缺少发电或经济效益章节")
            if settings and settings.get("capacity_kwp"):
                report_match(text, settings)
                if "monthly" in settings:
                    compared = compare(root, settings)
                    extra.update({k: compared[k] for k in (
                        "word_months_checked", "word_years_checked", "word_tables_match"
                    )})
        if module == "SPON":
            if any(k not in text for k in ("工程概况", "设计依据", "年径流总量控制率")):
                raise ValueError("海绵专篇缺少必要章节或指标")
            if settings and (
                settings["floor_area_m2"] not in text or settings["green_percent"] + "%" not in text
            ):
                raise ValueError("海绵专篇面积或绿地率与本次参数不符")
        return dict(
            path=str(file),
            sha256=h.digest(file),
            bytes=file.stat().st_size,
            characters=len(text),
            images=images,
            marker=marker,
            **extra,
        )


def office():
    import pythoncom as c, win32com.client as win

    rot = c.GetRunningObjectTable()
    ctx = c.CreateBindCtx(0)
    docs = {}
    for obj in rot:
        try:
            key = obj.GetDisplayName(ctx, None)
            if not re.fullmatch(r"(?:文字文稿|文档|Document|工作簿|Book)\d+", key):
                continue
            doc = win.Dispatch(rot.GetObject(obj).QueryInterface(c.IID_IDispatch))
            if not doc.Path and doc.Name == key:
                docs.setdefault(key, []).append(doc)
        except (AttributeError, c.com_error):
            continue
    return docs


def capture(module, prior, out, fmt="word", settings=None):
    """Only an unambiguous, new and complete unsaved document can be archived."""
    found = []
    for name, docs in office().items():
        if name in prior or len(docs) != 1:
            continue
        doc = docs[0]
        workbook = name.startswith(("工作簿", "Book"))
        if (fmt == "excel") != workbook:
            continue
        if workbook:
            if module != "BECH" or doc.HasVBProject or int(doc.FileFormat) not in (51, 56):
                continue
            if doc.Worksheets.Count != 1:
                continue
            sheet = doc.Worksheets(1)
            if (
                sheet.Range("A2").Value2 != "全年负荷"
                or not excel.headers_match(sheet.Range("A4:I4").Value2[0])
                or sheet.UsedRange.Rows.Count < 8760
            ):
                continue
        else:
            title = doc.Range(0, min(900, doc.Content.End - 1)).Text
            if not any(k in re.sub(r"\s+", "", title) for k in MARKERS[module]):
                continue
            if module == "SUN" and settings and settings.get("project") not in title:
                continue
            if doc.Content.End < 100 or (module == "BECH" and not doc.Application.Visible):
                continue
        found.append(doc)
    if len(found) != 1:
        return
    doc = found[0]
    ext = (".xls" if int(doc.FileFormat) == 56 else ".xlsx") if fmt == "excel" else ".docx"
    dest = out / (module + ext)
    if dest.exists() or doc.Path:
        raise ValueError("文稿状态改变")
    if fmt == "excel":
        doc.SaveCopyAs(str(dest))
    else:
        doc.SaveAs2(str(dest), 12)
    return verify(dest, module, settings)


HOURLY = "设计建筑->建筑 全年逐时负荷"
PV_PREREQUISITE = "先进行光伏计算，然后计算经济效益，最后再生成完整报告。"
PV_ECONOMICS = "先计算经济效益后再生成完整报告。"
RAIN_MISSING = "当前城市没有雨量数据，无法生成报告"


def prerequisite(m, prompt):
    if m == "BPV" and prompt.strip() in (PV_PREREQUISITE, PV_ECONOMICS):
        return prompt.strip()
    if m == "SPON" and prompt.strip() == RAIN_MISSING:
        return RAIN_MISSING + "。请核对项目城市和雨量库，程序不会自行替换地点。"


def form(m, path):
    import win32gui as g, win32process

    (pid,) = n.hosts(m)
    forms = []

    def check(w, _):
        if not g.IsWindowVisible(w) or not g.IsWindowEnabled(w) or g.GetClassName(w) != "#32770":
            return
        if win32process.GetWindowThreadProcessId(w)[1] != pid:
            return
        parent = g.GetAncestor(w, 3)
        if (
            not parent
            or (
                g.IsWindowEnabled(parent)
                and not ((m, g.GetWindowText(w)) in (("PHES", "能耗结果"), ("BECH", HOURLY)))
            )
            or win32process.GetWindowThreadProcessId(parent)[1] != pid
        ):
            return
        if not cad_binding.matches(m, path, pid, parent):
            return
        forms.append((w, g.GetWindowText(w)))

    g.EnumWindows(check, None)
    return forms[0] if len(forms) == 1 else (None, None)


def step(m, path, seen, record=None):
    import win32gui as g

    w, title = form(m, path)
    if not w or (w, title) in seen:
        return
    if m == "CEEB" and title == "选择模版":
        raise ValueError("碳排放报告书遇到模版选择。已保留窗口，没有确认专篇或发送插入点。")

    def control(i, kind):
        c = g.GetDlgItem(w, i)
        if not c or not g.IsWindowVisible(c) or not g.IsWindowEnabled(c) or g.GetClassName(c) != kind:
            raise ValueError("控件不匹配")
        return c

    def button(i, label, selected=False):
        c = control(i, "Button")
        if n.read_text(c) != label or selected and n.api(c, 240) != 1:
            raise ValueError("报告选项与已验证布局不符")
        return c

    def choose(i, label):
        c = control(i, "ListBox")
        if g.GetWindowLong(c, -16) & 0x30 or n.api(c, 392) != 0 or n.api(c, 394, 0) > 120:
            raise ValueError("请核对模板或评价标准")
        buf = ct.create_unicode_buffer(128)
        n.api(c, 393, 0, ct.addressof(buf))
        if buf.value != label:
            raise ValueError("模板或评价标准不符")

    ident, caption = 1, "确定"
    if m == "SUN" and title == "日照报告" and record is not None:
        import sun_profile
        caption = sun_profile.cover(w, path, record)
    elif m == "BECH" and title == "全年负荷计算设置" and record and record["calculate"]:
        button(1203, "计算新风", True)
        button(1212, "全年", True)
        site = n.read_text(control(1222, "ComboBox"))
        dataset = n.read_text(control(1221, "ComboBox"))
        if not site or not dataset or (record.get("weather_site") and site != record["weather_site"]):
            raise ValueError("气象地点不匹配或气象数据缺失，未启动计算")
        record["settings"] = dict(weather_site=site, dataset=dataset, yearly=True, fresh_air=True)
        caption = "计算(&O)"
    elif m == "BECH" and title == "选择逐时数据类型":
        button(1060, "建筑整体", True)
        button(1062, "指定系统")
        caption = "浏览结果"
    elif m == "BECH" and title == HOURLY and record:
        if not any(k[1] == "选择逐时数据类型" for k in seen):
            raise ValueError("未确认本次打开的负荷结果窗口")
        button(1048, "计算结果", True)
        button(1248, "Word计算书")
        button(1167, "导出Excel")
        ident, caption = (1167, "导出Excel") if record["format"] == "excel" else (1248, "Word计算书")
        record["export_window"] = w
    elif m == "BPV" and title == "ZWCAD" and record is not None:
        from native_pv import report_allowed

        if not report_allowed(record):
            ident, caption = 7, "否(&N)"
            record["warning_declined"] = True
        else:
            ident, caption = 6, "是(&Y)"
    elif m == "SPON" and title == "ZWCAD":
        reason = prerequisite(m, n.read_text(control(65535, "Static")))
        if not reason:
            return
        c = button(2, "确定")
        if form(m, path) != (w, title):
            raise ValueError("窗口已改变")
        g.PostMessage(w, n.WM_COMMAND, 2, c)
        raise ValueError(reason)
    elif m == "SPON" and title == "海绵专篇" and record is not None:
        if record.get("export_window"):
            raise ValueError("海绵专篇窗口已重建，未重发")
        button(2, "退出")
        button(1035, "保存")
        button(1110, "示意图")
        import sponge_profile as sponge

        edits = {key: control(i, "Edit") for key, (i, _) in sponge.FIELDS.items()}
        zone = n.read_text(control(1108, "ComboBox")).strip()

        def guard():
            if (form(m, path) != (w, title) or n.read_text(control(1108, "ComboBox")).strip() != zone
                    or any(control(sponge.FIELDS[k][0], "Edit") != c or g.GetWindowLong(c, -16) & 0x20
                           for k, c in edits.items())):
                raise ValueError("海绵专篇当前图纸或工程概况字段变化")
            button(1013, "生成专篇")
            button(2, "退出")

        overview = record.get("sponge_overview", {})
        if overview:
            captions = set()

            def add_labels(c, _):
                if g.IsWindowVisible(c) and g.GetClassName(c) == "Static":
                    captions.add(n.read_text(c).strip())

            g.EnumChildWindows(w, add_labels, None)
            if not {v[1] for v in sponge.FIELDS.values()} <= captions:
                raise ValueError("海绵专篇字段标题与支持版本不符，未填写")
        try:
            fields = sponge.fill(edits, guard, overview, zone, record)
        except ValueError:
            if record.get("missing_inputs") and not record.get("overview_filled"):
                record["empty_form_exit_requested"] = sponge.leave_empty(w, edits, guard)
            raise
        area, green = fields["floor_area_m2"], fields["green_percent"]
        options = ["下沉式绿地", "雨水花园", "生态植草沟", "透水铺装", "绿色屋顶", "雨水调蓄池", "截留设施"]
        selected = [s for i, s in enumerate(options, 1133) if n.api(button(i, s), 240) == 1]
        record["settings"] = dict(floor_area_m2=area, green_percent=green, zone=zone, measures=selected)
        from sponge_data import fingerprints
        record["overview_sha256"] = fingerprints(fields)
        record["export_window"] = w
        ident, caption = 1013, "生成专篇"
    elif m == "TERA" and title == "选择报告书":
        button(2032, "规定性设计", True)
        button(2034, "自动截取场地平面图、鸟瞰图", True)
    elif m == "BESI" and title == "能耗报告":
        button(230, "能耗计算书(&N)", True)
        caption = "确 定 (&O)"
    elif m == "PHES" and title == "能耗结果":
        ident, caption = 382, "报告书"
    elif m == "PHES" and title == "选择报告书":
        button(248, "报告书", True)
    elif (
        m == "PHES"
        and title == "ZWCAD"
        and n.read_text(control(65535, "Static")) == "未进行过【负荷计算】，是否现在计算负荷？"
    ):
        ident, caption = 6, "是(&Y)"
    elif m == "ITES" and title == "自然室温计算设置":
        if n.read_text(control(2032, "ComboBox")) != "整个图形":
            raise ValueError("非整图模式")
        button(2029, "计算完成后输出报告书", True)
        caption = "确定(&O)"
    elif m == "ITES" and title == "标准选择":
        choose(1454, "《绿色建筑评价标准》2024")
    elif m == "SEDU" and re.fullmatch(r"场地噪声报告书-统计结论:.{1,28}", title):
        note = g.GetDlgItem(w, 344)
        if note and g.IsWindowVisible(note) and "未准备好" in n.read_text(note):
            raise ValueError("缺少噪声彩图，请先完成计算及彩图分析")
        caption = "输出报告书"
    else:
        return
    c = button(ident, caption)
    if form(m, path) != (w, title):
        raise ValueError("窗口已改变")
    g.PostMessage(w, n.WM_COMMAND, ident, c)
    seen.add((w, title))
    return title + " / " + caption


def finish_sponge(path, prior, record):
    """This modal stays open during and after export. Wait for the new report before leaving."""
    import win32gui as g

    w = record.get("export_window")
    if not w or form("SPON", path) != (w, "海绵专篇") or record.get("closed_report_dialog"):
        return
    docs = []
    for name, group in office().items():
        if name in prior or len(group) != 1 or name.startswith(("工作簿", "Book")):
            continue
        doc = group[0]
        if doc.Path or doc.Content.End < 500:
            continue
        text = re.sub(r"\s+", "", doc.Range(0, min(doc.Content.End - 1, 50000)).Text)
        if (
            MARKERS["SPON"][0] in text
            and "年径流总量控制率" in text
            and record["settings"]["floor_area_m2"] in text
            and record["settings"]["green_percent"] + "%" in text
        ):
            docs.append((name, doc.Content.End))
    if len(docs) != 1:
        record.pop("document_probe", None)
        return
    if record.get("document_probe") != docs[0]:
        record["document_probe"] = docs[0]
        return
    c = g.GetDlgItem(w, 2)
    if (
        g.GetClassName(c) != "Button"
        or not g.IsWindowEnabled(c)
        or n.read_text(c) != "退出"
        or n.read_text(g.GetDlgItem(w, 1013)) != "生成专篇"
        or form("SPON", path) != (w, "海绵专篇")
    ):
        raise ValueError("海绵专篇界面变化，保留当前窗口")
    g.PostMessage(w, n.WM_COMMAND, 2, c)
    record.pop("document_probe", None)
    record["closed_report_dialog"] = True
    return "海绵专篇 / 退出"


def config(m, calculate, ceeb_book=""):
    import carbon_books
    carbon_books.validate(m,calculate,ceeb_book)
    if m not in REPORTS:
        raise ValueError("模块错误")
    route = report_route(m, b.CAT[m]["actions"], calculate)
    if ceeb_book:
        route=route[:1]
    if calculate and not route:
        raise ValueError("仅 ITES、PHES、BECH、BPV、CEEB、SEDU 有联合计算入口")
    if m == "PHES" and not calculate:
        raise ValueError("PHES 需显式允许随报告计算负荷和能耗")
    for item in route:
        if not item["matched"]:
            raise ValueError(report_menu_error(m, item))
    # Some routes use verified preliminary stages before dispatching the report.
    return route[-1]["command"]


def document_files(folder, fmt):
    from artifact_tools import candidates

    exts = (".xlsx", ".xls") if fmt == "excel" else (".docx",)
    return {p for p in candidates(folder, "office") if p.suffix.lower() in exts}


def run_work(out, r):
    m = r["module"]
    path = h.case_path(m, r["drawing"])
    doc = tasks.idle_document(r["host"], m, path)
    with cad_binding.bound(m, path, doc):
        del doc
        return _run_bound(out, r)


def _run_bound(out, r):
    import shutil

    m = r["module"]
    path = h.case_path(m, r["drawing"])
    if h.digest(path) != r["drawing_sha256"] or config(m, r["calculate"],r.get("ceeb_book","")) != r["command"]:
        raise ValueError("图纸或命令已改变")
    host = r["host"]
    tasks.same_host(host, m)
    r.update(state="dispatching", steps=[])
    verification_settings = None

    def save():
        r["updated"] = time.time()
        b.save(out / "report.json", r)

    if m == "SEDU" and r["calculate"]:
        import native_noise

        native_noise.calculate(out, r, save, Path(__file__).resolve())
        r["state"] = "dispatching"
    if m == "CEEB" and r["calculate"]:
        import native_carbon

        native_carbon.calculate(out, r, save, Path(__file__).resolve())
        if r.get("ceeb_book"):
            if r.get("state")!="exported" or not r.get("export_verified"):
                raise ValueError("住宅报告未完成")
            return
        r["state"] = "dispatching"
    if m == "BPV":
        import native_pv as pv

        if r["calculate"]:
            pv.calculate(out, r, save)
            r["state"] = "dispatching"
        if all(file.exists() for file in pv.case_files(path)):
            totals, _ = pv.read_results(path, True, r.get("economic_settings"))
            if r.get("pv_sources") and totals["sources"] != r["pv_sources"]:
                raise ValueError("光伏数据文件与本次计算不符")
            r["pv_sources"] = totals["sources"]
            verification_settings = totals
            r["settings"] = {
                k: totals[k] for k in ("weather_site", "capacity_kwp", "first_year_mwh", "modules")
            }
    if m == "SUN":
        import native_sun
        native_sun.prepare(out, r, path, save)
        verification_settings = r["sun_overview"]
    progress.mark(r, "preparing", save)
    prior = office()
    old = document_files(path.parent, r["format"])
    progress.mark(r, "command", save)
    seen = set()
    args = [sys.executable, "-X", "utf8", str(Path(__file__).resolve()), "dispatch", r["run"]]
    with subprocess.Popen(
        args, cwd=b.BASE, creationflags=subprocess.CREATE_NO_WINDOW, stdin=subprocess.DEVNULL
    ) as worker:
        try:
            until = time.monotonic() + r["timeout_s"] - 5
            ended = None
            last_new = None
            next_probe = 0
            while time.monotonic() < until:
                time.sleep(0.8)
                tasks.same_host(host, m)
                progress.mark(r, r["report_phase"], save)
                if worker.poll() in (10, 11) and m == "BPV":
                    raise ValueError(PV_PREREQUISITE if worker.poll() == 10 else PV_ECONOMICS)
                if worker.poll() not in (None, 0):
                    raise ValueError("原生命令派发失败或当前图纸忙")
                # BECH and PHES can open a second, modeless result window AFTER SendCommand.
                if worker.poll() is None or m in ("BECH", "PHES"):
                    action = step(m, path, seen, r)
                    if not action and m == "SPON" and r.get("export_window"):
                        action = finish_sponge(path, prior, r)
                    if action:
                        r["steps"].append(action)
                        r.update(state="working")
                        progress.mark(r, "dialog", save, force=True)
                        if m == "SUN":
                            import native_sun
                            native_sun.select(out, r, path, save)
                        if r.get("warning_declined"):
                            raise ValueError(
                                "原生软件提示经济效益极低。已停止报告输出，请核对工况。保留该警告输出报告时需显式设置 export_despite_pv_warning。"
                            )
                        continue
                if worker.poll() is None:
                    continue
                if m == "SUN" and not r.get("sun_trace_sha256"):
                    raise ValueError("日照报告命令提前退出，未确认选表")
                if m == "PHES" and not any("选择报告书" in x for x in r["steps"]):
                    continue
                if m == "BECH":
                    import win32gui as gui

                    w = r.get("export_window")
                    if not w:
                        continue
                    if gui.IsWindow(w) and not gui.IsWindowEnabled(w):
                        continue
                if ended is None:
                    ended = time.monotonic()
                    r.update(state="waiting_document")
                    progress.mark(r, "document", save)
                now = time.monotonic()
                if now - ended < 2 or now < next_probe:
                    continue
                next_probe = now + 2
                new = document_files(path.parent, r["format"]) - old
                evidence = None
                settings = verification_settings or r.get("settings")
                if len(new) > 1:
                    raise ValueError("检测到多份新文稿，无法确定来源")
                if new:
                    progress.mark(r, "file", save)
                    (src,) = new
                    sig = (src, src.stat().st_size, src.stat().st_mtime_ns)
                    if now - ended > 90:
                        break
                    if last_new != sig:
                        last_new = sig
                        continue
                    try:
                        original = verify(src, m, settings)
                    except (OSError, zipfile.BadZipFile, ValueError):
                        r["last_check"] = "新文件未通过正文或时序核验"
                        continue
                    dest = out / (m + src.suffix.lower())
                    if dest.exists():
                        raise ValueError("目标文件已存在")
                    shutil.copyfile(src, dest)
                    evidence = verify(dest, m, settings)
                    if original["sha256"] != evidence["sha256"] or h.digest(src) != evidence["sha256"]:
                        raise ValueError("文稿仍有变化，保留副本供检查")
                else:
                    progress.mark(r, "office", save)
                    evidence = capture(m, prior, out, r["format"], settings)
                if evidence:
                    progress.mark(r, "checking", save)
                    tasks.same_host(host, m)
                    if h.digest(path) != r["drawing_sha256"]:
                        raise ValueError("报告期间工作图文件发生变化，未确认文稿归属")
                    if m == "BPV" and r.get("pv_sources"):
                        if pv.read_results(path, True)[0]["sources"] != r["pv_sources"]:
                            raise ValueError("光伏文件在报告导出过程中已改变")
                        evidence["pv_totals_checked"] = True
                    if m == "CEEB" and r["calculate"]:
                        import carbon_data

                        carbon_data.confirm_report(path, r, evidence)
                    if m == "SEDU" and r["calculate"]:
                        import noise_data

                        noise_data.confirm_report(path, r, evidence)
                    if m == "SUN":
                        import sun_tables
                        sun_tables.confirm(path, r, evidence)
                    if m == "SPON":
                        import sponge_data
                        sponge_data.confirm(r, evidence)
                    r.update(state="exported", report=evidence, export_verified=True, ended=time.time())
                    # Only release the modeless browser created by this task after a verified export.
                    if m == "BECH":
                        import win32gui as gui

                        window = r["export_window"]
                        if form(m, path) == (window, HOURLY) and gui.GetAncestor(window, 3) == host["hwnd"]:
                            gui.PostMessage(window, 16, 0, 0)
                            r["browser_close_requested"] = True
                    if m == "BPV" and r["calculate"] and r.get("pv_export_guard"):
                        r["pv_excel_requested"] = True
                    progress.mark(r, "exported", save)
                    if r.get("pv_excel_requested"):
                        import pv_excel_export

                        pv_excel_export.automatic(out, r["run"])
                    return
                if now - ended > 90:
                    break
            raise ValueError("未确认唯一新报告，保留现场，不自动重发")
        finally:
            if worker.poll() is None:
                tasks.stop_client(worker, r["run"], __file__)


def read(run):
    record = tasks.read_state(n.ROOT, run, "report.json")
    if record.get("export_verified"):
        item = record["report"]
        path = Path(item["path"])
        if (
            path.parent != n.ROOT / run
            or path.resolve() != path
            or not path.is_file()
            or path.stat().st_size != item["bytes"]
            or h.digest(path) != item["sha256"]
        ):
            record.update(state="evidence_changed", export_verified=False, reason="文稿已改变或缺失")
    return record


def status(run, inspect_files=False):
    """Describe the original job. A late or unrelated document never upgrades its receipt."""
    rec = read(run)
    if rec.get("module") == "BPV" and rec.get("export_verified") and rec.get("pv_excel_requested"):
        import pv_excel_export

        rec["pv_excel"] = pv_excel_export.linked(rec)
        if rec["pv_excel"]["state"] == "working":
            rec.update(state="working", report_phase="checking")
    if rec.get("module") == "SPON" and rec.get("export_verified"):
        import sponge_data
        try:
            result = sponge_data.review(rec)
            rec.update(sponge_sources_current=True, sponge_warnings=result["warnings"],
                       sponge_echo=result["overview"], sponge_disagreements=result["disagreements"])
        except (OSError, KeyError, TypeError, ValueError, zipfile.BadZipFile, ET.ParseError):
            rec["sponge_sources_current"] = False
    if rec.get("module") == "CEEB" and rec.get("export_verified") and rec.get("state") == "exported":
        import carbon_data

        try:
            current = verify(Path(rec["report"]["path"]), "CEEB")
            if current["sha256"] != rec["report"]["sha256"]:
                raise ValueError("碳排文稿在复核时发生变化")
            rec["report"].update(current)
            if rec.get("calculate") and rec["report"].get("carbon_totals_checked"):
                carbon_data.confirm_report(h.case_path("CEEB", rec["drawing"]), rec, current)
                rec["carbon_sources_current"] = True
        except (OSError, KeyError, TypeError, ValueError, zipfile.BadZipFile):
            rec["carbon_sources_current"] = False
    if rec.get("module") == "SUN" and rec.get("export_verified") and rec.get("sun_snapshot"):
        import sun_review
        try:
            result, _ = sun_review.review(rec)
            rec["sun_warnings"] = result["warnings"]
            rec["sun_sources_current"] = True
        except (OSError, KeyError, TypeError, ValueError, zipfile.BadZipFile, ET.ParseError):
            rec["sun_sources_current"] = False
    if rec.get("module") == "SEDU" and rec.get("export_verified") and rec.get("calculate"):
        import noise_data

        try:
            noise_data.confirm_report(h.case_path("SEDU", rec["drawing"]), rec, rec["report"].copy())
            rec["noise_sources_current"] = True
        except (OSError, KeyError, TypeError, ValueError, zipfile.BadZipFile, ET.ParseError):
            rec["noise_sources_current"] = False
    rec["monitor"] = progress.describe(rec)
    if inspect_files:
        rec["file_check"] = progress.inspect_files(rec, n.ROOT)
    return rec


def start(
    module,
    drawing,
    execute=False,
    calculate=False,
    report_format="auto",
    weather_site="",
    export_despite_pv_warning=False,
    sponge_overview=None,
    noise_area_m2=0,
    sun_overview=None,
    ceeb_book="",
):
    import sponge_profile
    import sun_profile

    m = b.module(module)
    details = sun_profile.validate(m, {} if sun_overview is None else sun_overview)
    overview = sponge_profile.validate(m, {} if sponge_overview is None else sponge_overview)
    path = h.case_path(m, drawing)
    if export_despite_pv_warning and m != "BPV":
        raise ValueError("经济效益警告只适用于 BPV")
    fmt = ("excel" if m == "BECH" else "word") if report_format == "auto" else report_format
    if fmt not in ("excel", "word") or (fmt == "excel" and m != "BECH"):
        raise ValueError("暖通支持 excel 或 word，其余模块仅支持 word")
    if weather_site and (m not in ("BECH", "BPV") or not calculate):
        raise ValueError("气象地点核对仅用于 BECH、BPV 新计算")
    if type(noise_area_m2) is not int or (noise_area_m2 and (m != "SEDU" or not calculate)):
        raise ValueError("noise_area_m2 仅用于 SEDU 声环境新计算")
    if m == "BPV" and calculate:
        from native_pv import ensure_empty

        if not weather_site:
            raise ValueError("BPV 整图精算要求指定原生气象地点 weather_site，程序不会代选城市")
        ensure_empty(path)
    r = dict(
        module=m,
        drawing=str(path),
        command=config(m, calculate,ceeb_book),
        route=report_route(m, b.CAT[m]["actions"], calculate),
        calculate=calculate,
        export_despite_pv_warning=export_despite_pv_warning,
        format=fmt,
        state="preview",
        export_verified=False,
        simulation_verified=False,
        weather_site=h.clean(weather_site) if weather_site else "",
        timeout_s=5400 if m == "BECH" and fmt == "excel" else (1200 if calculate else 480),
    )
    if m == "SUN":
        import native_sun

        if execute:
            native_sun.fresh(path)
        r.update(sun_overview=details)
        r.update(scope="仅支持同一副本已有三张原生表的日照样图。按表上工程名核对，读取既有统计，不启动新计算。",
                 requires_new_copy=bool(native_sun.snapshots(path)),
                 sun_fields={k: v[1] for k, v in sun_profile.FIELDS.items()})
    if m == "SEDU" and calculate:
        import noise_data

        noise_data.area_input(noise_area_m2)
        noise_data.require_empty(path)
        r.update(
            noise_area_m2=noise_area_m2,
            stages=["LJ_ZS_ZSJS", "LJ_ZS_ZSBG"],
            timeout_s=1800,
            scope="实验功能。仅支持有上次矩形范围、平面 20×20 米、离地 1.5 米和立面 3×3 米的精算副本。核对范围后生成昼夜 BMP、原生数据及 Word。",
        )
    if m == "CEEB":
        r.update(
            scope="碳排放报告书。使用当前副本已有结果，不触发专篇插图，不代选计算标准。",
            menu_label="报告书",
        )
        if calculate:
            import carbon_data

            carbon_data.require_empty(path)
            r.update(
                scope="试验功能，仅适配公共建筑快速计算。全新副本，补算负荷，沿用能耗可选项，不更改标准。核对两套原生结果后另发报告书。",
                stages=["LJ_TPJS", "LJ_TPBG"],
            )
            if ceeb_book:
                from carbon_scope import REPORTS as books
                r.update(ceeb_book=ceeb_book,menu_label=books[ceeb_book][1],route=r["route"][:1],
                         scope="仅适配住宅四项全选的新副本。结果页内选择指定报告并核对原生数据，不生成参照值。",
                         stages=["LJ_TPJS","计算设置","输出报告",books[ceeb_book][1]])
    if m == "SPON":
        r["sponge_overview"] = overview
        r["overview_fields"] = {k: t for k, (_, t) in sponge_profile.FIELDS.items()}
    if m == "BPV" and calculate:
        r.update(
            timeout_s=4200,
            stages=["LJ_RZ_GFFD", "LJ_RZ_JJXY", "LJ_RZ_GFBG"],
            scope="实验功能。整图组件及遮挡物，沿用当前光伏设置和快速估算的经济参数。要求独立新副本。",
        )
    if not execute:
        return r
    try:
        r["host"] = tasks.pin(m, path, report=True)
    except tasks.HostUnavailable as exc:
        return exc.result(r)
    out = n.ROOT / uuid.uuid4().hex
    out.mkdir(parents=True)
    r.update(run=out.name, state="queued", time=time.time(), drawing_sha256=h.digest(path))
    return tasks.spawn(out / "report.json", r, __file__)


def main(op, run):
    r = read(run)
    out = n.ROOT / run
    if op == "run":
        tasks.supervise(n.ROOT, run, "report.json", __file__, r["timeout_s"])
    elif op == "execute" and r["state"] == "starting":
        try:
            run_work(out, r)
        except Exception as exc:
            r.update(state="blocked", reason=str(exc)[:240], ended=time.time())
            b.save(out / "report.json", r)
    elif op == "noise_send" and r["state"] == "working":
        import native_noise

        native_noise.send(out, r)
    elif op == "ceeb_send" and r["state"] == "working":
        import native_carbon

        native_carbon.send(out, r)
    elif op == "dispatch" and r["state"] == "dispatching":
        m = r["module"]
        path = h.case_path(m, r["drawing"])
        doc = tasks.idle_document(r["host"], m, path)
        command = config(m, r["calculate"])
        if command != r["command"] or h.digest(path) != r["drawing_sha256"]:
            raise ValueError("派发前身份发生变化")
        if m == "CEEB" and r["calculate"]:
            import carbon_data

            if (not all((out / ("ceeb-" + k + ".once")).is_file()
                        for k in ("send", "load", "energy", "result"))
                    or carbon_data.read_pair(path, r["carbon_started"])["sources"] != r["carbon_sources"]):
                raise ValueError("碳排报告前的阶段或计算文件不完整")
        if m == "SEDU" and r["calculate"]:
            import native_noise

            native_noise.check_stages(out, r, path)
        if m == "SUN":
            import native_sun
            native_sun.before_dispatch(out, r, path, doc)
        (out / "report-send.once").touch(exist_ok=False)
        doc.SendCommand(command + "\n")
        prompt = str(doc.GetVariable("LASTPROMPT"))
        if m == "BPV" and prerequisite(m, prompt):
            sys.exit(10 if prompt.strip() == PV_PREREQUISITE else 11)
        if command in prompt and "未知命令" in prompt:
            raise ValueError("中望未加载该菜单命令")
    else:
        raise ValueError("状态不允许重新派发")


if __name__ == "__main__":
    main(*sys.argv[1:])
