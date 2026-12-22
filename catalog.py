import re
from paths import BASE, SUITE
SPEC={
 'SUN':('日照分析','RZ_RZBZ RZ_CZFX RZ_QYFX RZ_DRZX RZ_RZBG'),
 'DALI':('采光分析','CG_CGSZ CG_CGJS CG_DTCG CG_FXJG CG_CGBG'),
 'VENT':('建筑通风','V_GCSZ V_FCFW V_SWFC V_SNFC V_JGGL V_SWBG V_QLZZBG'),
 'BPV':('建筑光伏','RZ_GCSZ RZ_QJFX RZ_FZFX RZ_GFFD RZ_ZSFD RZ_JJXY RZ_GFBG'),
 'BECS':('节能设计','GCSZ MXGC NHFX GRJS3 JNBG'),
 'BESI':('能耗计算','GCSZ QXSZ FHJS NHJS BSBG BSBB'),
 'BECH':('暖通负荷','FH_GCSZ QXCS QNFH FHLL FHXS DCEX'),
 'CEEB':('建筑碳排放','GCSZ GFFD TPJS TPBG BSBB'),
 'ITES':('室内热舒适','GCSZ V_ZRSW V_SWCK V_DBBG V_SNFC V_PMVBG V_APMVBG2'),
 'TERA':('住区热环境','RD_GCSZ RD_ZTGC RD_RHJ RD_RDBG'),
 'PHES':('超低能耗','GCSZ FHJS P_NHFX BSBB'),
 'SEDU':('建筑声环境','GS_GCSZ ZS_JSSZ ZS_ZSJS ZS_CTFX ZS_ZSBG GS_SNZS GS_GSBG'),
 'SPON':('海绵城市','SC_GCSZ SC_ZBFX SC_ZHZB SC_HMZP')}
def menu_actions(module, text):
 """Use active menu rows only. An ambiguous report label must fail closed."""
 from suite_profiles import report_route
 guarded={row["command"] for flag in (False, True) for row in report_route(module,{},flag)}
 actions={}
 ambiguous=set()
 for label,code in re.findall(r'(?mi)^[ \t]*ID_\w+[ \t]*\[([^\]\r\n]+)\][ \t]*(LJ_\w+)[ \t]*\r?$',text):
  label=label.replace('<-','').replace('->','').strip()
  if code in guarded and code in actions and "".join(actions[code].split())!="".join(label.split()):
   ambiguous.add(code)
  actions[code]=label
 return {code:label for code,label in actions.items() if code not in ambiguous}

def scan():
 out={}
 for m,(nm,cmd) in SPEC.items():
  p=SUITE/(m+'2025')
  menu=p/'sys/menu.sss'
  s=menu.read_bytes().decode('gb18030',errors='replace') if menu.is_file() else ''
  a=menu_actions(m,s)
  ids=['LJ_'+x for x in cmd.split()]
  root=next((d for d in p.glob('Sample*') if d.is_dir()),p/'Samples')
  out[m]=dict(name=nm,installed=bool(a and (p/(m+'2025Z.exe')).exists()),menu=str(menu),sample_dir=str(root),samples=sorted(f.relative_to(root).as_posix() for f in root.rglob('*.dwg')),actions={x:a[x] for x in ids if x in a},missing=[x for x in ids if x not in a])
 return out
def generate():
 a=scan()
 t='public static class Catalog { internal static readonly System.Collections.Generic.Dictionary<string,string> Ids = new System.Collections.Generic.Dictionary<string,string> {'
 for m,v in a.items():
  if v['installed'] and v['actions']:
   t+='{"'+m+'"," '+' '.join(v['actions'])+' "},\n'
 t+='};\n'
 for m,v in a.items():
  if v['installed'] and v['actions']:
   t+='[ZwSoft.ZwCAD.Runtime.CommandMethod("GBS'+m+'")] public static void Start'+m+'(){ Link.Bind("'+m+'"); }\n'
 (BASE/'native/Catalog.cs').write_text(t+'}\n',encoding='utf8')
 return a
if __name__=='__main__':generate()
