"""Local configuration and installation discovery. No package data from the author."""
from pathlib import Path
import json, os, string, ctypes
BASE=Path(__file__).resolve().parent
CFG=BASE/'local.json'
def configured():
 value=os.getenv('GBSLINK_SUITE','').strip()
 if not value and CFG.is_file():
  value=json.loads(CFG.read_text(encoding='utf-8-sig')).get('suite','').strip()
 return Path(os.path.expandvars(value.strip('"'))).expanduser().resolve() if value else None
def known_root(p):
 return (p/'ZWCADOEM'/'zwcad.exe').is_file() or any(p.glob('*2025/sys/menu.sss'))
def candidates():
 places=[Path(os.environ[key])/'GBSware'/'2025Serial' for key in ['ProgramFiles','ProgramFiles(x86)','LOCALAPPDATA'] if os.getenv(key)]
 if os.name=='nt':
  for d in string.ascii_uppercase[2:]:
   drive=d+':'+os.sep
   if ctypes.windll.kernel32.GetDriveTypeW(ctypes.c_wchar_p(drive))==3:
    places.extend([Path(drive)/x/'GBSware'/'2025Serial' for x in ('','Program Files','Program Files (x86)')])
 return [p for p in dict.fromkeys(places) if known_root(p)]
def discover():
 chosen=configured()
 if chosen:return chosen
 found=candidates()
 if len(found)==1:return found[0]
 return BASE/'_not_configured'
SUITE=discover()
def runtime(kind):
 if kind=='VENT':
  p=SUITE/'VENT2025/cfd/core-2017-2'
  return (p/'templates/template1/Allrun.bat').is_file() and (p/'ofcore-2.1/platforms/linuxmingw-w64DPOpt/bin/porousSimpleFoam.exe').is_file()
 if kind=='DALI':return all((SUITE/'Dali2025/Rad/bin'/exe).is_file() for exe in ['oconv.exe','rtrace.exe'])
 return False
