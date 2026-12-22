"""Read-only OEM preflight and a guarded start via the vendor's installed Start menu link."""

from __future__ import annotations

import os
import re
import subprocess
import sys
import time
from pathlib import Path

import psutil

import bridge as b
import cad_binding
import cad_notice
from host_identity import installed_shortcuts, scan_cad
from suite_profiles import REPORTS, report_route

# A menu item can be present even if its .zrx didn't load. Check the actual profile.
COMPONENTS = {
    "SUN": "Sunlight",
    "BPV": "Sunlight",
    "DALI": "DaliSet",
    "VENT": "Vent",
    "BECS": "SetBECS",
    "BECH": "SetBECS",
    "BESI": "SetBECS",
    "CEEB": "SetBECS",
    "PHES": "SetBECS",
    "ITES": "SetBECS",
    "SPON": "Sponge",
    "TERA": "Tera",
    "SEDU": "Sound",
}
REPORT_COMPONENTS = {
    "BECH": "LoadRes",
    "BECS": "Report",
    "BESI": "Report",
    "CEEB": "Report",
    "PHES": "PHES",
    "ITES": "NatureVentComfort",
    "DALI": "DaliOutput",
}
HINTS = {
    "not_installed": "检查安装路径和菜单，重新运行 01-setup.cmd。",
    "not_running": "可用 native_prepare 打开本机模块，或从开始菜单启动。",
    "host_not_unique": "有多个同模块进程。请保留目标副本所在会话，避免重复启动。",
    "waiting_login": "仅在厂商软件中完成登录，随后查询原任务或重查就绪状态。",
    "license_missing": "厂商提示找不到该产品授权信息。请核对该模块、版本与账号授权，必要时联系授权管理员。已停止，不重试登录。",
    "license_review": "中望弹窗同时提到模块授权、有效期与网络。请在厂商软件中核对授权状态和网络。无法单凭此提示确定原因，未操作弹窗或重发命令。",
    "license_disconnected": "当前模块提示网络服务断开或未发现网络服务。请保留工作，检查服务后从厂商入口重新打开该模块并登录。未重发命令。",
    "operator_required": "存在授权或安全提示。请在软件内核实，保留当前安全设置。",
    "dialog_open": "原生窗口仍在等待或计算。请查原任务，勿重复派发。",
    "missing_shx": "当前副本缺少文字或符号字体。可先补齐 SHX，或仅在本次测试中忽略。勿勾选永久记住。",
    "launch_pending": "已有启动请求，请用 native_doctor 重查，暂不重复请求。",
    "initializing": "等待厂商启动组件加载后重查。不要再次启动。",
    "module_not_ready": "核对未加载的业务组件。若宿主继承客户端包身份，请保存原工程并从开始菜单启动独立实例。",
    "another_drawing_active": "模块窗口与目标副本不匹配，未切换或关闭其他工程。",
    "different_plugin_loaded": "已有另一份插件。保存工程并在新会话中加载本目录的 DLL。",
    "plugin_missing": "请运行 01-setup.cmd 编译本机插件后重连。",
    "busy": "当前 CAD 会话忙，请按原任务号查询。",
    "ready": "插件与副本心跳匹配。可发送 PING 检查回执。",
    "loaded": "业务组件已加载。用 native_prepare 检查副本，native_run 空命令列表可测试插件绑定。",
    "unavailable": "无法读取完整进程状态。请核实模块和本机权限，不派发命令。",
}


def profile_of(args):
    keys = [args[i + 1].upper() for i, arg in enumerate(args[:-1]) if arg.lower() == "/p"]
    return next((m for m in COMPONENTS if keys == [m + "2025"]), None)


def host_ids():
    result = {m: [] for m in COMPONENTS}
    for proc in psutil.process_iter(["name"]):
        try:
            if (proc.info["name"] or "").lower() != "zwcad.exe":
                continue
            if Path(proc.exe()) != b.SUITE / "ZWCADOEM/zwcad.exe":
                continue
            module = profile_of(proc.cmdline()[1:])
            if module:
                result[module].append(proc.pid)
        except (psutil.Error, OSError):
            continue
    return result


