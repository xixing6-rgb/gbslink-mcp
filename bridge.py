"""Local file transport for GBSLink. No desktop input, socket or credentials."""
import json,re,os,sys,shutil,uuid,hashlib,subprocess,time,datetime,traceback
from pathlib import Path
from catalog import BASE,scan
BUS=BASE/'exchange'
JOBS=BASE/'jobs'
CASES=BASE/'cases'
for path in [BUS,JOBS,CASES,BASE/'models']:path.mkdir(exist_ok=True)
from paths import runtime,SUITE
import importlib.util
CAT=scan()
def valid(x):
 if not re.fullmatch('[0-9a-f]{32}',x):raise ValueError('需要有效的 32 位任务或会话编号')
 return x
def save(p,obj):
 tmp=p.with_name(p.name+'.'+uuid.uuid4().hex+'.tmp')
 tmp.write_text(json.dumps(obj,ensure_ascii=False,indent=2),encoding='utf8')
 tmp.replace(p)
def read(p):return json.loads(p.read_text(encoding='utf-8-sig'))
def inventory():
 a=scan()
 return {m:dict(name=v['name'],installed=v['installed'],actions=len(v['actions']),samples=len(v['samples']),binding='GBS'+m,solver_present=runtime(m),offline_solver=({'VENT':'STL 小院风场','DALI':'固定小院日照采光'}.get(m,'无') if runtime(m) else '无'),native_verified=False) for m,v in a.items()}
def module(m):
 m=m.upper()
 if m not in CAT:raise ValueError('Unknown module')
 return m
def prepare(m):
 m=module(m)
 src=Path(CAT[m]['sample_dir'])
 dest=CASES/m/'sample'
 if not CAT[m]['installed'] or not src.is_dir():raise ValueError('本机没有安装对应模块或样例目录。请检查 local.json。')
 allowed={'.dwg','.budlink','.csv','.ies','.txt'}
 if not dest.resolve().is_relative_to(CASES.resolve()):raise ValueError('案例目录异常')
 for entry in src.rglob('*'):
  if not entry.is_file() or entry.suffix.lower() not in allowed:continue
  if not entry.resolve().is_relative_to(src.resolve()):continue
  target=dest/entry.relative_to(src)
  if not target.resolve().is_relative_to(dest.resolve()):continue
  target.parent.mkdir(exist_ok=True,parents=True)
  if not target.exists():shutil.copy2(entry,target)
 return [str(dest/k) for k in CAT[m]['samples'] if (dest/k).is_file()]
def sessions():
 found=[]
 for file in BUS.glob('*.session'):
  try:
   sid=valid(file.stem)
   mod,dwg,state,job,ts=file.read_text(encoding='utf-8-sig').strip().split('\t')
   age=time.time()-file.stat().st_mtime
   if mod not in CAT or not CAT[mod]['installed'] or not Path(dwg).resolve().is_relative_to((CASES/mod).resolve()):continue
   found.append(dict(id=sid,module=mod,dwg=dwg,state=state if (0<=age<8 or state=='offline') else 'stale',last_seen=ts,task=job))
  except (OSError,ValueError):continue
 return found
def files(folder):
 out={}
 for p in folder.rglob('*'):
  if p.suffix.lower() not in {'.pdf','.doc','.docx','.xls','.xlsx','.png','.bmp','.jpg','.jpeg','.csv','.htm','.html','.dwg','.dxf','.txt','.dat','.res'}:continue
  if p.is_file() and p.resolve().is_relative_to(folder.resolve()):
   st=p.stat();out[str(p)]=[st.st_size,st.st_mtime_ns]
 return out
def submit(sid,code,run=False):
 valid(sid)
 entry=next((s for s in sessions() if s['id']==sid and s['state']=='ready'),None)
 if not entry:raise ValueError('当前没有就绪的已绑定 CAD 会话，不会发送命令')
 m=entry['module']
 if code!='PING' and not (m=='SUN' and code=='GBSSUNCSV') and code not in CAT[m]['actions']:raise ValueError('该模块没有此授权菜单项')
 if not run:return dict(preview=True,session=entry,command=code,label=CAT[m]['actions'].get(code,'导出日照标注' if code=='GBSSUNCSV' else '连接测试'))
 jid=uuid.uuid4().hex
 req=BUS/(sid+'.req')
 if req.exists():raise ValueError('上一个请求尚未读取')
 entry.update(code=code,submitted=time.time(),before=files(Path(entry['dwg']).parent))
 save(BUS/(jid+'.json'),entry)
 tmp=BUS/(jid+'.tmp')
 tmp.write_text('\t'.join([m,jid,code]),encoding='ascii')
 tmp.rename(req)
 return dict(job=jid,state='queued',command=code)
