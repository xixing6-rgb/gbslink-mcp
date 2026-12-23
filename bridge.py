"""Local file transport for GBSLink. No desktop input, socket or credentials."""
import json,re,sys,shutil,uuid,subprocess,time,datetime
from pathlib import Path
from catalog import BASE,scan
BUS=BASE/'exchange'
JOBS=BASE/'jobs'
CASES=BASE/'cases'
for path in [BUS,JOBS,CASES,BASE/'models',BASE/'incoming']:path.mkdir(exist_ok=True)
from paths import runtime, SUITE as SUITE
import importlib.util
CAT=scan()
CAD_EXPORTS={'GBSDWG':'DWG 副本并用中望重读','GBSDXF':'DXF 副本并用 ezdxf 独立重读'}
def valid(x):
 if not re.fullmatch('[0-9a-f]{32}',x):raise ValueError('需要有效的 32 位任务或会话编号')
 return x
def save(p,obj):
 tmp=p.with_name(p.name+'.'+uuid.uuid4().hex+'.tmp')
 # On Windows a reader, scanner or indexer may briefly deny replacement. Never
 # truncate the last good receipt or drop a calculation because a poll overlaps.
 with tmp.open("x", encoding="utf8") as stream:
  stream.write(json.dumps(obj,ensure_ascii=False,indent=2))
 for wait in (0.02,0.04,0.08,0.16,0.32,0.64,1.0):
  try:
   tmp.replace(p)
   return
  except PermissionError:
   time.sleep(wait)
 # Keep the complete unique temporary file for diagnosis if access stays denied.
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
def _binding_matches(mod,pid,started):
 """Check both the module profile and OS creation time to detect PID reuse."""
 import psutil
 from cad_runtime import host_ids
 try:
  if pid <= 0 or pid not in host_ids().get(mod,[]):return False
  born=(started-116444736000000000)/10000000
  return abs(psutil.Process(pid).create_time()-born)<.01
 except (psutil.Error, OSError, OverflowError, ValueError):
  return False

def sessions():
 found=[]
 for file in BUS.glob('*.session'):
  try:
   sid=valid(file.stem)
   if file.resolve()!=file or file.stat().st_size>16384:continue
   fields=file.read_text(encoding='utf-8-sig').rstrip('\r\n').split('\t')
   if len(fields) not in (5,7):continue
   mod,dwg,state,job,ts=fields[:5]
   if mod not in CAT or not CAT[mod]['installed']:continue
   p=Path(dwg)
   if p.suffix.lower()!='.dwg' or p.resolve()!=p or not p.is_relative_to(CASES/mod):continue
   if state not in ('ready','busy','paused','offline'):continue
   age=time.time()-file.stat().st_mtime
   pid,started=map(int,fields[5:]) if len(fields)==7 else (None,None)
   verified=False
   if state!='offline':
    if not 0<=age<8:state='stale'
    elif pid is None:state='upgrade_required'
    elif not p.is_file() or not _binding_matches(mod,pid,started):state='host_changed'
    else:verified=True
   found.append(dict(id=sid,module=mod,dwg=dwg,state=state,last_seen=ts,task=job,
                     pid=pid,started=started,host_verified=verified))
  except (OSError,ValueError,RuntimeError):continue
 return found
def files(folder):
 out={}
 for p in folder.rglob('*'):
  if p.name.startswith(('.','~')):continue
  if p.suffix.lower() not in {'.pdf','.doc','.docx','.xls','.xlsx','.png','.bmp','.jpg','.jpeg','.csv','.htm','.html','.dwg','.dxf','.txt','.dat','.res'}:continue
  if p.is_file() and p.resolve()==p and p.is_relative_to(folder):
   st=p.stat();out[str(p)]=[st.st_size,st.st_mtime_ns]
 return out
def submit(sid,code,run=False):
 valid(sid)
 entry=next((s for s in sessions() if s['id']==sid and s['state']=='ready'),None)
 if not entry or not entry.get('host_verified'):raise ValueError('当前没有就绪的已核验 CAD 会话。旧版 DLL 请运行 01-setup.cmd 重新编译并从新会话绑定。')
 m=entry['module']
 if code!='PING' and code not in CAD_EXPORTS and not (m=='SUN' and code=='GBSSUNCSV') and code not in CAT[m]['actions']:raise ValueError('该模块没有此授权菜单项')
 if not run:
  preview=dict(preview=True,session=entry,command=code,label={**CAT[m]['actions'],**CAD_EXPORTS}.get(code,'导出日照标注' if code=='GBSSUNCSV' else '连接测试'))
  if m=='CEEB' and code=='LJ_BSBB':
   preview['note']='碳排专篇的 DWG 模版会请求插入点。需要 Word 报告书时请用 native_report，命令为 LJ_TPBG。'
  return preview
 jid=uuid.uuid4().hex
 req=BUS/(sid+'.req')
 if req.exists():raise ValueError('上一个请求尚未读取')
 entry.update(code=code,submitted=time.time(),before=files(Path(entry['dwg']).parent))
 latest=next((x for x in sessions() if x['id']==sid),None)
 if not latest or any(latest.get(k)!=entry.get(k) for k in ('state','pid','started','module','dwg','host_verified')):
  raise ValueError('会话或图纸已改变，未派发')
 from cad_runtime import HINTS,check_session
 unavailable=check_session(entry['pid'],Path(entry['dwg']))
 if unavailable:
  return dict(state=unavailable,dispatched=False,reason=HINTS[unavailable])
 save(BUS/(jid+'.json'),entry)
 tmp=BUS/(jid+'.tmp')
 tmp.write_text('\t'.join([m,jid,code]),encoding='ascii')
 tmp.rename(req)
 return dict(job=jid,state='queued',command=code)