def component_paths(m, report=False):
    root = b.SUITE / (m + "2025") / "SysZ21X64"
    names = ["StartUp", COMPONENTS[m]]
    if report and m in REPORT_COMPONENTS:
        names.append(REPORT_COMPONENTS[m])
    return [root / ("swr_" + s + ".zrx") for s in names]


def license_notice(text):
    return bool(re.fullmatch(r"找不到该产品授权信息[!！。]?", text.strip()))


def notice_kind(text):
    """An ambiguous expiry/network warning is not evidence that a licence actually expired."""
    if license_notice(text):
        return "license_missing"
    if cad_notice.network_stop(text):
        return "license_disconnected"
    if (len(text)<=160 and all(k in text for k in ("模块","授权","到期","网络"))
            and not re.search(r"未到期|尚未到期|未过期|未失效", text)):
        return "license_review"
    return None


def static_notice(pid, message):
    """Classify one static ZWCAD message. Never inspect the sign-in form or return its content."""
    import ctypes as ct
    import win32gui as gui
    import win32process as wp
    from ctypes import wintypes as wt

    if (
        wp.GetWindowThreadProcessId(message)[1] != pid
        or gui.GetClassName(message) != "#32770"
        or gui.GetWindowText(message) != "ZWCAD"
        or not gui.IsWindowVisible(message)
    ):
        return None
    # Standard message boxes expose a single static message under IDC_STATIC.
    # Reading via a bounded request also works with a hung application.
    send = ct.WinDLL("user32").SendMessageTimeoutW
    send.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM, wt.UINT, wt.UINT, ct.POINTER(ct.c_size_t)]
    send.restype = ct.c_ssize_t
    controls = []

    def inspect(c, _):
        if gui.IsWindowVisible(c):
            controls.append((c,gui.GetClassName(c),gui.GetParent(c),wp.GetWindowThreadProcessId(c)[1]))

    gui.EnumChildWindows(message, inspect, None)
    if any(parent!=message or owner!=pid or kind not in ("Static","Button")
           for _,kind,parent,owner in controls):
        return None
    boxes=[c for c,kind,_,_ in controls if kind=="Static"]
    if not 1<=len(boxes)<=3:
        return None
    found=[]
    for c in boxes:
        if (gui.GetParent(c)!=message or gui.GetClassName(c)!="Static" or
            wp.GetWindowThreadProcessId(c)[1]!=pid or not gui.IsWindowVisible(c)):
            return None
        buf = ct.create_unicode_buffer(162)
        size = ct.c_size_t()
        if not send(c, 13, len(buf), ct.addressof(buf), 0x22, 200, ct.byref(size)) or size.value>=len(buf)-1:
            return None
        if size.value and buf.value.strip():
            found.append(notice_kind(buf.value))
    return found[0] if len(found)==1 else None


def access_state(info):
    for key,state in (("license_missing","license_missing"),("license_disconnected","license_disconnected"),
                      ("license_review","license_review"),("login","waiting_login"),("protected","operator_required")):
        if info.get(key):
            return state
    return None


