"""Test missing and partial suites without touching a real installation or CAD window."""
from pathlib import Path
import tempfile,subprocess,shutil,sys,os
base=Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory() as tmp:
 root=Path(tmp)/'测试 工作区'
 g=root/'app'
 g.mkdir(parents=True)
 (g/'native').mkdir()
 for f in ('paths.py','suite_profiles.py','catalog.py','bridge.py'):
  shutil.copy2(base/f,g/f)
 suite=root/'自选目录'/'2025Serial'
 env=dict(os.environ,GBSLINK_SUITE=str(suite),PYTHONUTF8='1')
 def check(code):
  subprocess.run([sys.executable,'-X','utf8','-c','import bridge as b, catalog, pathlib; '+code],cwd=g,env=env,check=True)
 check('assert len(b.inventory())==13 and not any(i["installed"] for i in b.inventory().values());catalog.generate()')
 assert 'GBSVENT' not in (g/'native/Catalog.cs').read_text()
 module=suite/'VENT2025'
 (module/'sys').mkdir(parents=True)
 (module/'sys/menu.sss').write_bytes('ID_SWFC [室外风场]LJ_V_SWFC\n'.encode('gb18030'))
 (module/'VENT2025Z.exe').touch()
 samples=module/'Samples'/'样例'
 samples.mkdir(parents=True)
 (samples/'图纸.dwg').write_text('fixture')
 (samples/'skip.scr').touch()
 check('assert [m for m,v in b.inventory().items() if v["installed"]]==["VENT"]; assert list(b.CAT["VENT"]["actions"])==["LJ_V_SWFC"]; catalog.generate();p=pathlib.Path(b.prepare("vent")[0]); assert p.read_text()=="fixture" and not (p.parent/"skip.scr").exists();p.write_text("edited");b.prepare("vent");assert p.read_text()=="edited"')
 cs=(g/'native/Catalog.cs').read_text()
 assert 'GBSVENT' in cs and 'LJ_V_SWFC' in cs and 'GBSDALI' not in cs and 'LJ_V_SNFC' not in cs
 print('PASS: zero modules, partial suite, partial menu, CJK path, spaces, case copy, no replacement')
