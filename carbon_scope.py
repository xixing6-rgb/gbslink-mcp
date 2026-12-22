"""Restricted CEEB 2025 life cycle settings. Never writes or toggles a checkbox."""

from __future__ import annotations

import cad_binding
import native_tasks as tasks

LABELS = {
    1: "确定",
    2: "取消",
    353: "可选项▼",
    363: "建筑材料生产和运输",
    364: "建筑建造和拆除",
    365: "建筑运行",
    366: "碳汇",
    374: "计算选项",
}
CHOICES = (363, 364, 365, 366)
SCOPE_ERROR = "碳排计算设置或报告选项不符合已验证的布局，未提交该窗口"


REPORTS = {
    "lifecycle": (246, "全生命周期碳排放报告书"),
    "renewable": (227, "可再生能源利用报告书"),
    "energy": (247, "建筑能耗报告书"),
}
BOOKS = {1: "确定", 2: "取消", 250: "城科会模板", **dict(REPORTS.values())}


def options(path, host):
    return _controls(
        path, host, "计算设置", LABELS, {k: 3 for k in CHOICES} | {374: 7}, {k: 1 for k in CHOICES}
    )


def _controls(path, host, caption_expected, labels, styles, checks, hidden=()):
    import win32gui as g
    import win32process as wp

    import native_params as n
    import native_report as report
    from cad_runtime import window_state

    tasks.same_host(host, "CEEB")
    frame = host["hwnd"]
    pid = host["pid"]
    w, title = report.form("CEEB", path)
    if not w or title != caption_expected:
        return None
    state = window_state(pid, path)
    mdi = cad_binding.active_child(pid, frame)
    if (
        not mdi
        or not state.get("modal")
        or state["main_hwnd"] != frame
        or state.get("title_match") is False
        or state.get("protected")
        or state.get("login")
        or state.get("license_disconnected")
        or state.get("license_review")
        or g.GetAncestor(w, 3) != frame
        or g.IsWindowEnabled(frame)
        or not g.IsWindowVisible(w)
        or not g.IsWindowEnabled(w)
        or not cad_binding.matches("CEEB", path, pid, frame)
    ):
        raise ValueError(SCOPE_ERROR)
    visible = []

    def visit(c, _):
        if g.IsWindowVisible(c):
            visible.append(c)

    g.EnumChildWindows(w, visit, None)
    ids = {k: g.GetDlgItem(w, k) for k in labels}
    if len(visible) != len(labels) - len(hidden) or set(visible) != {
        v for k, v in ids.items() if k not in hidden
    }:
        raise ValueError(SCOPE_ERROR)
    for key, caption in labels.items():
        c = ids[key]
        style = styles.get(key, 0)
        if (
            not c
            or g.GetParent(c) != w
            or wp.GetWindowThreadProcessId(c)[1] != pid
            or g.GetDlgCtrlID(c) != key
            or g.GetClassName(c) != "Button"
            or not g.IsWindowEnabled(c)
            or (g.GetWindowLong(c, -16) & 15) not in ((0, 1) if key == 1 else (style,))
            or n.read_text(c) != caption
            or (key in checks and n.api(c, 240) != checks[key])
        ):
            raise ValueError(SCOPE_ERROR)
    if report.form("CEEB", path) != (w, title) or cad_binding.active_child(pid, frame) != mdi:
        raise ValueError(SCOPE_ERROR)
    return w, ids[1], mdi


def accept(path, host, target, folder):
    import win32gui as g

    from native_params import WM_COMMAND

    if not target or options(path, host) != target:
        raise ValueError(SCOPE_ERROR)
    w, button, _ = target
    (folder / "ceeb-scope.once").touch(exist_ok=False)
    g.PostMessage(w, WM_COMMAND, 1, button)


def result_sources(path, since, target):
    import carbon_data as c

    base = c.folder(path)
    designs = list(base.glob("*_CEEB.esr"))
    if len(designs) != 1 or len(list(base.glob("*_CEEB.nr"))) != 1 or list(base.glob("*_CEEB_REF.*")):
        raise ValueError("需要一组本次生成且无参照文件的碳排设计数据")
    x = designs[0]
    f = x.with_suffix(".nr")
    esr, a = c._xml(x, since, "Root")
    nr, b = c._xml(f, since, "ResRoot")
    design = c._read_load(esr, nr)
    if not target or abs(design["area_m2"] - target[2]) > 0.01 or target[3] <= 0:
        raise ValueError("碳排结果页面积或寿命与设计数据不符")
    project = x.name.removesuffix("_CEEB.esr").strip()
    if not project:
        raise ValueError("住宅计算项目名缺失")
    keys = (
        "E_TolEnergy",
        "E_TolEnergyRequire",
        "E_BudDemandQ",
        "E_RenewSupplyQ",
        "RenewRatio",
        "E_SolarWater",
        "E_Ac",
        "E_He",
        "E_Li",
        "E_AcPowerEnergy",
        "E_OtherEnergy",
    )
    values = {}
    for key in keys:
        entries = esr.findall(key)
        if len(entries) != 1 or len(entries[0]):
            raise ValueError("住宅能耗数据字段缺少或重复")
        values[key] = c.number(entries[0].text)
    return {
        "sources": {x.name: a, f.name: b},
        "project": project,
        "design": design,
        "values": values,
        "years": target[3],
        "display_area_m2": target[2],
    }