def window_state(pid, path=None):
    """Classify the OEM windows, without reading any login fields or returning window text."""
    import win32gui as gui
    import win32process as wp

    info = dict(login=False, protected=False, modal=False, title_match=None, main_hwnd=None)
    notices = []

    def check(w, _):
        if wp.GetWindowThreadProcessId(w)[1] != pid or not gui.IsWindowVisible(w):
            return
        cls = gui.GetClassName(w)
        title = gui.GetWindowText(w)
        if cls.startswith("Afx:") and gui.GetAncestor(w, 3) == w:
            info["main_hwnd"] = w
            if gui.IsIconic(w) and cad_binding.abbreviated(title):
                info["minimized_caption"] = True
            if path:
                label = re.search(r"\[([^\]]+?)\*?\]$", title)
                if label and "~" not in label[1] and Path(label[1]).is_absolute():
                    info["title_match"] = Path(label[1]) == path
            if not gui.IsWindowEnabled(w):
                info["modal"] = True
            return
        if title == "缺少 SHX 文件" and cls == "#32770":
            info["missing_shx"] = True
        elif re.search(r"登[入录陆]|登录|sign in|log[ -]?in", title, re.I):
            info["login"] = True
        elif re.search(r"授权|验证|安全|许可|密码|注册|security|license", title, re.I):
            info["protected"] = True
        elif cls == "#32770" and gui.IsWindowEnabled(w):
            info["modal"] = True
            if title == "ZWCAD":
                notices.append(w)

    gui.EnumWindows(check, None)
    if info["main_hwnd"]:
        for w in notices:
            if gui.GetAncestor(w,3)!=info["main_hwnd"]:
                continue
            notice=static_notice(pid,w)
            if notice:
                info[notice]=True
                info["protected"]=True
    if (info["main_hwnd"] and not any(info.get(k) for k in ("login", "protected", "modal"))
            and cad_notice.disconnected(pid, info["main_hwnd"])):
        info["license_disconnected"] = True
    return info


def check_session(pid, path):
    """Gate a live plugin submit too, even if it already has a ready heartbeat."""
    current = window_state(pid, path)
    state=access_state(current)
    if state=="license_disconnected":
        cad_notice.persist(pid)
    return state


def classify(installed, ids, window, missing, conflict=False, ready=False, busy=False):
    if not installed:
        return "not_installed"
    if not ids:
        return "not_running"
    if len(ids) != 1:
        return "host_not_unique"
    gate=access_state(window)
    if gate:
        return gate
    if window.get("missing_shx"):
        return "missing_shx"
    if window.get("modal"):
        return "dialog_open"
    if conflict:
        return "different_plugin_loaded"
    if window.get("title_match") is False:
        return "another_drawing_active"
    if busy:
        return "busy"
    if not window.get("main_hwnd") or "swr_StartUp.zrx" in missing:
        return "initializing"
    if missing:
        return "module_not_ready"
    return "ready" if ready else "loaded"


def describe(m, ids, path, sessions, identity):
    installed = b.CAT[m]["installed"]
    mapped = set()
    window = {}
    error = None
    if len(ids) == 1:
        try:
            proc = psutil.Process(ids[0])
            window = window_state(proc.pid, path)
            mapped = {Path(x.path) for x in proc.memory_maps()}
            if not proc.is_running():
                raise RuntimeError("process changed")
        except Exception as exc:
            error = type(exc).__name__
    dll = b.BASE / "native/GBSLink.dll"
    conflict = any(p.name.lower() == "gbslink.dll" and p != dll for p in mapped)
    missing = [p.name for p in component_paths(m) if p not in mapped]
    missing_report = [p.name for p in component_paths(m, True) if p not in mapped]
    matches = [
        s
        for s in sessions
        if s["module"] == m
        and s.get("host_verified")
        and s.get("pid") in ids
        and (path is None or Path(s["dwg"]) == path)
    ]
    ready = len(matches) == 1 and matches[0]["state"] == "ready" and dll in mapped
    busy = any(s["state"] == "busy" for s in matches)
    state = classify(installed, ids, window, missing, conflict, ready, busy)
    if state == "not_running" and launch_pending(m):
        state = "launch_pending"
    if error and state not in ("license_missing", "license_disconnected", "license_review", "waiting_login", "operator_required"):
        state = "unavailable"
    return dict(
        module=m,
        state=state,
        next_step=HINTS[state],
        installed=installed,
        pids=ids,
        identities=[identity.get(pid, "unknown") for pid in ids],
        window=window,
        missing_components=missing if ids else [],
        report_components_missing=missing_report if ids else [],
        report_command=REPORTS[m] if report_route(m, b.CAT[m]["actions"])[0]["matched"] else None,
        report_menu=report_route(m, b.CAT[m]["actions"])[0],
        dll_compiled=dll.is_file(),
        plugin_loaded=dll in mapped,
        bindings=[dict(id=s["id"], state=s["state"]) for s in matches],
        error=error,
        native_verified=False,
    )