def drawing_proof(jid,code,dwg):
 receipt=BUS/(valid(jid)+'.drawing')
 if code not in CAD_EXPORTS or receipt.resolve()!=receipt or not receipt.is_file():
  raise ValueError('未收到 CAD 重读记录')
 row=receipt.read_text(encoding='utf-8-sig').strip().split('\t')
 if (len(row)!=4 or row[0]!=code or (row[1]!=row[2] and not (code=='GBSDXF' and row[2]=='-1'))
     or not re.fullmatch(r'[1-9][0-9]{0,9}',row[1])
     or not re.fullmatch('[0-9a-f]{64}',row[3])):
  raise ValueError('CAD 重读记录与请求不一致')
 path=dwg.with_name(dwg.stem+'.gbs-'+jid+('.dwg' if code=='GBSDWG' else '.dxf'))
 from artifact_tools import validate_file
 proof=validate_file(path)
 if proof['sha256']!=row[3]:raise ValueError('CAD 导出文件已变化')
 count=int(row[1])
 if code=='GBSDXF':
  import ezdxf
  # For project drawings the model space can contain third-party entities. Never
  # silently repair or rewrite the original while checking the independent export.
  doc=ezdxf.readfile(path)
  if len(doc.modelspace())!=count:
   raise ValueError('DXF 读回对象数量与源图不符')
  audit=doc.audit()
  if audit.errors or audit.fixes or len(doc.modelspace())!=count:
   raise ValueError('DXF 存在错误或需要修复，未确认导出')
  from handoff import digest
  if digest(path)!=row[3]:raise ValueError('DXF 核验过程中发生变化')
  proof.update(validation='independent_read',reader='ezdxf',reader_version=ezdxf.__version__,
               version=doc.dxfversion,errors=0,fixes=0)
 else:
  proof.update(validation='cad_read',reader='ZWCAD')
 return dict(proof,source_entities=count,reopened_entities=count,cad_reopened=row[2]!='-1',
             export_verified=True,simulation_verified=False)

def receipt_valid(parts,meta):
 known={'pong','command_ended','dispatched','started','cancelled','failed','rejected','expired',
        'unknown_command','unconfirmed','export_failed','disconnected'}
 if len(parts)!=3 or parts[1]!=meta['code'] or parts[0] not in known:return False
 state,code,stamp=parts
 if (state=='pong' and code!='PING') or (state=='command_ended' and code=='PING'):return False
 if state=='export_failed' and code not in CAD_EXPORTS:return False
 try:
  moment=datetime.datetime.fromisoformat(stamp)
  if moment.tzinfo is None:return False
  return meta['submitted']-2<=moment.timestamp()<=time.time()+2
 except (OverflowError,ValueError,OSError):return False

def status(jid):
 valid(jid)
 folder=JOBS/jid
 if (folder/'wind.json').exists():
  from wind_prism_job import status as wind_status
  return wind_status(jid)
 if (folder/'state.json').exists():
  a=read(folder/'state.json')
  if a.get('kind')=='offscreen_daylight_v1':
   from light_study import status as daylight_status
   return daylight_status(jid)
  if a['state']=='done':a['result']=read(folder/'result.json')
  if a['state']=='running' and time.time()-a['epoch']>650:a['state']='timeout_unconfirmed'
  if a['state']=='queued' and time.time()-a['epoch']>60:a['state']='worker_unconfirmed'
  a['native_verified']=False
  return a
 meta=read(BUS/(jid+'.json'))
 ack=BUS/(jid+'.ack')
 state='queued' if time.time()-meta['submitted']<45 else 'expired'
 if ack.exists():
  parts=ack.read_text(encoding='utf-8-sig').rstrip('\r\n').split('\t')
  state=parts[0] if receipt_valid(parts,meta) else 'invalid_receipt'
 dwg=Path(meta['dwg'])
 if dwg.resolve()!=dwg or not dwg.is_relative_to(CASES/module(meta['module'])) or dwg.suffix.lower()!='.dwg':
  raise ValueError('任务图纸路径异常')
 now=files(dwg.parent)
 changed=[p for p,v in now.items() if Path(p)!=dwg and v!=meta['before'].get(p)]
 export=None
 if meta['code'] in CAD_EXPORTS and state=='command_ended':
  try:
   export=drawing_proof(jid,meta['code'],dwg)
   changed=[export['path']]
  except Exception as exc:
   state='export_unconfirmed'
   export=dict(export_verified=False,reason=str(exc)[:160])
   changed=[]
 host=next((s['state'] for s in sessions() if s['id']==meta['id']),'missing')
 events=[dict(state='queued',time=datetime.datetime.fromtimestamp(meta['submitted'],datetime.timezone.utc).isoformat())]
 log=BUS/(jid+'.events')
 for f in (log,ack):
  if not f.exists():continue
  for line in f.read_text(encoding='utf-8-sig').splitlines():
   row=line.split('\t')
   if receipt_valid(row,meta):
    item=dict(state=row[0],time=row[2])
    if item not in events:events.append(item)
 age=time.time()-meta['submitted']
 pending=state in ('queued','dispatched','started')
 attention=pending and (host not in ('ready','busy') or age>45)
 if pending and age>600:state='timeout_unconfirmed'
 return dict(job=jid,module=meta['module'],command=meta['code'],state=state,host=host,history=events,
             elapsed_s=round(age,1),changed_files=changed,native_verified=False,drawing_export=export,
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
