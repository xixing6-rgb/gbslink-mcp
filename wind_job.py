from paths import SUITE
from pathlib import Path
import numpy as np,datetime,sys,shutil,os,json,re,time,subprocess,hashlib
base=Path(__file__).resolve().parent
source=base
root=SUITE/Path('VENT2025/cfd/core-2017-2')
plat=root/'ofcore-2.1/platforms/linuxmingw-w64DPOpt'
template=root/'templates/template1/Allrun.bat'
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
run=Path.cwd()
assert run.parent==base/'jobs'
params=json.loads((run/'params.json').read_text())
import trimesh
mesh=trimesh.load(run/'building.stl',file_type='stl',force='mesh')
if not mesh.is_volume or len(mesh.faces)>60000 or not np.isfinite(mesh.vertices).all():raise ValueError('需要封闭实体 STL，最多 60000 个三角面')
wide=params.get('site',False)
if wide:
 if np.any(mesh.bounds[0]<[-60,-60,-4]) or np.any(mesh.bounds[1]>[60,60,8]) or mesh.bounds[1,2]<1:raise ValueError('场地模式水平各 ±60 m，Z 为 -4 至 8 m，最高点至少 1 m。')
 if params['wind_from']=='E':mesh.apply_transform(trimesh.transformations.rotation_matrix(np.pi,[0,0,1]))
elif np.any(mesh.bounds[0]<[-15,-15,-4]) or np.any(mesh.bounds[1]>[15,15,6]) or mesh.bounds[1,2]<1:raise ValueError('模型超出小院测试域。水平各 ±15 m，Z 为 -4 至 6 m，建筑最高点至少 1 m。')

runtime=run/'runtime'
runtime.mkdir()
mpi=root/'ThirdParty-2.1/platforms/linuxmingw-w64/MS-MPI-8.1'
for path,items in [(plat/'bin','blockMesh.exe simpleFoam.exe'),(plat/'lib/dummy','libPstream.dll'),(mpi/'bin','msmpi.dll'),(plat/'mingw64','libgcc_s_seh-1.dll libiconv-2.dll libintl-8.dll libsystre-0.dll libtre-5.dll libwinpthread-1.dll libstdc++-6.dll zlib1.dll'),(plat/'lib','libOpenFOAM.dll libblockMesh.dll libdynamicMesh.dll libextrudeModel.dll libfileFormats.dll libfiniteVolume.dll libincompressibleTransportModels.dll libincompressibleTurbulenceModels.dll libmeshTools.dll libstack_trace.dll libsurfMesh.dll libtriSurface.dll libturbulenceModels.dll libtwoPhaseMixture.dll')]:
 for item in items.split():shutil.copy2(path/item,runtime/item)

for file in ['porousSimpleFoam','surfaceFeatureExtract','snappyHexMesh']:
 shutil.copy2(plat/('bin/'+file+'.exe'),runtime)
for extra in ['libdecompositionMethods','libsnappyHexMesh','liblagrangian','libsampling','libconversion']:shutil.copy2(plat/('lib/'+extra+'.dll'),runtime)
for name in ["libscotch.dll","libscotcherr.dll","libmetis.dll"]:
 shutil.copy2(root/'ThirdParty-2.1/platforms/linuxmingw-w64DPOpt/lib'/name,runtime)
for name in ["libmetisDecomp.dll","libscotchDecomp.dll"]:shutil.copy2(plat/'lib'/name,runtime)
shutil.copy2(plat/'lib/dummy/libptscotchDecomp.dll',runtime)
env=os.environ.copy()
env['COMSPEC']=str(Path(os.environ['SYSTEMROOT'])/'System32/cmd.exe')
for key in ('COMSPEC','SYSTEMROOT'):
 env[key]=os.path.normpath(env[key])
