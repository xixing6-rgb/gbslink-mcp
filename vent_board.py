"""OpenFOAM ASCII polyMesh cuts at fixed world coordinates. No synthetic vectors."""
from collections import defaultdict
import hashlib, math, uuid
from pathlib import Path
import bridge as b
from boards import STYLE,export,esc

COLORS=['#213d60','#305c84','#37809a','#46a5a1','#85c5a1','#cbd78e','#f6d471','#ef9e4a','#d66539','#ac3934']

def load_mesh(d,sign):
    import numpy as np
    rec=b.read(d/'result.json')
    if not rec['passed'] or not rec['converged'] or not rec['mesh_pass']:raise ValueError('未通过网格及收敛校核')
    t=str(max(int(s) for s in rec['new_time']))
    def read(p,sha=None):
        if not p.resolve().is_relative_to(d) or p.stat().st_size>96*1024**2:raise ValueError('路径或文件大小异常')
        raw=p.read_bytes()
        if sha and hashlib.sha256(raw).hexdigest()!=sha:raise ValueError('结果摘要不匹配')
        return raw.decode('ascii').replace('\r','').split('\n(\n',1)[1].split('\n)\n',1)[0]
    def arr(s):
        a=np.fromstring(s.replace('(',' ').replace(')',' '),sep=' ').reshape(-1,3)
        if not np.isfinite(a).all():raise ValueError('非有限数值')
        return a*[sign,sign,1]
    u=arr(read(d/'stl'/t/'U',rec['U_SHA256']))
    root=d/'stl/constant/polyMesh'
    xyz=arr(read(root/'points'))
    own=np.fromstring(read(root/'owner'),dtype=int,sep=' ')
    nb=np.fromstring(read(root/'neighbour'),dtype=int,sep=' ')
    faces=read(root/'faces').strip().splitlines()
    if len(own)!=len(faces) or len(u)!=rec['cells']:raise ValueError('网格与结果不匹配')
    seq=np.fromstring(' '.join(f.split('(')[1].rstrip(')') for f in faces),dtype=int,sep=' ')
    lengths=np.array([int(f.split('(')[0]) for f in faces])
    first=np.cumsum(lengths)-lengths
    if len(seq)!=lengths.sum():raise ValueError('无效面索引')
    a=xyz[seq]
    nxt=np.roll(seq,-1)
    nxt[first+lengths-1]=seq[first]
    return rec,u,own,nb,np.repeat(np.arange(len(own)),lengths),a,xyz[nxt]

def cut(mesh,axis,value,bounds,path):
    import numpy as np
    rec,u,own,nb,ids,a,c=mesh
    x0,y0,x1,y1=bounds
    plane=[0,1] if axis==2 else [0,2]
    hit=(a[:,axis]<value)!=(c[:,axis]<value)
    start=a[hit]
    vec=c[hit]-start
    coords=(start+vec*((value-start[:,axis])/vec[:,axis])[:,None])[:,plane]
    cells=defaultdict(set)
    for k,pt in zip(ids[hit],coords.round(5).tolist()):
        cells[own[k]].add(tuple(pt))
        if k<len(nb):cells[nb[k]].add(tuple(pt))
    shapes=defaultdict(list)
    arrows=[]
    used=set()
    rows=[]
    def clip(poly,i,limit,orient):
        dest=[]
        for p,q in zip(poly,poly[1:]+poly[:1]):
            inn=orient*(p[i]-limit)>=0
            if inn:dest.append(p)
            if inn!=(orient*(q[i]-limit)>=0):
                t=(limit-p[i])/(q[i]-p[i])
                dest.append(tuple(v+(w-v)*t for v,w in zip(p,q)))
        return dest
    w=x1-x0
    for idx,v in cells.items():
        if len(v)<3:continue
        x=sum(p[0] for p in v)/len(v)
        y=sum(p[1] for p in v)/len(v)
        poly=sorted(v,key=lambda p:math.atan2(p[1]-y,p[0]-x))
        for i,lim,s in [(0,x0,1),(0,x1,-1),(1,y0,1),(1,y1,-1)]:
            poly=clip(poly,i,lim,s)
            if not poly:break
        if len(poly)<3:continue
        area=abs(sum(p[0]*q[1]-p[1]*q[0] for p,q in zip(poly,poly[1:]+poly[:1])))*.5
        if area<1e-5:continue
        speed=float(np.linalg.norm(u[idx]))
        rows.append([idx,x,y,*u[idx],speed,area])
        shapes[min(9,int(speed*2))].append('M'+' '.join(f'{p[0]-x0:.3f},{y1-p[1]:.3f}' for p in poly)+'Z')
        key=(int((x-x0)*23/w),int((y-y0)*23/w))
        dx,dy=u[idx,plane]
        if key in used or math.hypot(dx,dy)<.15 or min(x-x0,x1-x,y-y0,y1-y)<w/65:continue
        used.add(key)
        size=w*.004
        angle=math.degrees(math.atan2(-dy,dx))
        arrows.append(f'<path transform="translate({x-x0:.3f} {y1-y:.3f}) rotate({angle:.2f}) scale({size})" d="M-2 0H2L.7 -1M2 0L.7 1" stroke="#fdfcf6" stroke-width=".42" fill="none"/>')
    if not rows:raise ValueError('无剖切网格')
    np.savetxt(path,rows,delimiter=',',comments='',fmt='%.7g',header='cell,cut_x,cut_y_or_z,Ux,Uy,Uz,speed,clipped_area_m2')
    vals=np.asarray(rows)
    mean=np.average(vals[:,-2],weights=vals[:,-1])
    speed=vals[:,-2]
    pct=[vals[(speed>=k)&(speed<lim),-1].sum()/vals[:,-1].sum()*100 for k,lim in [(0,1),(1,2),(2,3),(3,4),(4,np.inf)]]
    fills=''.join(f'<path d="{"".join(ps)}" fill="{COLORS[i]}"/>' for i,ps in shapes.items())
    svg=f'<svg viewBox="0 0 {w} {y1-y0}"><rect width="{w}" height="{y1-y0}" fill="#eeeae0"/><g shape-rendering="crispEdges">{fills}</g>{"".join(arrows)}</svg>'
    return svg,dict(cells=len(rows),area_m2=float(vals[:,-1].sum()),mean_m_s=float(mean),bands=pct)

