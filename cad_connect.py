"""One-shot ZWCAD attachment for the requested module. No UI input or login handling."""
import json
import sys
import time
from pathlib import Path

import psutil

import bridge as b
import handoff as h


def hosts(module):
    from cad_runtime import host_ids
    return host_ids()[b.module(module)]


def connect(module, drawing):
    import native_params
    from cad_runtime import component_paths, window_state
    m = b.module(module)
    target = h.case_path(m, drawing)
    dll = b.BASE/'native/GBSLink.dll'
    if not dll.is_file() or dll.resolve()!=dll:
        return 'compile_required'
    ids = hosts(m)
    if len(ids)!=1:
        return 'host_not_unique'
    pid = ids[0]
    mapped = {Path(obj.path) for obj in psutil.Process(pid).memory_maps()}
    if any(p.name.lower()=='gbslink.dll' and p!=dll for p in mapped):
        return 'different_plugin_loaded'
    state = window_state(pid, target)
    if state.get("license_disconnected"):
        import cad_notice
        cad_notice.persist(pid)
        return "license_disconnected"
    if state.get("license_missing"):return "license_missing"
    if state["login"]:return "waiting_login"
    if state["protected"]:return "operator_required"
    if state["modal"]:return "dialog_open"
    if not all(p in mapped for p in component_paths(m)):
        return 'module_not_ready'
    try:
        doc = native_params.document(m, target, allow_blank=True)
    except ValueError as exc:
        return 'com_host_mismatch' if 'COM' in str(exc) else 'another_drawing_active'
    app = doc.Application
    if int(doc.GetVariable('CMDACTIVE'))!=0:
        return 'command_active'
    if (Path(app.ActiveDocument.FullName)!=target or Path(doc.FullName)!=target
            or doc.ReadOnly or doc.GetVariable('CMDACTIVE')):
        return 'check_active_copy'
    if dll not in mapped:
        # A fixed NETLOAD call only. No persistent startup changes or security setting changes.
        path=dll.as_posix()
        if any(ord(c)<32 or c in '"\\' for c in path):
            return 'unsupported_path'
        doc.SendCommand('(command "_NETLOAD" "'+path+'")\n')
        for _ in range(12):
            if any(Path(obj.path)==dll for obj in psutil.Process(pid).memory_maps()):
                break
            time.sleep(.4)
        else:
            return 'load_unconfirmed'
    if (Path(app.ActiveDocument.FullName)!=target or doc.GetVariable('CMDACTIVE')
            or str(doc.GetVariable('CPROFILE')).upper()!=m+'2025'):
        return 'check_active_copy'
    doc.SendCommand('GBS'+m+'\n')
    return 'binding_requested'


if __name__=='__main__':
    try:
        result=connect(*sys.argv[1:])
    except Exception as exc:
        result='com_unavailable_'+type(exc).__name__
    print(json.dumps(result))