def status(jid):
 valid(jid)
 folder=JOBS/jid
 if (folder/'state.json').exists():
  a=read(folder/'state.json')
  if a['state']=='done':a['result']=read(folder/'result.json')
  if a['state']=='running' and time.time()-a['epoch']>650:a['state']='timeout_unconfirmed'
  if a['state']=='queued' and time.time()-a['epoch']>60:a['state']='worker_unconfirmed'
  a['native_verified']=False
  return a
 meta=read(BUS/(jid+'.json'))
 ack=BUS/(jid+'.ack')
 state='queued' if time.time()-meta['submitted']<45 else 'expired'
 if ack.exists():state=ack.read_text(encoding='utf-8-sig').split('\t')[0]
 now=files(Path(meta['dwg']).parent)
 changed=[p for p,v in now.items() if v!=meta['before'].get(p)]
 host=next((s['state'] for s in sessions() if s['id']==meta['id']),'missing')
 events=[dict(state='queued',time=datetime.datetime.fromtimestamp(meta['submitted'],datetime.timezone.utc).isoformat())]
 log=BUS/(jid+'.events')
 for f in (log,ack):
  if not f.exists():continue
  for line in f.read_text(encoding='utf-8-sig').splitlines():
   row=line.split('\t')
   if len(row)==3 and row[1]==meta['code']:
    item=dict(state=row[0],time=row[2])
    if item not in events:events.append(item)
 age=time.time()-meta['submitted']
 pending=state in ('queued','dispatched','started')
 attention=pending and (host in ('stale','missing','offline','paused') or age>45)
 if pending and age>600:state='timeout_unconfirmed'
 return dict(job=jid,module=meta['module'],command=meta['code'],state=state,host=host,history=events,
             elapsed_s=round(age,1),changed_files=changed,native_verified=False,
             check_operator=attention or state not in ('queued','dispatched','started','pong','command_ended'),
             note=('中望未识别菜单命令，请检查对应模块及依赖是否加载。' if state=='unknown_command' else '查原图纸、选区、参数框或求解进度。心跳停顿不代表失败，禁止盲目重发。'
                   if attention else '命令回执与文件变更仅作线索，回传新报告后再复核。'))
def batch(kind,speed=4.0,model='court.stl',depth=1.5,latitude=36.0,site=False,wind_from='W'):
 if wind_from not in ('W','E') or (not site and wind_from!='W'):raise ValueError('场地模式支持 W 或 E，小院只支持 W')
 if kind not in ['VENT','DALI']:raise ValueError('仅 VENT、DALI 有离线测试算例')
 if not runtime(kind):raise ValueError('未发现本机 '+kind+' 求解器，请检查斯维尔安装和 local.json')
 needed=['numpy']+(['scipy','trimesh'] if kind=='VENT' else [])
 if any(importlib.util.find_spec(x) is None for x in needed):raise ValueError('请先双击 02-solvers.cmd 安装算例依赖')
 if not (0.5<=speed<=12 and 0<=depth<=5 and 0<=latitude<=60):raise ValueError('参数超出测试范围')
 if not re.fullmatch(r'[A-Za-z0-9_-]{1,64}\.stl',model):raise ValueError('请输入 models 下的 STL 文件名')
 p=BASE/'models'/model
 if kind=='VENT' and (not p.is_file() or p.stat().st_size>12000000 or p.resolve().parent!=p.parent):raise ValueError('模型文件不存在、过大或不在模型目录内')
 jid=uuid.uuid4().hex
 folder=JOBS/jid
 folder.mkdir()
 if kind=='VENT':shutil.copy2(p,folder/'building.stl')
 save(folder/'params.json',dict(kind=kind,site=site,wind_from=wind_from,speed=speed,model=model,depth=depth,latitude=latitude))
 info=dict(job=jid,state='queued',module=kind,folder=str(folder),epoch=time.time(),mode='offline_solver')
 save(folder/'state.json',info)
 with (folder/'runner.log').open('wb') as log:
  subprocess.Popen([sys.executable,'-X','utf8',str(BASE/'worker.py'),jid],stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,cwd=folder,creationflags=subprocess.CREATE_NO_WINDOW)
 return info
