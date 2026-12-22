"""Durable unattended runs. Restarting a worker never replays an uncertain CAD action."""
import json
import os
import shutil
import subprocess
import sys
import time
import uuid
import psutil
from pathlib import Path

import bridge as b
import handoff as h

ROOT = b.BASE/'studies'
REPORTS = {'.pdf','.csv','.xlsx','.xls','.docx','.doc','.html','.dwg','.dxf'}


def location(run):
    d=ROOT/b.valid(run)
    if d.resolve()!=d:
        raise ValueError('无效任务目录')
    return d


def update(d,a,state,**kw):
    if a.get('state')!=state:
        a.setdefault('history',[]).append([state,time.time()])
    a.update(state=state,updated=time.time(),**kw)
    b.save(d/'run.json',a)


def spawn(d):
    with (d/'flow.log').open('ab') as log:
        subprocess.Popen([sys.executable,'-X','utf8',str(b.BASE/'flows.py'),d.name],
                         stdin=subprocess.DEVNULL,stdout=log,stderr=log,cwd=d,
                         creationflags=subprocess.CREATE_NO_WINDOW)


def start(plan):
    rid=uuid.uuid4().hex
    d=location(rid)
    d.mkdir(parents=True)
    b.save(d/'plan.json',plan)
    update(d,dict(run=rid,mode=plan['mode'],jobs=[],native_verified=False), 'queued')
    spawn(d)
    return status(rid)


def status(run):
    d=location(run)
    a=b.read(d/'run.json')
    a['folder']=str(d)
    a['plan']=b.read(d/'plan.json')
    if a['mode']=='cad':
        a['remaining']=a['plan']['commands'][len(a['jobs']):]
        a['parameters_applied_by_plugin']=False
    if a['jobs']:
        a['latest']=b.status(a['jobs'][-1])
    a['stop_requested']=(d/'stop').exists()
    if (d/'failure.txt').exists():
        a['log']=str(d/'failure.txt')
    active=a['state'] in ('queued','solving','connecting','waiting_login','waiting_session',
                           'waiting_command','waiting_export','rendering','dispatching')
    a['worker_delayed']=active and time.time()-a['updated']>120
    if active and 'pid' in a:
        try:alive=abs(psutil.Process(a['pid']).create_time()-a['born'])<.01
        except psutil.NoSuchProcess:alive=False
        except psutil.AccessDenied:alive=True
        if not alive:
            a.update(state='worker_interrupted',last_state=a['state'],note='后台进程已退出。先查最后回执，禁止盲目重发。')
    return a


def stop(run):
    d=location(run)
    if not (d/'run.json').is_file():raise ValueError('任务不存在')
    (d/'stop').touch()
    return status(run)


def native_plan(module,drawing,commands,scenario,parameters,launch=False,execute=False):
    m=b.module(module)
    info=h.profile(m)
    if not b.CAT[m]['installed'] or len(commands)>12 or len(set(commands))!=len(commands):
        raise ValueError('检查模块安装，最多 12 条不重复命令')
    if any(c not in info['installed_actions'] for c in commands):
        raise ValueError('仅允许本模块白名单命令，连接测试请传空列表')
    if set(parameters)-set(info['required']):
        raise ValueError('参数名称请查 native_profile')
    if drawing in b.CAT[m].get('samples',[]):
        if execute:b.prepare(m)
        elif not (b.CASES/m/'sample'/drawing).exists():
            return dict(preview=True,module=m,sample=drawing,commands=['PING',*commands],
                        note='执行时将复制本机样例，已有文件保留。仅记录计划参数。')
        drawing='sample/'+drawing
    src=h.case_path(m,drawing)
    plan=dict(mode='cad',module=m,drawing=str(src),drawing_sha256=h.digest(src),
              commands=['PING',*commands],scenario=h.clean(scenario),launch=launch,
              parameters={k:h.clean(v) for k,v in parameters.items()},parameter_mode='planned_only',
              labels=[info['installed_actions'][c] for c in commands])
    if not execute:return dict(preview=True,plan=plan,missing=list(k for k in info['required'] if k not in parameters),
                               note='参数为计划值，插件不会自动填写专有对话框。空命令列表只测试连接。')
    return start(plan)