def request_report(path, host, target, folder, since, expected):
    """Release one exact output request from the all-phases summary."""
    import win32gui as g
    import win32process as wp

    import native_carbon
    import native_params as n

    if (
        not (folder / "ceeb-scope.once").is_file()
        or not target
        or native_carbon.result_window(path, host) != target
        or expected != result_sources(path, since, target)
    ):
        raise ValueError("碳排结果页或数据已改变，未请求报告")
    w = target[0]
    button = g.GetDlgItem(w, 353)
    if (
        not button
        or g.GetDlgCtrlID(button) != 353
        or g.GetParent(button) != w
        or not g.IsWindowEnabled(button)
        or not g.IsWindowVisible(button)
        or g.GetClassName(button) != "Button"
        or wp.GetWindowThreadProcessId(button)[1] != host["pid"]
        or n.read_text(button) != "输出报告"
        or native_carbon.result_window(path, host) != target
    ):
        raise ValueError("碳排输出报告按钮与当前窗口不符")
    (folder / "ceeb-scope-report.once").touch(exist_ok=False)
    g.PostMessage(w, n.WM_COMMAND, 353, button)


def current_book(path, host, target):
    """2025 remembers the previous radio choice even across new drawings."""
    import win32gui as g

    import native_params as n
    import native_report as r

    tasks.same_host(host, "CEEB")
    w, title = r.form("CEEB", path)
    if not w or title != "选择报告书":
        return None, None
    selected = []
    for book, (cid, label) in REPORTS.items():
        child = g.GetDlgItem(w, cid)
        if (
            not child
            or g.GetParent(child) != w
            or g.GetClassName(child) != "Button"
            or n.read_text(child) != label
        ):
            raise ValueError("住宅报告书单选项标签已变化")
        state = n.api(child, 240)
        if state not in (0, 1):
            raise ValueError("住宅报告书单选项状态异常")
        if state:
            selected.append(book)
    if len(selected) != 1:
        raise ValueError("住宅报告书需唯一单选项")
    book = selected[0]
    current = selector(path, host, target, book)
    if not current or current[0] != w:
        raise ValueError("选择报告书窗口已经切换")
    return book, current


def selector(path, host, target, book):
    import win32gui as g
    import win32process as wp

    ids = [v[0] for v in REPORTS.values()]
    key = REPORTS[book][0]
    result = _controls(
        path,
        host,
        "选择报告书",
        BOOKS,
        dict.fromkeys(ids, 9) | {250: 3, 1: 1},
        {k: int(k == key) for k in ids} | {250: 0},
        hidden=() if book == "lifecycle" else (250,),
    )
    if not result:
        return None
    frame = host["hwnd"]
    w = target[0]
    if (
        result[2] != target[1]
        or not g.IsWindow(w)
        or not g.IsWindowVisible(w)
        or g.IsWindowEnabled(w)
        or g.GetAncestor(w, 3) != frame
        or wp.GetWindowThreadProcessId(w)[1] != host["pid"]
        or g.GetClassName(w) != "#32770"
        or g.GetWindowText(w) != "碳排放"
    ):
        raise ValueError("碳排结果窗口改变，未输出报告")
    return result


def confirm_book(path, host, target, folder, since, expected, choice, book):
    import win32gui as g

    import native_params as n

    if (
        not (folder / "ceeb-scope-report.once").is_file()
        or not choice
        or result_sources(path, since, target) != expected
        or selector(path, host, target, book) != choice
    ):
        raise ValueError("碳排选择报告书与已验证的单选项不一致")
    w, button, _ = choice
    (folder / "ceeb-scope-choose.once").touch(exist_ok=False)
    g.PostMessage(w, n.WM_COMMAND, 1, button)


def switch_book(path, host, target, folder, since, expected, choice, book):
    """Only a named report radio button in the new dialog. Never touch the calculation or template."""
    import win32gui as g

    selected, original = current_book(path, host, target)
    if (
        selected == book
        or book not in REPORTS
        or not (folder / "ceeb-scope-report.once").is_file()
        or not choice
        or result_sources(path, since, target) != expected
        or original != choice
        or selector(path, host, target, selected) != choice
    ):
        raise ValueError("选择报告书当前选项发生变化")
    ctrl = g.GetDlgItem(choice[0], REPORTS[book][0])
    (folder / "ceeb-scope-switch.once").touch(exist_ok=False)
    g.PostMessage(ctrl, 0x00F5, 0, 0)  # BM_CLICK on this radio button, no focus or pointer manipulation


