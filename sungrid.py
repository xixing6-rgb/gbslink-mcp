"""Direct visibility on a user-provided grid. Uses the DALI distribution of Radiance."""
import hashlib, json, math, os, re, subprocess, time, uuid
from pathlib import Path
import bridge as b

def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def submit(model,latitude,execute=False):
    if not re.fullmatch(r'[a-zA-Z0-9_-]{1,64}\.json',model) or not 0<=latitude<=60:
        raise ValueError('模型名或纬度有误')
    root=b.BASE/'models'
    p=root/model
    if root.resolve()!=root or p.resolve().parent!=root or not p.is_file() or p.stat().st_size>12_000_000:
        raise ValueError('需要 models 内不超过 12 MB 的 JSON')
    data=b.read(p)
    if not all(isinstance(data.get(k),list) for k in ("points","base","canopy")):raise ValueError("需要 points、base、canopy 列表")
    def xyz(v):
        if not isinstance(v,list) or len(v)!=3 or not all(type(x) in (int,float) and abs(x)<=2000 for x in v):
            raise ValueError('三维坐标必须有限且在 ±2000 m 内')
    if not 1<=len(data['points'])<=30000 or not 1<=len(data['base'])<=30000 or not 1<=len(data['canopy'])<=30000:
        raise ValueError('需 1 至 30000 个点、基础面、附加面')
    for pt in data['points']:xyz(pt)
    for face in data['base']+data['canopy']:
        if not isinstance(face,list) or len(face)!=3:raise ValueError('只支持三角面')
        for pt in face:xyz(pt)
    summary=dict(model=model,latitude=latitude,points=len(data['points']),base=len(data['base']),
                 canopy=len(data['canopy']),mode='offline_solver',module='DALI',native_verified=False)
    if not execute:return dict(preview=True,**summary)
    if not b.runtime('DALI'):raise ValueError('未安装 DALI Radiance')
    import importlib.util
    if not importlib.util.find_spec('numpy'):raise ValueError('先运行 02-solvers.cmd')
    jid=uuid.uuid4().hex
    d=b.JOBS/jid
    d.mkdir()
    b.save(d/'scene.json',data)
    b.save(d/'params.json',dict(kind='SUNGRID',latitude=latitude))
    info=dict(job=jid,state='queued',folder=str(d),epoch=time.time(),**summary)
    b.save(d/'state.json',info)
    with (d/'runner.log').open('wb') as log:
        subprocess.Popen([b.sys.executable,'-X','utf8',str(b.BASE/'worker.py'),jid],cwd=d,
                         stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NO_WINDOW)
    return info

def solve():
    import numpy as np
    d=Path.cwd()
    data=b.read(d/'scene.json')
    pts=np.asarray(data['points'],float)
    root=b.SUITE/'Dali2025/Rad'
    env=dict(os.environ,RAYPATH='.;'+(root/'lib').as_posix())
    info={'solver':'DALI / Radiance','native_verified':False,'input_sha256':digest(d/'scene.json'),
          'latitude':b.read(d/'params.json')['latitude'],'step_min':10,'clock':'09:00-15:00 solar time',
          'commands':[],'sha256':{},'means':{}}
    def run(name,args,rays=b''):
        exe=root/'bin'/(name+'.exe')
        info['commands'].append([name,*args])
        info['sha256'][exe.name]=digest(exe)
        res=subprocess.run([str(exe),*args],input=rays,capture_output=True,env=env,timeout=120)
        with open('trace.log','ab') as f:f.write(res.stderr)
        res.check_returncode()
        return res.stdout
    ph=math.radians(info['latitude'])
    for case in ['base','full']:
        faces=data['base']+([] if case=='base' else data['canopy'])
        with open(case+'.rad','w',encoding='ascii') as f:
            f.write('void glow light\n0\n0\n4 1 1 1 0\nlight source dome\n0\n0\n4 0 0 1 180\nvoid plastic wall\n0\n0\n5 0 0 0 0 0\n')
            for i,tri in enumerate(faces):
                f.write('wall polygon t%d\n0\n0\n9 '%i+' '.join(str(float(k)) for pt in tri for k in pt)+'\n')
        Path(case+'.oct').write_bytes(run('oconv',['-f',case+'.rad']))
        for season,dec in [('winter',-23.44),('summer',23.44)]:
            de=math.radians(dec)
            values=[]
            for batch in np.deg2rad((np.arange(36)+.5)*2.5-45).reshape(6,6):
                rays=[]
                for h in batch:
                    vec=[-np.cos(de)*np.sin(h),np.cos(ph)*np.sin(de)-np.sin(ph)*np.cos(de)*np.cos(h),
                         np.sin(ph)*np.sin(de)+np.cos(ph)*np.cos(de)*np.cos(h)]
                    rays.append(np.column_stack((pts,np.tile(vec,(len(pts),1)))))
                raw=''.join('%.7f %.7f %.7f %.8f %.8f %.8f\n'%tuple(a) for a in np.vstack(rays)).encode()
                out=run('rtrace',['-h','-ab','0','-ov',case+'.oct'],raw)
                v=np.fromstring(out.decode(),sep=' ').reshape(6,len(pts),3)
                if not np.isfinite(v).all() or not np.isin(v,[0,1]).all():raise ValueError('异常可见性结果')
                values.append(v[:,:,0])
            flags=np.vstack(values).T
            hrs=flags.sum(axis=1)/6
            name=case+'_'+season+'.csv'
            np.savetxt(name,np.column_stack([pts,hrs,flags]),delimiter=',',fmt='%.8g',comments='',
                       header='x,y,z,hours,'+','.join('T%02d%02d'%divmod(i,60) for i in range(545,900,10)))
            info['sha256'][name]=digest(Path(name))
            info['means'][name]=float(hrs.mean())
            print(name,hrs.min(),hrs.mean(),hrs.max(),flush=True)
    b.save(d/'result.json',info)
if __name__=='__main__':solve()