def study(kind,values,model,latitude,execute):
    from geometry import audit
    if kind not in ('VENT','DALI','SUNGRID') or not 0<=latitude<=60:
        raise ValueError('选择 VENT、DALI 或 SUNGRID，纬度 0–60')
    if kind=='SUNGRID':
        import sungrid
        if values:raise ValueError('SUNGRID 自动比较有无顶棚，请传空列表')
        model_info=sungrid.submit(model,latitude)
    else:
        lo,hi=(.5,12) if kind=='VENT' else (0,5)
        if len(values)!=2 or values[0]==values[1] or not all(lo<=x<=hi for x in values):
            raise ValueError('提供两项不同工况，风速 0.5–12 m/s 或挑檐 0–5 m')
        if kind=='DALI' and model!='court.stl':raise ValueError('DALI 仅内置小院，不读取外部 STL')
        model_info=audit(model) if kind=='VENT' else dict(scene='固定 24 m 小院，无玻璃开口')
        if kind=='VENT' and not model_info['eligible']:raise ValueError('模型未通过风场预检')
    plan=dict(mode='offline_solver',kind=kind,values=values,model=model,latitude=latitude,geometry=model_info)
    if kind!='DALI':plan['input_sha256']=h.digest(b.BASE/'models'/model)
    return start(plan) if execute else dict(preview=True,plan=plan,native_verified=False)


def stopped(d,a):
    if not (d/'stop').exists():return False
    update(d,a,'stopped',note='不再派发后续步骤。已发任务仍可通过 job_status 查询，不强制关闭 CAD 或求解器。')
    return True


def offline(d,a,p):
    for value in p['values'] or [0]:
        if stopped(d,a):return
        if 'input_sha256' in p and h.digest(b.BASE/'models'/p['model'])!=p['input_sha256']:
            raise ValueError('模型在工况间发生变化')
        if p['kind']=='SUNGRID':
            import sungrid
            item=sungrid.submit(p['model'],p['latitude'],True)
        elif p['kind']=='VENT':
            item=b.batch('VENT',speed=value,model=p['model'])
        else:item=b.batch('DALI',depth=value,latitude=p['latitude'])
        a['jobs'].append(item['job'])
        while not stopped(d,a):
            result=b.status(item['job'])
            if result['state']=='done':break
            if result['state'] not in ('running','queued'):
                return update(d,a,'solver_error',reason=result['state'])
            update(d,a,'solving')
            time.sleep(1)
        if stopped(d,a):return
    update(d,a,'rendering')
    from figures import render
    files=render(d,a['jobs'])
    warnings=[w for jid in a['jobs'] for w in b.status(jid)['result'].get('warnings',[])]
    update(d,a,'figures_ready',outputs=files,warnings=warnings)


def session(p):
    matches=[s for s in b.sessions() if s['module']==p['module'] and
             Path(s['dwg']).resolve()==Path(p['drawing']) and s['state'] not in ('offline','stale')]
    if len(matches)>1:raise RuntimeError('同一副本存在多个会话，禁止派发')
    return matches[0] if matches else {}


def attach(d,a,p):
    from cad_connect import hosts
    m=p['module']
    if stopped(d,a):return
    if not session(p) and not hosts(m) and p['launch']:
        from cad_runtime import launch
        update(d,a,'waiting_login',note='仅在斯维尔窗口完成登录，MCP 不收取口令。')
        a['launch_method']=launch(m)
    attempted=False
    deadline=time.monotonic()+300
    while time.monotonic()<deadline and not stopped(d,a):
        s=session(p)
        if s.get('state')=='ready':return s
        if s.get('state') in ('host_changed','upgrade_required'):
            a['connection']=s['state']
            break
        if not s and not attempted and hosts(m):
            update(d,a,'connecting')
            try:
                out=subprocess.run([sys.executable,'-X','utf8',str(b.BASE/'cad_connect.py'),m,p['drawing']],
                    timeout=45,stdin=subprocess.DEVNULL,capture_output=True,check=True,creationflags=subprocess.CREATE_NO_WINDOW)
                why=json.loads(out.stdout)
            except subprocess.TimeoutExpired:why='com_timeout_unconfirmed'
            attempted=why not in ('module_not_ready','com_unavailable_com_error','waiting_login')
            a['connection']=why
            if why in ('license_missing','license_disconnected','license_review','different_plugin_loaded','another_drawing_active','com_host_mismatch','host_not_unique','operator_required','dialog_open','compile_required'):
                break
        update(d,a,'waiting_session' if attempted or s else 'waiting_login',
               note='等待授权和正确副本就绪。不会取消当前命令或操作登录窗口。')
        time.sleep(3)
    if not stopped(d,a):
        reason=a.get('connection','')
        hints={'upgrade_required':'已检测到旧版插件心跳。请在保存工作、关闭旧会话后运行 01-setup.cmd 并重新绑定。',
               'host_changed':'当前插件心跳与进程、启动时刻或工作图纸不匹配。',
               'different_plugin_loaded':'已有其他版本的插件占用该模块，请保留原窗口，等旧会话结束后再使用新版。',
               'another_drawing_active':'已有其他图纸打开，保持现状。等当前工作结束再连接。',
               'com_host_mismatch':'COM 指向其他模块，未向该窗口发送指令。',
               'host_not_unique':'找不到唯一的对应模块进程。请核对模块。'}
        from cad_runtime import HINTS
        update(d,a,'connection_blocked',note=hints.get(reason,HINTS.get(reason,'核对登录与连接。必要时打开测试副本，NETLOAD 本版插件并输入 GBS'+m+'。'))+'尚未派发业务命令。')