def document(prior, book, project):
    import native_report
    from carbon_books import TITLES
    from report_content import _plain

    docs = native_report.office()
    new = [k for k in docs if k not in prior and not k.startswith(("Book", "工作簿"))]
    if not new:
        return None, None
    if len(new) != 1 or len(docs[new[0]]) != 1:
        raise ValueError("存在多份新文稿，未选择或另存")
    doc = docs[new[0]][0]
    n = doc.Content.End
    if n < 100 or doc.Path:
        return None, None
    head = _plain(doc.Range(0, min(800, n - 1)).Text.replace("\x07", ""))
    if not head.startswith(TITLES[book] + "居住建筑" + _plain(project) + "设计编号"):
        return None, None
    if doc.HasVBProject:
        raise ValueError("文稿状态异常，未另存")
    return doc, (new[0], n, doc.Tables.Count, doc.InlineShapes.Count)


def capture(path, rec, out, panel, prior, stable):
    import carbon_books
    import handoff
    import native_carbon
    import native_report

    book = rec["ceeb_book"]
    survey = rec["carbon_summary"]
    host = rec["host"]
    if (
        not (out / "ceeb-scope-choose.once").is_file()
        or not stable
        or not panel
        or native_carbon.result_window(path, host) != panel
        or handoff.digest(path) != rec["drawing_sha256"]
        or result_sources(path, rec["carbon_started"], panel) != survey
    ):
        raise ValueError("住宅计算结果或图纸已变化，未另存")
    doc, probe = document(prior, book, survey["project"])
    if probe != stable or not doc or doc.Path or native_carbon.result_window(path, host) != panel:
        raise ValueError("住宅文稿或窗口发生变化")
    dest = out / "CEEB.docx"
    if dest.exists():
        raise ValueError("住宅报告目标已存在")
    (out / "ceeb-scope-save.once").touch(exist_ok=False)
    doc.SaveAs2(str(dest), 12)
    evidence = native_report.verify(dest, "CEEB")
    carbon_books.confirm(path, rec, evidence)
    return evidence


class Export:
    """Continue the original LJ_TPJS command through its own results-page selector."""

    def __init__(self, out, rec):
        self.out = out
        self.rec = rec
        self.start = rec["carbon_started"]
        self.host = rec["host"]
        self.book = rec["ceeb_book"]
        self.panel = None
        self.before = None
        self.candidate = None
        self.stable = None
        self.evidence = None

    def step(self, path, mark):
        import time

        import native_carbon
        import native_report

        rec, host, out = self.rec, self.host, self.out
        phase = rec["report_phase"]
        elapsed = time.time() - rec["phase_started"]
        if phase in ("carbon_select", "carbon_switch") and elapsed > 40:
            raise ValueError("未出现已验证的报告选项，未重发")
        if phase == "carbon_book" and elapsed > 240:
            raise ValueError("未确认本次唯一住宅文稿，保留窗口，不重发")
        if phase == "carbon_load":
            current = options(path, host)
            if current:
                accept(path, host, current, out)
                mark("carbon_scope", "计算设置 / 沿用四项原选项")
            elif native_carbon._energy_question(path, host):
                raise ValueError("当前计算是设计与参照对比，没有住宅选择报告书，未继续")
        elif phase == "carbon_scope":
            panel = native_carbon.result_window(path, host)
            if not panel:
                return
            survey = result_sources(path, self.start, panel)
            if self.panel != panel or self.before != survey:
                self.panel, self.before = panel, survey
                return
            rec.update(carbon_sources=survey["sources"], carbon_summary=survey)
            self.prior = set(native_report.office())
            request_report(path, host, panel, out, self.start, survey)
            mark("carbon_select", "碳排放 / 核对设计数据并请求输出报告")
        elif phase in ("carbon_select", "carbon_switch"):
            current, choice = current_book(path, host, self.panel)
            if not choice:
                return
            if current != self.book:
                if phase == "carbon_switch":
                    if elapsed < 3:
                        return
                    raise ValueError("选择报告书单选项未切换，未重发")
                switch_book(path, host, self.panel, out, self.start, self.before, choice, self.book)
                mark("carbon_switch", "选择报告书 / 请求切换至" + REPORTS[self.book][1])
            else:
                if set(native_report.office()) != self.prior:
                    raise ValueError("选择报告期间文稿集合改变")
                confirm_book(path, host, self.panel, out, self.start, self.before, choice, self.book)
                mark("carbon_book", "选择报告书 / " + REPORTS[self.book][1])
        elif phase == "carbon_book":
            if native_carbon.result_window(path, host) != self.panel:
                return
            _, probe = document(self.prior, self.book, self.before["project"])
            if not probe or probe != self.candidate:
                self.candidate = probe
                self.stable = time.monotonic()
                return
            if time.monotonic() - self.stable < 5:
                return
            self.evidence = capture(path, rec, out, self.panel, self.prior, probe)
            native_carbon.leave_result(path, host, self.panel, out)
            mark("carbon_return", "住宅报告 / 已核对本次原始数据与 Word，返回当前图纸")

    def finish(self, path):
        import time

        import carbon_books
        import native_report

        rec = self.rec
        tasks.idle_document(self.host, "CEEB", path)
        current = native_report.verify(self.out / "CEEB.docx", "CEEB")
        if not self.evidence or current["sha256"] != self.evidence["sha256"]:
            raise ValueError("住宅报告另存后发生变化")
        carbon_books.confirm(path, rec, current)
        rec.update(state="exported", report=current, export_verified=True, ended=time.time())
