from pathlib import Path
import argparse,sys,os,subprocess,venv,json,tomllib
BASE=Path(__file__).resolve().parent
PY=BASE/'.venv/Scripts/python.exe'
os.chdir(BASE)
def run(*args):
 subprocess.run([str(s) for s in args],check=True,cwd=BASE)
def install_requirements(name):
 # A project may be upgraded from a different launcher than the active venv.
 version=subprocess.check_output([str(PY),'-c','import sys; print("%d.%d"%sys.version_info[:2])'],text=True).strip()
 constraints=['-c','constraints-win-py314.txt'] if version=='3.14' else []
 run(PY,'-m','pip','install','--disable-pip-version-check','--only-binary=:all:',*constraints,'-r',name)
 run(PY,'-m','pip','check','--disable-pip-version-check')
def write_settings(target):
 from paths import CFG,known_root,candidates,configured
 chosen=Path(target.strip('"')).expanduser().resolve() if target else configured()
 if chosen is not None and not known_root(chosen):
  raise SystemExit('找不到指定目录中的 ZWCADOEM 或模块。请选中包括各模块的 2025Serial 文件夹并拖到 01-setup.cmd。')
 if chosen is None:
  options=candidates()
  if len(options)==1:chosen=options[0]
  else:
   print('未找到唯一的安装目录，将只验证 MCP 连接。要启用模块，请将 2025Serial 文件夹拖到 01-setup.cmd。')
   for item in options:print('候选目录',item)
 if not os.getenv('GBSLINK_SUITE'):
  CFG.write_text(json.dumps({'suite':str(chosen) if chosen else ''},ensure_ascii=False,indent=2),encoding='utf8')
def generate():
 from paths import SUITE
 from catalog import generate as scan_generate
 found=scan_generate()
 active=[m for m,i in found.items() if i['installed']]
 print('已识别模块',len(active),' '.join(active))
 for m in active:
  if found[m]['missing']: print('本版本缺少菜单项',m,found[m]['missing'])
 cad=SUITE/'ZWCADOEM'
 compiler=Path(os.environ['SystemRoot'])/'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
 refs=[cad/name for name in ('ZwManaged.dll','ZwDatabaseMgd.dll')]
 dll=BASE/'native/GBSLink.dll'
 compiled=False
 if active and all(f.is_file() for f in [compiler,*refs]):
  try:
   run(compiler,'/nologo','/codepage:65001','/target:library','/platform:x64','/optimize+','/out:'+str(BASE/'native/GBSLink.new.dll'),*['/r:'+str(f) for f in refs],BASE/'native/Link.cs',BASE/'native/Catalog.cs',BASE/'native/SunGrid.cs',BASE/'native/DrawingExport.cs')
   run(compiler,'/nologo','/codepage:65001','/target:library','/platform:x64','/optimize+','/out:'+str(BASE/'native/GBSParameters.new.dll'),*['/r:'+str(f) for f in refs],BASE/'native/ParameterModules.cs')
   run(compiler,'/nologo','/codepage:65001','/target:library','/platform:x64','/optimize+','/out:'+str(BASE/'native/GBSSunTables.new.dll'),*['/r:'+str(f) for f in refs],BASE/'native/SunTables.cs')
   run(compiler,'/nologo','/codepage:65001','/target:library','/platform:x64','/optimize+','/out:'+str(BASE/'native/GBSDxf2010.new.dll'),*['/r:'+str(f) for f in refs],BASE/'native/DxfCompat.cs')
   (dll.parent/'GBSDxf2010.new.dll').replace(dll.parent/'GBSDxf2010.dll')
   (dll.parent/'GBSSunTables.new.dll').replace(dll.parent/'GBSSunTables.dll')
   (dll.parent/'GBSParameters.new.dll').replace(dll.parent/'GBSParameters.dll')
   (dll.parent/'GBSLink.new.dll').replace(dll)
   print('本机插件已编译',dll)
   compiled=True
  except (OSError,subprocess.CalledProcessError) as exc:
   print('插件编译或替换失败。请确认中望版本及旧插件是否正在使用。',exc)
 else:print('未编译插件。请核对 2025 模块、ZWCADOEM 和 .NET Framework 4.x 编译器。')
 # Absolute executable and script paths. Relative working directories are never assumed.
 def quote(path):return json.dumps(path.as_posix(),ensure_ascii=False)
 args=['-X','utf8',str(BASE/'server.py')]
 env={'PYTHONUTF8':'1','COMSPEC':os.environ['COMSPEC'],'SYSTEMROOT':os.environ['SYSTEMROOT']}
 if os.getenv('GBSLINK_SUITE'):env['GBSLINK_SUITE']=str(SUITE)
 cfg=dict(command=str(PY),args=args,env=env)
 toml='[mcp_servers.gbs_link]\ncommand = '+quote(PY)+'\nargs = '+json.dumps(args,ensure_ascii=False)+'\nstartup_timeout_sec = 90\ntool_timeout_sec = 480\n\n[mcp_servers.gbs_link.env]\n'
 toml+=''.join(k+' = '+json.dumps(v,ensure_ascii=False)+'\n' for k,v in env.items())
 parsed=tomllib.loads(toml)['mcp_servers']['gbs_link']
 assert Path(parsed['command'])==PY and parsed['args']==args and parsed['env']==env
 (BASE/'codex.generated.toml').write_text(toml,encoding='utf8')
 (BASE/'mcp.generated.json').write_text(json.dumps({'mcpServers':{'gbs_link':cfg}},ensure_ascii=False,indent=2),encoding='utf8')
 (BASE/'install-status.json').write_text(json.dumps(dict(suite=str(SUITE),modules=active,compiled=compiled),ensure_ascii=False,indent=2),encoding='utf8')
 print('已生成本机配置 codex.generated.toml 和 mcp.generated.json。未改动任何客户端。')
 if active and not compiled:raise SystemExit('MCP 配置已生成，但原生插件不可用。请处理以上提示后重试。')
def main():
 if os.name!='nt' or not (3,11)<=sys.version_info[:2]<=(3,14) or sys.maxsize<=2**32:raise SystemExit('需要 Windows x64 与 Python 3.11 至 3.14 64 位。')
 parser=argparse.ArgumentParser()
 parser.add_argument('action',choices=['setup','solvers','check','generate','demo'])
 parser.add_argument('suite',nargs='?')
 a=parser.parse_args()
 if a.action=='generate':generate();return
 if a.action=='setup':
  write_settings(a.suite)
  if not PY.exists():venv.EnvBuilder(with_pip=True).create(BASE/'.venv')
  install_requirements('requirements.txt')
  run(PY,'-X','utf8',BASE/'bootstrap.py','generate')
 if not PY.is_file():raise SystemExit('请先运行 01-setup.cmd。')
 if a.action=='solvers':
  install_requirements('solvers.txt')
 run(PY,'-X','utf8',BASE/'selfcheck.py',*(['--demo'] if a.action=='demo' else []))
if __name__=='__main__': main()