def collect(d,a,p):
    folder=Path(p['drawing']).parent
    old=b.read(d/'before.json')
    current=b.files(folder)
    changed={f:s for f,s in current.items() if old.get(f)!=s and Path(f).suffix.lower() in REPORTS
             and Path(f)!=Path(p['drawing'])
             and s[1]/1e9 >= a['history'][0][1]-2
             and not Path(f).name.startswith(('~','.')) and 0<s[0]<=250_000_000}
    if not changed:return False
    if len(changed)>40:raise ValueError('新报告过多，请核查案例目录')
    time.sleep(3)
    if b.files(folder)!=current:return False
    out=d/'reports'
    out.mkdir(exist_ok=True)
    records=[]
    for name in changed:
        path=Path(name)
        if path.resolve()!=path:raise ValueError('路径异常')
        dest=out/path.relative_to(folder)
        dest.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(path,dest)
        if h.digest(dest)!=h.digest(path) or b.files(folder).get(name)!=current[name]:
            raise ValueError('文件仍有变化')
        records.append(dict(file=str(dest),sha256=h.digest(dest)))
    b.save(d/'captures.json',records)
    for entry in records:
        if p['module']=='SUN' and '.sun-' in Path(entry['file']).name and entry['file'].endswith('.csv'):
            try:
                from figures import labels
                entry['charts']=labels(Path(entry['file']),b.BASE/'exports'/uuid.uuid4().hex)
            except Exception as e:entry['chart_error']=str(e)
    update(d,a,'files_captured',files=records,note='已保存同目录新文件，需核对报告来源、参数与指标。')
    return True


def native(d,a,p):
    src=h.case_path(p['module'],p['drawing'])
    s=attach(d,a,p)
    if not s or stopped(d,a):return
    if h.digest(src)!=p['drawing_sha256']:raise ValueError('图纸在派发前发生变化')
    b.save(d/'before.json',b.files(src.parent))
    for cmd in p['commands']:
        if stopped(d,a):return
        if cmd!='PING' and cmd not in h.profile(p['module'])['installed_actions']:raise ValueError('命令不可用')
        update(d,a,'dispatching',command=cmd,note='按命令回执推进，计划参数尚未核实。')
        receipt=b.submit(s['id'],cmd,True)
        if receipt.get('dispatched') is False:
            return update(d,a,'connection_blocked',connection=receipt['state'],note=receipt['reason'])
        jid=receipt['job']
        a['jobs'].append(jid)
        while not stopped(d,a):
            record=b.status(jid)
            state=record['state']
            if state==('pong' if cmd=='PING' else 'command_ended'):
                current=session(p)
                if current.get('id')==s['id'] and current.get('state')=='ready':break
                if record['elapsed_s']>600:return update(d,a,'session_lost')
            elif state not in ('queued','dispatched','started'):
                return update(d,a,'command_blocked',reason=state,note='禁止自动重试。先检查原窗口与同目录成果。')
            update(d,a,'waiting_command',attention=record['check_operator'])
            time.sleep(1)
        if stopped(d,a):return
    if len(p['commands'])==1:return update(d,a,'connected',note='已收到 pong。')
    for _ in range(60):
        if stopped(d,a):return
        update(d,a,'waiting_export')
        if collect(d,a,p):return
        time.sleep(2)
    update(d,a,'no_report',note='未捕获新报告，可用 native_collect 再扫描，勿重新计算。')


def main(run):
    d=location(run)
    a=b.read(d/'run.json')
    try:
        import msvcrt
        with (d/'started').open('x'):
            update(d,a,'queued',pid=os.getpid(),born=psutil.Process().create_time())
            p=b.read(d/'plan.json')
            if p['mode']=='cad':
                with (ROOT/'cad.lock').open('a+b') as lock:
                    lock.seek(0)
                    try:msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
                    except OSError:return update(d,a,'cad_in_use')
                    native(d,a,p)
            else:offline(d,a,p)
    except Exception as exc:
        import traceback
        (d/'failure.txt').write_text(traceback.format_exc(),encoding='utf8')
        update(d,a,'error',reason=str(exc))


if __name__=='__main__':main(sys.argv[1])
