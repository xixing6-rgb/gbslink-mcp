"""Read only Windows app-model metadata for the installed OEM CAD executable."""
import ctypes as c
from ctypes import wintypes as w
import json,os
from pathlib import Path
from catalog import SUITE,SPEC

def installed_shortcuts():
 root=Path(os.environ.get('ProgramData','C:/ProgramData'))/'Microsoft/Windows/Start Menu/Programs/绿建斯维尔软件'
 links=list(root.glob('*/*.lnk'))
 found={}
 for mod,(name,_) in SPEC.items():
  exact=[p for p in links if p.stem.casefold()==(name+mod+'2025').casefold()]
  if len(exact)==1:found[mod]=str(exact[0])
 return found

def scan_cad():
 import psutil
 target=SUITE/'ZWCADOEM'/'ZWCAD.exe'
 k=c.WinDLL('kernel32',use_last_error=True)
 k.OpenProcess.argtypes=[w.DWORD,w.BOOL,w.DWORD]
 k.OpenProcess.restype=w.HANDLE
 k.CloseHandle.argtypes=[w.HANDLE]
 def read(h,name):
  fun=getattr(k,name)
  fun.argtypes=[w.HANDLE,c.POINTER(w.DWORD),w.LPWSTR]
  n=w.DWORD(1024)
  buf=c.create_unicode_buffer(n.value)
  rc=fun(h,c.byref(n),buf)
  return buf.value if rc==0 else rc
 rows=[]
 for p in psutil.process_iter(['name','pid']):
  if (p.info['name'] or '').lower()!='zwcad.exe':continue
  try:
   if Path(p.exe())!=target:continue
   row={'pid':p.pid,'exe':str(target),'started':p.create_time(),'classification':'unknown'}
   rows.append(row)
   h=k.OpenProcess(0x1000,False,p.pid)
   if not h:continue
   try:
    package=read(h,'GetPackageFullName')
    app=read(h,'GetApplicationUserModelId')
    row.update(package=package,app_id=app)
    if str(app).lower().startswith('openai.codex_') or str(package).lower().startswith('openai.codex_'):
     row['classification']='codex_package'
    elif package==15700 and app in (15700,15703):
     row['classification']='unpackaged'
    elif isinstance(app,str) and app:
     row['classification']='other_app'
   finally:k.CloseHandle(h)
  except (psutil.NoSuchProcess,psutil.AccessDenied):continue
 return {'processes':rows,'unpackaged_pids':[r['pid'] for r in rows if r['classification']=='unpackaged'],
         'installed_shortcuts':installed_shortcuts(),
         'note':'优先核对独立进程及对应的中望窗口。若没有独立窗口，可通过资源管理器打开安装时创建的模块快捷方式。此工具仅读取进程身份和快捷方式路径，不启动或控制程序。CAD 插件握手另行检查。'}
if __name__=='__main__':
 print(json.dumps(scan_cad(),ensure_ascii=False,indent=2))