def report_stage(m, code, prompt):
    """Only recognize known status text. Never return model data or raw command prompts."""
    if m == "CEEB" and code == "LJ_BSBB" and prompt.strip() in (
        "确定插入点（左下角）或 [参考点(R)]<退出>:",
        "确定插入点（左下角）或 [参考点(R)]<退出>：",
    ):
        return "ceeb_insertion_prompt"
    if m == "CEEB" and code == "LJ_BSBB" and re.fullmatch(
        r'正在输出"参照建筑建筑总碳排放kgCO2_m2_a"，请稍候\.\.\.\s+[+-]?[0-9]{1,12}\.[0-9]{2}',
        prompt.strip(),
    ):
        return "ceeb_reference_carbon"


PROBE_SECONDS = 30


def busy_probe(m, path, row):
    """Return only a known menu code or a generic busy flag, never the command line."""
    import json

    started = time.monotonic()
    for key in ("cad_drawing_match","cad_command","cad_stage","cad_stage_source","cad_prompt_verified"):
        row.pop(key,None)
    row.update(cad_idle=None,cad_probe_timeout_s=PROBE_SECONDS)
    try:
        result = subprocess.run(
            [sys.executable, "-X", "utf8", str(Path(__file__).resolve()), "inspect", m, str(path)],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            cwd=b.BASE,
            timeout=PROBE_SECONDS,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        if result.returncode:
            row.update(cad_probe="unavailable", next_step="未能绑定对应的 CAD 会话或图纸。核对活动副本，未重发命令。")
            return
        status = json.loads(result.stdout.decode("utf-8"))
        if (
            not isinstance(status, dict)
            or type(status.get("idle")) is not bool
            or "menu" not in status
            or (status["menu"] is not None and (
                not isinstance(status["menu"], str) or status["menu"] not in b.CAT[m]["actions"]
            ))
        ):
            raise ValueError("invalid CAD response")
        row["cad_drawing_match"] = True
        row["cad_command"] = status["menu"]
        row["cad_idle"] = status["idle"]
        row["cad_probe"] = "idle" if status["idle"] else "busy"
        if not status["idle"]:
            row["state"] = "busy"
            row["next_step"] = HINTS["busy"]
            if (m == "CEEB" and status["menu"] == "LJ_BSBB"
                    and status.get("stage") in ("ceeb_reference_carbon", "ceeb_insertion_prompt")):
                row["cad_stage"] = status["stage"]
                row["cad_stage_source"] = "LASTPROMPT"
                row["cad_prompt_verified"] = False
                row["next_step"] = (
                    "正在执行碳排专篇。LASTPROMPT 只记录了上一条输出，当前可能在等待 CAD 插入点。"
                    "请核对原图的实际提示，勿重发或盲输坐标。Word 报告书另用 LJ_TPBG。"
                )
                if row["cad_stage"] == "ceeb_insertion_prompt":
                    row["next_step"] = (
                        "碳排专篇最近一次提示要求左下角插入点。先在副本上核实当前提示与位置，"
                        "不要把专篇当作 Word 或自动重发。报告书入口为 LJ_TPBG。"
                    )
    except subprocess.TimeoutExpired:
        row.update(cad_probe="timeout", next_step="只读检查超时，CAD 是否空闲未知。请查原任务，未重发命令。")
    except OSError:
        row.update(cad_probe="unavailable", next_step="本机只读检查不可用，请检查运行环境。未重发命令。")
    except (ValueError, KeyError, TypeError, AttributeError):
        row.update(cad_probe="invalid_response", next_step="未能核实只读检查结果，请查原任务和图纸。未重发命令。")
    finally:
        row["cad_probe_elapsed_s"] = round(max(0,time.monotonic()-started),3)


def doctor(module="", drawing="", probe=False):
    import handoff

    if drawing and not module:
        raise ValueError("指定图纸时需同时指定模块")
    selected = [b.module(module)] if module else list(b.CAT)
    path = handoff.case_path(selected[0], drawing) if drawing else None
    metadata = scan_cad()
    identity = {r["pid"]: r["classification"] for r in metadata["processes"]}
    sessions = b.sessions()
    ids = host_ids()
    rows = [describe(m, ids[m], path, sessions, identity) for m in selected]
    for row in rows:
        row["shortcut_found"] = row["module"] in metadata["installed_shortcuts"]
        if (probe and path and row["state"] in ("ready", "loaded")
                and (row["window"]["title_match"] or row["window"].get("minimized_caption"))):
            busy_probe(row["module"], path, row)
    return dict(
        modules=rows,
        installed=sum(r["installed"] for r in rows),
        protocol="GBSLink",
        check="read_only",
        native_verified=False,
        note="进程和插件就绪不证明求解完成。诊断不启动应用，不读取账号及表单内容。",
    )


def launch_pending(m):
    pending = b.BUS / (m + ".launch")
    return pending.is_file() and 0 <= time.time() - pending.stat().st_mtime < 60


def launch(module):
    """One vendor launch, with no custom command line, modified app identity or login input."""
    import win32com.client as win

    m = b.module(module)
    if not b.CAT[m]["installed"]:
        raise ValueError(HINTS["not_installed"])
    exe = b.SUITE / (m + "2025") / (m + "2025Z.exe")
    if not exe.is_file() or exe.resolve() != exe:
        raise ValueError("厂商启动程序路径异常")
    link = installed_shortcuts().get(m)
    if not link:
        raise ValueError("缺少唯一的厂商开始菜单快捷方式，请从软件安装目录打开对应模块")
    shortcut = Path(link)
    if not shortcut.is_file() or shortcut.resolve() != shortcut:
        raise ValueError("快捷方式路径异常")
    obj = win.Dispatch("WScript.Shell").CreateShortCut(link)
    if (
        Path(obj.TargetPath) != exe
        or obj.Arguments
        or (obj.WorkingDirectory and Path(obj.WorkingDirectory) != exe.parent)
    ):
        raise ValueError("快捷方式目标、启动参数或目录与已安装模块不符")
    shell = Path(os.environ["SYSTEMROOT"]) / "explorer.exe"
    if not shell.is_file() or shell.resolve() != shell:
        raise ValueError("找不到 Windows 资源管理器")
    if host_ids()[m]:
        raise ValueError("已有对应模块进程，未重复启动")
    pending = b.BUS / (m + ".launch")
    if launch_pending(m):
        raise ValueError("刚刚请求过启动，暂未收到进程回执。请查 native_doctor，未重复请求。")
    b.BUS.mkdir(exist_ok=True)
    if pending.resolve() != pending:
        raise ValueError("启动记录目录异常")
    pending.touch()
    starter = subprocess.Popen(
        [str(shell), str(shortcut)],
        cwd=exe.parent,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    # The stdio client may exit immediately on return. Let Explorer consume the request first.
    for _ in range(40):
        if host_ids()[m]:
            return "vendor_shortcut"
        time.sleep(0.25)
    if starter.poll() not in (0, None, 1):
        raise ValueError("启动请求未确认，请检查软件窗口，勿重复启动")
    return "vendor_shortcut"


if __name__ == "__main__":
    import json

    if sys.argv[1:2] == ["inspect"]:
        import native_params as params

        m = b.module(sys.argv[2])
        doc = params.document(m, params.h.case_path(m, sys.argv[3]))
        code = doc.GetVariable("CMDNAMES")
        idle = not bool(doc.GetVariable("CMDACTIVE"))
        stage = None
        if not idle and m == "CEEB" and code == "LJ_BSBB":
            stage = report_stage(m, code, str(doc.GetVariable("LASTPROMPT")))
        print(
            json.dumps(
                dict(
                    idle=idle,
                    menu=code if code in b.CAT[m]["actions"] else None,
                    stage=stage,
                )
            )
        )
    else:
        print(json.dumps(doctor(*sys.argv[1:], probe=True), ensure_ascii=False, indent=2))
