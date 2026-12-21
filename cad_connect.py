"""One-shot ZWCAD attachment for the requested module. No UI input or login handling."""
import json
import os
import sys
import time
from pathlib import Path

import psutil

import bridge as b
import handoff as h


def hosts(module):
    found = []
    for p in psutil.process_iter(['name']):
        try:
            if (p.info['name'] or '').lower() != 'zwcad.exe':
                continue
            if Path(p.exe()) != b.SUITE/'ZWCADOEM/zwcad.exe':
                continue
            if (module+'2025').lower() not in [a.lower() for a in p.cmdline()[1:]]:
                continue
            found.append(p.pid)
        except (psutil.Error, OSError):
            continue
    return found


def connect(module, drawing):
    import win32com.client
    import win32process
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
    if not any(p.is_relative_to(b.SUITE/(m+'2025')) and p.suffix.lower()=='.zrx' for p in mapped):
        return 'module_not_ready'
    app = win32com.client.GetActiveObject('ZwCAD.Application')
    if win32process.GetWindowThreadProcessId(int(app.HWND))[1]!=pid:
        return 'com_host_mismatch'
    doc = app.ActiveDocument
    if int(doc.GetVariable('CMDACTIVE'))!=0:
        return 'command_active'
    if Path(doc.FullName)!=target:
        # Never switch away from an existing project, even if saved.
        if doc.Path or doc.GetVariable('DBMOD') or app.Documents.Count!=1:
            return 'another_drawing_active'
        doc=app.Documents.Open(str(target))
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
    if Path(app.ActiveDocument.FullName)!=target or doc.GetVariable('CMDACTIVE'):
        return 'check_active_copy'
    doc.SendCommand('GBS'+m+'\n')
    return 'binding_requested'


if __name__=='__main__':
    try:
        result=connect(*sys.argv[1:])
    except Exception as exc:
        result='com_unavailable_'+type(exc).__name__
    print(json.dumps(result))
