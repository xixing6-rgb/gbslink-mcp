from paths import SUITE
from pathlib import Path
import subprocess as sp,numpy as np,time,os,json,math
params=json.loads(Path('params.json').read_text())
root=SUITE/Path('Dali2025/Rad')
env=dict(os.environ,RAYPATH='.;'+(root/'lib').as_posix())
def grid(x0,x1,y0,y1,h):
 return np.array([(x,y,h) for y in np.arange(y0+.25,y1,.5) for x in np.arange(x0+.25,x1,.5)])
out=grid(-12,6,-6,6,.1)
inside=grid(-12,12,6,12,.75)
def solve(c):
 stats={}
 text='void glow light\n0\n0\n4 1 1 1 0\nlight source dome\n0\n0\n4 0 0 1 180\n'
 for mat,r in [('wall',.5),('floor',.25),('land',.2),('white',.75)]:
  text+=f'void plastic {mat}\n0\n0\n5 {r} {r} {r} 0 0\n'
 def face(material,pts):
  nonlocal text
  text+=material+' polygon s'+str(len(text))+'\n0\n0\n12 '+' '.join(str(n) for p in pts for n in p)+'\n'
 def hor(x,X,y,Y,z,m='white'):face(m,[(x,y,z),(X,y,z),(X,Y,z),(x,Y,z)])
 def ew(x,y,Y,z,Z):face('wall',[(x,y,z),(x,Y,z),(x,Y,Z),(x,y,Z)])
 def ns(y,x,X,z,Z):face('wall',[(x,y,z),(X,y,z),(X,y,Z),(x,y,Z)])
 hor(-100,100,-100,100,-.01,'land')
 for x,X,y,Y in [(-12,12,-12,-6),(6,12,-6,6),(-12,12,6,12)]:
  hor(x,X,y,Y,4);ew(x,y,Y,0,4);ew(X,y,Y,0,4)
 ns(-12,-12,12,0,4);ns(-6,-12,6,0,4);ns(12,-12,12,0,4)
 hor(-12,12,6,12,0,'floor')
 for a,b,z,Z in [(-12,-9,0,4),(3,12,0,4),(-9,3,0,.9),(-9,3,3.4,4)]:ns(6,a,b,z,Z)
 # Solid, opaque slab across the edge of the courtyard
 if params['depth']>0:
  lip=6-float(params['depth'])
  hor(-12,6,lip,6,4);hor(-12,6,lip,6,4.25)
  for x in [-12,6]:ew(x,lip,6,4,4.25)
  for y in [lip,6]:ns(y,-12,6,4,4.25)
 f='sky'+c
 Path(f+'.rad').write_text(text)
 def run(name,args,stdin=b''):
  t=time.perf_counter();p=sp.run([str(root/'bin'/(name+'.exe'))]+args.split(),input=stdin,capture_output=True,env=env)
  stats[name+str(len(stats))]=round(time.perf_counter()-t,3)
  with open(f+'.log','ab') as l:l.write((name+' '+args+'\n').encode()+p.stderr)
  if p.returncode:raise RuntimeError(p.returncode,p.stderr[:700])
  return p.stdout
 Path(f+'.oct').write_bytes(run('oconv',f+'.rad'))
 def trace(rays,args):
  data=''.join(' '.join('%.8f'%x for x in a)+'\n' for a in rays).encode()
  v=run('rtrace','-h -w '+args+' '+f+'.oct',data)
  arr=np.fromstring(v.decode(),sep=' ').reshape(-1,3)
  assert len(arr)==len(rays),(arr.shape,rays.shape,v[:100])
  return arr.mean(axis=1)
 pts=np.vstack((out,inside))
 for key,d in [('winter',-23.44),('summer',23.44)]:
  rays=[];ph,de=np.deg2rad([params['latitude'],d])
  for h in np.deg2rad((np.arange(36)+.5)*2.5-45):
   vec=[-np.cos(de)*np.sin(h),np.cos(ph)*np.sin(de)-np.sin(ph)*np.cos(de)*np.cos(h),np.sin(ph)*np.sin(de)+np.cos(ph)*np.cos(de)*np.cos(h)]
   rays.append(np.column_stack((pts,np.tile(vec,(len(pts),1)))))
  v=trace(np.vstack(rays),'-ab 0 -ov').reshape(36,len(pts))
  q=(v>.5).sum(axis=0)/6
  print(c,key,v.min(),v.max(),q.min(),q.max(),q[:len(out)].mean(),q[len(out):].mean(),flush=True)
  np.savetxt(key+c+'.csv',np.column_stack([pts,q,(v.T>.5)*1]),delimiter=',',fmt='%.6g',header='x,y,z,hours,'+','.join('T%02d%02d'%divmod(t,60) for t in range(545,900,10)),comments='')
 pts=np.vstack((inside,[[0,0,12]]))
 v=trace(np.column_stack((pts,np.tile([0,0,1],(len(pts),1)))),'-I+ -ab 3 -ad 2048 -as 256 -aa 0 -lw 0.00005')
 ratio=v[:-1]/v[-1]*100
 print(c,v[-1],ratio.min(),ratio.mean(),ratio.max(),stats,flush=True)
 np.savetxt('day'+c+'.csv',np.column_stack([inside,ratio]),delimiter=',',fmt='%.7g',header='x,y,z,sky_ratio_percent',comments='')
 stats['reference']=v[-1]
 Path(f+'.json').write_text(json.dumps(stats))
solve('D')
data={'uniform_sky_mean_pct': float(np.loadtxt('dayD.csv',delimiter=',',skiprows=1)[:,3].mean())}
for k in ['winter','summer']:
 a=np.loadtxt(k+'D.csv',delimiter=',',skiprows=1)
 data[k+'_direct_mean_h']=float(a[a[:,2]==.75,3].mean())
if not np.isfinite(list(data.values())).all(): raise ValueError('Invalid result')
data['scope']='Radiance, 24m courtyard only, open aperture, true solar 09-15'
Path('result.json').write_text(json.dumps(data,indent=2))