def render(job_id,title,section_y=0,notes=""):
    """Only the locally configured court and the site test have known coordinate domains."""
    d=b.JOBS/b.valid(job_id)
    if d.resolve()!=d:raise ValueError('无效任务路径')
    state=b.read(d/'state.json')
    if state['state']!='done' or state['module']!='VENT' or state['mode']!='offline_solver':raise ValueError('请选择已完成的 VENT 独立任务')
    params=b.read(d/'params.json')
    reverse=params.get('wind_from')=='E'
    wide=params.get('site',False)
    if not abs(section_y)<(60 if wide else 16) or len(title)>18:raise ValueError('剖切位置超出绘图范围或标题过长')
    meta=b.read(d/'result.json')
    if meta.get('site',False)!=wide or meta.get('wind_from','W')!=params.get('wind_from','W'):
        raise ValueError('风向或范围与输出不匹配')
    mesh=load_mesh(d,-1 if reverse else 1)
    rec=mesh[0]
    side=60 if wide else 16
    cy=section_y
    z=1.5
    height=24 if wide else 7
    key=uuid.uuid4().hex[:12]
    f1=d/(key+'-plan.csv')
    f2=d/(key+'-section.csv')
    plan,pr=cut(mesh,2,z,(-side,-side,side,side),f1)
    section,sr=cut(mesh,1,cy,(-side,0,side,height),f2)
    wind='东风　←' if reverse else '西风　→'
    legend=''.join(f'<span style="display:inline-block;background:{c};width:60px;line-height:32px;text-align:center;color:{"white" if i<4 or i>7 else "#173739"}">{i*.5:g}{"+" if i==9 else ""}</span>' for i,c in enumerate(COLORS))
    bars=''
    for i,p in enumerate(pr['bands']):
        label=f'{i}–{i+1}' if i<4 else '≥ 4'
        bars+=f'<div class="row" style="height:42px"><span style="width:106px">{label} m/s</span><div style="width:380px;background:#e6e8e0"><div style="width:{p:.4f}%;height:20px;background:{COLORS[i*2+1]}"></div></div><b style="width:90px;text-align:right">{p:.1f}%</b></div>'
    if len(notes)>44:raise ValueError('模型说明请控制在 44 字内')
    note=esc(notes) if notes else '只计输入 STL 中的封闭体量，图面按模型坐标。'
    size=20 if wide else 5
    body=f'''<body><article><header><div><em>GBS LINK　 /　 WIND FIELD　 ·　 行人高度</em><h1>{esc(title)}　·　{wind}</h1></div><aside>均匀来流 {rec["inlet"]:g} m/s　 /　平地无滑移　 /　假定 +Y 朝北 ↑<br>
    {rec["cells"]:,} 个网格单元　 /　 SIMPLE 迭代 {max(int(i) for i in rec["new_time"])} 次收敛</aside></header>
    <div class="row" style="margin:24px 0"><span>速度模长（m/s）　{legend}</span><span>色标示区间下限　 /　白箭头为局部投影方向　 /　米白为无流体网格区</span></div>
    <div style="display:grid;grid-template-columns:790px 655px;gap:46px;height:870px"><section><h2>01　水平切面　 /　距地 1.50 m</h2>
    <div style="position:relative">{plan}<div style="position:absolute;top:{100*(side-cy)/(2*side):.3f}%;width:100%;border-top:2px dashed #1d3032"></div>
    <div style="position:absolute;bottom:10px;left:12px;text-align:center;background:#faf9f3;width:{100*size/side/2}%;border-bottom:5px solid #173739">{size} m</div></div></section>
    <section><h2>02　东西剖面　 /　沿虚线 Y = {cy:g} m</h2>{section}
    <p>剖面宽 {side*2} m，高 {height} m。按网格与截面的交线绘制，颜色来自单元速度模长，未平滑插值。</p>
    <section><h2>03　水平切面风速分布</h2><div class="row"><span>有效切片 {pr["cells"]:,} 个</span><strong>{pr["mean_m_s"]:.2f} m/s</strong></div>
    <p>按水平切片面积加权，统计面积 {pr["area_m2"]:,.1f} m²。区间左闭右开。</p>{bars}</section>
    <section><h2>04　模型与校核</h2><p>{note}</p><p>网格检查通过，日志记录 {len(rec["warnings"])} 条警告。粗网格仅用于比较风向，局部数值需加密复算。</p></section></section></div>
    <footer><span>VENT 随附 OpenFOAM 独立求解　 /　非 CAD 原生报告　 /　规则 04、06</span><span>{job_id}</span></footer></article></body>'''
    return dict(export(STYLE+body,job_id),plan=pr,section=sr,csv=[str(f1),str(f2)])