env.update(WM_PROJECT_DIR=(root/'ofcore-2.1').as_posix(),WM_PROJECT='ofcore',WM_OPTIONS='linuxmingw-w64DPOpt',WM_ARCH='linux',WM_OS='MSwindows',WM_PROJECT_VERSION='2.1',WM_PRECISION_OPTION='DP',HOME=root.as_posix(),FOAM_INST_DIR=root.as_posix(),FOAM_APPBIN=runtime.as_posix(),FOAM_LIBBIN=runtime.as_posix(),proc_num='1',calc_maa='0',cfmesh='0',_get_p='0')
env['PATH']=str(runtime)+';'+str(plat/'lib')+';'+str(plat/'mingw64')+';'+env['SYSTEMROOT']+r'\System32'
wind=float(params['speed'])
assert 0.5<=wind<=12
d=run/'stl'
print(d,flush=True)
for k in ['0','system']:shutil.copytree(source/'inputs'/k,d/k)
(d/'constant/triSurface').mkdir(parents=True)
for f in ['transportProperties','turbulenceProperties']:shutil.copy2(source/'inputs/constant'/f,d/'constant'/f)
for f in (d/'0').iterdir():
 s=f.read_text()
 if f.name=='U':s=s.replace('(4 0 0)',f'({wind} 0 0)')
 s=s.replace('walls {','"(walls|entities.*)" {')
 f.write_text(s)
mesh.export(d/'constant/triSurface/entities.stl',file_type='stl_ascii')
def src(f):return (template.parent/'system'/f).read_bytes().decode('latin1')
def put(f,s):(d/'system'/f).write_bytes(s.encode('latin1'))
s=src('blockMeshDict').replace('frontAndBack','far').replace('upperWall','roofSky').replace('lowerWall','walls')
s=s.replace('(-5 -4 0)','(-40 -40 0)').replace('(15 -4 0)','(72 -40 0)').replace('(15  4 0)','(72 40 0)').replace('(-5  4 0)','(-40 40 0)').replace('(-5 -4 8)','(-40 -40 24)').replace('(15 -4 8)','(72 -40 24)').replace('(15  4 8)','(72 40 24)').replace('(-5  4 8)','(-40 40 24)').replace('(20 8 8)','(28 20 6)')
if wide:
 for x,X in [('-40','-108'),('72','168')]:
  for y,Y in [('-40','-108'),('40','108')]:
   for z,Z in [('0','0'),('24','48')]:
    s=s.replace(f'({x} {y} {z})',f'({X} {Y} {Z})')
 s=s.replace('(28 20 6)','(46 36 8)')
 for filename in ['fvSolution','controlDict']:
  q=d/'system'/filename
  q.write_text(q.read_text().replace('0.48;', '0.34;').replace('0.18;', '0.14;').replace('endTime 1000;', 'endTime 2400;').replace('writeInterval 1000;', 'writeInterval 2400;'))
put('blockMeshDict',s)
for f in (d/'0').iterdir():f.write_text(f.read_text().replace('far {','"(far|roofSky)" {'))
s=src('snappyHexMeshDict')
s=re.sub(r'//[^\n]*','',s)
s=re.sub(r'(?m)^\s*(windows\.stl|tree\.stl|tree)\s*\{[^{}]*\}','',s)
s=s.replace('addLayers       true','addLayers       false').replace('level 4;', 'level 2;').replace('level (3 5)','level (2 2)').replace('type patch;', 'type wall;').replace('(3 3 0.43)','(-19.5 1.5 1.5)').replace('(-1.0 -0.7 0.0)','(-16 -16 0)').replace('( 8.0  0.7 2.5)','(16 16 6)')
s=re.sub(r'(?m)^\s*windows\s*\{[^{}]*patchInfo\s*\{[^{}]*\}\s*\}', '',s).replace('lowerWall','walls').replace('entities_','entities')
if wide:s=s.replace('(-19.5 1.5 1.5)','(-87.5 1.5 1.5)').replace('(-16 -16 0)','(-60 -60 0)').replace('(16 16 6)','(60 60 9)')
put('snappyHexMeshDict',s)
put('surfaceFeatureExtractDict',src('surfaceFeatureExtractDict').split('windows.stl')[0])
if sha(template)!='a9c9ac46e1944febd47b86d03b8a6593c1fe7642c8c322716461d972329dcd1b': raise RuntimeError('VENT 模板版本与已验证版本不同，已停止。')
shutil.copy2(template,d/'Allrun.bat')
assert sha(template)==sha(d/'Allrun.bat') and not (d/'constant/polyMesh').exists()
t=time.perf_counter()
proc=subprocess.run([env['COMSPEC'],'/d','/c','Allrun.bat','0','0','0','1'],cwd=d,env=env,stdin=subprocess.DEVNULL,capture_output=True,timeout=550 if wide else 180)
s=(proc.stdout+proc.stderr).decode('gb18030',errors='replace').replace('\r','')
(d/'run.log').write_text(s,encoding='utf8')
if proc.returncode or not (d/'constant/polyMesh/boundary').is_file():
 raise RuntimeError(f'Allrun 返回 {proc.returncode}，请检查 stl/run.log。'+s[-350:])
dirs=[p for p in d.iterdir() if p.name.isdigit() and p.name!='0']
rec=dict(inlet=wind,site=wide,wind_from=params.get('wind_from','W'),input_sha256=sha(run/'building.stl'),elapsed=round(time.perf_counter()-t,2),exit=proc.returncode,template_SHA256=sha(template),converged='SIMPLE solution converged' in s,new_time=[p.name for p in dirs],command='Allrun.bat 0 0 0 1',mesh=(d/'constant/polyMesh/points').is_file(),feature=(d/'constant/triSurface/entities.eMesh').is_file())
if dirs and (dirs[0]/'U').exists():
 u=dirs[0]/'U'
 a=re.split(r'\n\(\n',u.read_text(),maxsplit=1)[1].split('\n)\n',1)[0]
 vel=np.fromstring(a.replace('(','').replace(')',''),sep=' ').reshape(-1,3)
 assert np.isfinite(vel).all()
 rec.update(U_SHA256=sha(u),cells=len(vel),pressure_file=(dirs[0]/'p').is_file())
 pressure_path=dirs[0]/'p'
 pressure=np.fromstring(pressure_path.read_text().split('\n(\n',1)[1].split('\n)\n',1)[0],sep=' ')
 if len(pressure)!=len(vel) or not np.isfinite(pressure).all():raise ValueError('压力场与速度场不匹配')
 rec.update(p_SHA256=sha(pressure_path),pressure_cells=len(pressure))
boundary=(d/'constant/polyMesh/boundary').read_text()
match=re.search(r'\bentities\s*\{[^}]*?nFaces\s+(\d+)',boundary)
rec['wall_faces']=int(match[1]) if match else 0
rec['executed']=re.findall(r'^Exec\s*:\s*(\w+)',s,re.M)
rec['mesh_pass']='Finished meshing without any errors' in s
rec['passed']=bool(proc.returncode==0 and rec['mesh_pass'] and rec['wall_faces']>0 and rec['feature'] and rec['converged'] and rec.get('cells',0)>(13248 if wide else 3360) and rec.get('pressure_file',False) and rec['executed']==['blockMesh','surfaceFeatureExtract','snappyHexMesh','porousSimpleFoam'])
(run/'evidence.json').write_text(json.dumps(rec,indent=2))
if not rec["passed"]:raise RuntimeError('网格或求解校核未通过，查看 run.log')
rec['warnings']=[l for l in s.splitlines() if 'FOAM Warning' in l or 'LoadLibrary failed' in l]
if 'LoadLibrary failed' in s:raise RuntimeError('运行库异常')
rec['max_speed_m_s']=float(np.linalg.norm(vel,axis=1).max())
np.savetxt(run/'velocity.csv',np.column_stack((np.arange(len(vel)),vel,np.linalg.norm(vel,axis=1))),fmt=['%d']+['%.7g']*4,delimiter=',',header='cell,Ux,Uy,Uz,speed_m_s',comments='')
(run/'result.json').write_text(json.dumps(rec,indent=2))
print(rec)
