"""Plot actual samples with shared legends. No spatial extrapolation or native certification."""
import csv
import io
import math
import re
import uuid
import zipfile
from collections import defaultdict

import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.collections import PolyCollection
from matplotlib.colors import LinearSegmentedColormap

import bridge as b
import handoff as h

plt.rcParams.update({'font.family':'sans-serif','font.sans-serif':['Microsoft YaHei','SimHei','DejaVu Sans'],
                     'axes.unicode_minus':False,'axes.spines.top':False,'axes.spines.right':False,
                     'text.color':'#1c383b','axes.labelcolor':'#466568','axes.edgecolor':'#a8b6b5',
                     'xtick.color':'#577070','ytick.color':'#577070','font.size':10})
palette=LinearSegmentedColormap.from_list('wind',['#20375c','#216c98','#1ba59e','#b3d79a','#ffe395','#ee8b42','#af3a2d'])
sun=LinearSegmentedColormap.from_list('sun',['#21394f','#57889d','#d8e1ce','#ffe0a2','#f69c51','#b84020'])


def listed(path,width):
    raw=path.read_text(encoding='ascii')
    match=re.search(r'(?m)^(\d+)\s*\n\(\s*\n(.*?)\n\)',raw,re.S)
    if not match:raise ValueError('不支持的 OpenFOAM 文件 '+path.name)
    n=int(match.group(1))
    data=match.group(2)
    if not width:
        lines=data.splitlines()
        if len(lines)!=n:raise ValueError('网格面数异常')
        return lines
    arr=np.fromstring(data.replace('(',' ').replace(')',' '),sep=' ').reshape(n,width)
    if not np.isfinite(arr).all():raise ValueError('场数据存在缺失或无穷值')
    return arr


def section(folder,result,z=1.5):
    from shapely.geometry import MultiPoint,box
    mesh=folder/'stl/constant/polyMesh'
    t=result['new_time'][0]
    if not re.fullmatch('[0-9]+',t) or not result['passed']:raise ValueError('未通过求解校核')
    state=folder/'stl'/t
    for field in ('U','p'):
        if h.digest(state/field)!=result[field+'_SHA256']:raise ValueError('场文件发生变化')
    if not re.search(r'dimensions\s+\[0 2 -2 0 0 0 0\]',(state/'p').read_text()):
        raise ValueError('未知压力单位')
    vel=listed(state/'U',3)
    pressure=listed(state/'p',1)[:,0]
    points=listed(mesh/'points',3)
    faces=listed(mesh/'faces',0)
    own=listed(mesh/'owner',1).ravel().astype(int)
    near=listed(mesh/'neighbour',1).ravel().astype(int)
    if len(faces)!=len(own) or len(vel)!=len(pressure) or len(vel)!=result['cells']:
        raise ValueError('网格和场不匹配')
    cells=defaultdict(list)
    above=points[:,2]>z
    for i,line in enumerate(faces):
        count,indices=line.rstrip(')').split('(')
        ids=list(map(int,indices.split()))
        if len(ids)!=int(count):raise ValueError('网格面索引异常')
        for j,idx in enumerate(ids):
            prev=ids[j-1]
            if above[idx]==above[prev]:continue
            x,y=points[idx],points[prev]
            point=x[:2]+(y[:2]-x[:2])*((z-x[2])/(y[2]-x[2]))
            cells[own[i]].append(point)
            if i<len(near):cells[near[i]].append(point)
    crop=box(-16,-16,16,16)
    polys=[]
    rows=[]
    for k,pts in sorted(cells.items()):
        # Convex section approximation of each cut volume, clipped to the plotted square.
        g=MultiPoint(pts).convex_hull.intersection(crop)
        if g.area<1e-9:continue
        polys.append(np.array(g.exterior.coords))
        rows.append([k,g.centroid.x,g.centroid.y,z,g.area,*vel[k],np.linalg.norm(vel[k]),pressure[k]])
    if not rows:raise ValueError('截面无数据')
    return polys,np.array(rows)


def layout(title,note,rows,cols):
    fig,axs=plt.subplots(rows,cols,figsize=(13,2.1+rows*4.55),squeeze=False)
    fig.subplots_adjust(left=.06,right=.875,top=1-1.55/fig.get_figheight(),bottom=.87/fig.get_figheight(),wspace=.17,hspace=.37)
    fig.text(.054,1-.54/fig.get_figheight(),title,fontsize=20,weight='bold')
    fig.text(.055,1-.90/fig.get_figheight(),note,fontsize=10,color='#546f6b')
    return fig,axs


def scale(fig,axes,img,label):
    pos=axes[-1].get_position()
    bar=fig.colorbar(img,cax=fig.add_axes([.895,pos.y0,.012,pos.height]))
    bar.set_label(label)


def save(fig,d,stem,footer):
    fig.text(.055,.19/fig.get_figheight(),footer,color='#486767',fontsize=9)
    for ext in ('svg','png'):fig.savefig(d/(stem+'.'+ext),dpi=190,facecolor='white')
    plt.close(fig)


def winds(d,pairs):
    data=[]
    for i,(f,p,r) in enumerate(pairs):
        if p['speed']!=r['inlet']:raise ValueError('来流与记录不一致')
        polys,rows=section(f,r)
        data.append((p['speed'],polys,rows))
        np.savetxt(d/f'wind_{i+1}.csv',rows,delimiter=',',fmt='%.9g',comments='',
                   header='cell,x_m,y_m,z_m,area_m2,Ux,Uy,Uz,speed_m_s,p_kinematic_m2_s2')
    if h.digest(pairs[0][0]/'building.stl')!=h.digest(pairs[1][0]/'building.stl'):
        raise ValueError('两个工况模型不一致')
    fig,axs=layout('01    行人高度风场    /    西风双工况','VENT 随附 OpenFOAM   ·   独立算例     |     Z = 1.50 m     |     32 × 32 m 范围     |     箭头为水平速度分量，北向朝上',2,2)
    for j,(key,title,label) in enumerate([(8,'风速','m/s'),(9,'运动压力','m²/s²')]):
        top=max(abs(rows[:,key]).max() for _,_,rows in data)
        for ax,(speed,polys,rows) in zip(axs[j],data):
            values=rows[:,key]
            img=PolyCollection(polys,array=values,cmap=palette if j==0 else 'RdBu_r',edgecolors='none',antialiased=False)
            img.set_clim(0 if not j else -top,top)
            ax.add_collection(img)
            if not j:
                ax.quiver(*rows[:,[1,2,5,6]].T,scale=180,color='#102b37',width=.0024,alpha=.86)
            ticks=[-16,-8,0,8,16]
            ax.set(xlim=(-16,16),ylim=(-16,16),aspect='equal',xticks=ticks,yticks=ticks,xlabel='X  /  m',ylabel='Y  /  m',facecolor='#edeae3')
            avg=np.average(values,weights=rows[:,4])
            ax.set_title(f'{speed:g} m/s    {title}    ·    面积加权均值 {avg:.2f} {label}',loc='left',fontsize=11)
        scale(fig,axs[j],img,label)
    warning='有网格警告，详见工况记录。' if any(r.get('warnings') for _,_,r in pairs) else ''
    save(fig,d,'wind',warning+'网格单元截面按交点凸包近似，空白处无流体数据。运动压力为求解器 p，未经密度换算。未作规范判定。')


def sunlight(d,pairs):
    project=len(pairs)==1
    kind='有无遮盖' if project else '挑檐深度'
    lat=pairs[0][1]['latitude']
    if any(p['latitude']!=lat for _,p,_ in pairs):raise ValueError('纬度不一致')
    cases=['基础模型','叠加顶棚'] if project else ['挑檐 '+str(p['depth'])+' m' for _,p,_ in pairs]
    rows=2 if project else 3
    fig,axs=layout('02    '+kind+'    /    '+('场地直晒时数' if project else '小院直晒与室内采光'),
                   f'DALI 随附 Radiance   ·   独立算例     |     北纬 {lat:g}°     |     真太阳时 09–15 时，每 10 分钟采样     |     +Y 向北',rows,2)
    for j,(name,title) in enumerate([('winter','冬至'),('summer','夏至'),('day','均匀天空')][:rows]):
        arrays=[]
        for k,case in enumerate(cases):
            f,p,r=pairs[0 if project else k]
            src=f/(('base_' if k==0 else 'full_')+name+'.csv' if project else name+'D.csv')
            a=np.loadtxt(src,delimiter=',',skiprows=1,ndmin=2)
            if not np.isfinite(a).all():raise ValueError('结果存在缺失值')
            if j<2 and (a.shape[1]!=40 or not np.isin(a[:,4:],[0,1]).all() or not np.allclose(a[:,3],a[:,4:].sum(axis=1)/6,atol=.00001)):
                raise ValueError('时数与逐时遮挡不一致')
            if not project and j<2:a=a[a[:,2]<.2]
            arrays.append(a)
        if not np.array_equal(arrays[0][:,:3],arrays[1][:,:3]):raise ValueError('对照测点不一致')
        high=6 if j<2 else max(a[:,3].max() for a in arrays)
        for ax,case,a in zip(axs[j],cases,arrays):
            if len(set(a[:,2]))!=1:raise ValueError('请按同一高度分组')
            img=ax.scatter(a[:,0],a[:,1],c=a[:,3],marker='s',s=min(68,70000/len(a)),lw=0,cmap=sun,vmin=0,vmax=high)
            ax.set(aspect='equal',xlabel='X  /  m',ylabel='Y  /  m',facecolor='#f2f0eb')
            ax.set_title(f'{case}   ·   {title}   /   Z {a[0,2]:g} m   /   均值 {a[:,3].mean():.2f}'+(' h' if j<2 else '%'),loc='left',fontsize=10)
        scale(fig,axs[j],img,'直晒时数  /  h' if j<2 else '照度比  /  %')
    save(fig,d,'solar','图示为离散测点的算术均值，空白区未采样。直晒只计太阳几何可见性。'+('' if project else '室内为无玻璃开口、均匀天空照度比。')+'非原生日照或采光报告。')


def render(d,jobs):
    out=d/'figures'
    out.mkdir()
    pairs=[]
    for i,jid in enumerate(jobs):
        f=b.JOBS/b.valid(jid)
        a=b.status(jid)
        if a['state']!='done' or f.resolve()!=f or not a.get('hashes'):raise ValueError('仅支持本版已完成任务')
        for name,sha in a['hashes'].items():
            src=f/name
            if not src.resolve().is_relative_to(f) or h.digest(src)!=sha:raise ValueError('文件校验失败 '+name)
            if src.suffix=='.csv':(out/(str(i+1)+'_'+src.name)).write_bytes(src.read_bytes())
        pairs.append((f,b.read(f/'params.json'),a['result']))
        b.save(out/f'case_{i+1}.json',dict(job=jid,hashes=a['hashes'],params=pairs[-1][1],result=a['result'],native_verified=False))
    (winds if pairs[0][1]['kind']=='VENT' else sunlight)(out,pairs)
    if pairs[0][1]['kind']=='SUNGRID':
        import boards
        try:
            sheet=boards.solar_sheet(jobs[0],'顶棚前后 · 直晒对照','比较相同测点与时段。独立试算，非原生报告。')
            (out/'board.html').write_bytes(b.Path(sheet['path']).read_bytes())
        except ValueError as exc:
            b.save(out/'board_skip.json',dict(reason=str(exc)))
    b.save(out/'manifest.json',{p.name:h.digest(p) for p in out.iterdir()})
    with zipfile.ZipFile(d/'study.zip','w',zipfile.ZIP_DEFLATED) as z:
        for p in out.iterdir():z.write(p,p.name)
    files=dict(png=str(next(out.glob('*.png'))),svg=str(next(out.glob('*.svg'))),archive=str(d/'study.zip'))
    if (out/'board.html').exists():files['board']=str(out/'board.html')
    return files


def labels(path,out):
    """Categorical only. Never turn a plus suffix into an invented duration."""
    from collections import Counter
    if not 0<path.stat().st_size<32_000_000:raise ValueError('CSV 大小异常')
    buf=path.read_bytes()
    rows=list(csv.DictReader(io.StringIO(buf.decode('utf-8-sig'))))
    if not 1<=len(rows)<=250000:raise ValueError('标注数量异常')
    tags=[r['label'] for r in rows]
    if any(not re.fullmatch(r'[0-9]{1,2}([.:][0-9]{1,5})?\+?',v) for v in tags):
        raise ValueError('存在未识别标注')
    xyz=np.array([[float(r[k])/1000 for k in ('x_mm','y_mm','z_mm')] for r in rows])
    if not np.isfinite(xyz).all() or len(set(xyz[:,2]))!=1 or len(set(map(tuple,xyz[:,:2])))!=len(rows):
        raise ValueError('标注坐标重复、无效或分层，请先检查结果图层')
    counts=Counter(tags)
    names=sorted(counts,key=lambda v:(float(v.rstrip('+').replace(':','.')),v))
    if len(names)>36:raise ValueError('类别过多，请按时制和标签规则单独处理')
    out.mkdir(parents=True)
    (out/'labels.csv').write_bytes(buf)
    with (out/'counts.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f)
        w.writerow(['label','count','share_percent'])
        for n in names:w.writerow([n,counts[n],round(100*counts[n]/len(rows),3)])
    fig,axs=plt.subplots(1,2,figsize=(14,8),gridspec_kw={'width_ratios':[1.35,1]})
    fig.subplots_adjust(left=.064,right=.943,bottom=.14,top=.80,wspace=.22)
    fig.text(.06,.91,'SUN    /    日照结果图层     ·     标注分布与频数',fontsize=20,weight='bold')
    fig.text(.06,.86,f'共 {len(rows):,} 个文字标注    /    {len(names)} 类    /    位置取文字包围盒中心，按毫米转米    /    数据来源为 DWG「日-结果」图层导出表')
    colors=sun(np.linspace(.03,.98,len(names)))
    ax,bar=axs
    mapping={n:k for k,n in enumerate(names)}
    ax.scatter(*xyz[:,:2].T,c=colors[[mapping[v] for v in tags]],s=min(60,198000/len(rows)),lw=0,marker='s')
    ax.set(aspect='equal',xlabel='X  /  m',ylabel='Y  /  m',facecolor='#f0eee7')
    nvals=[counts[k] for k in names]
    bars=bar.barh(names,nvals,color=colors,height=.76)
    bar.bar_label(bars,padding=5,fontsize=9)
    bar.set(xlabel='标注数量  /  个',xlim=(0,max(nvals)*1.2))
    bar.invert_yaxis()
    save(fig,out,'sun_labels','保留原始数字及加号，颜色对应类别。空白处无标注。计算日期、时段、标注含义和测点高度须核对工程设置，不能据此认定达标率。')
    info=dict(png=str(out/'sun_labels.png'),svg=str(out/'sun_labels.svg'),table=str(out/'counts.csv'),
              counts=dict(counts),samples=len(rows),sha256=h.digest(out/'labels.csv'),native_verified=False)
    b.save(out/'result.json',info)
    return info


def report(run,index,column,unit,basis,relation,limit):
    import flows
    d=flows.location(run)
    records=b.read(d/'captures.json')
    if not 0<=index<len(records):raise ValueError('检查报告索引')
    rec=records[index]
    src=flows.Path(rec['file'])
    if (not src.resolve().is_relative_to(d/'reports') or src.suffix.lower()!='.csv'
        or src.stat().st_size>16_000_000 or h.digest(src)!=rec['sha256']):
        raise ValueError('仅支持未改动的 CSV，最大 16 MB')
    buf=src.read_bytes()
    try:text=buf.decode('utf-8-sig')
    except UnicodeError:text=buf.decode('gb18030')
    table=csv.DictReader(io.StringIO(text))
    fields=table.fieldnames
    if not fields or len(set(fields))!=len(fields) or len(fields)>256:raise ValueError('列名缺失或重复')
    if not column:return dict(fields=fields,sha256=rec['sha256'],native_verified=False)
    if column not in fields:raise ValueError('列不存在')
    arr=np.asarray([float(row[column]) for row in table])
    if not len(arr) or not np.isfinite(arr).all():raise ValueError('缺测或数值异常')
    if relation not in ('','<=','>=') or bool(relation)!=bool(basis) or not math.isfinite(limit):
        raise ValueError('判断必须同时提供判据依据和 <= 或 >=')
    data=dict(column=h.clean(column),unit=h.clean(unit),sha256=rec['sha256'],n=len(arr),
              mean=float(arr.mean()),minimum=float(arr.min()),maximum=float(arr.max()),native_verified=False)
    fig,ax=plt.subplots(figsize=(11,5))
    fig.subplots_adjust(bottom=.19)
    ax.plot(np.arange(1,len(arr)+1),arr,color='#187a75',lw=1.4,marker='.' if len(arr)<100 else None)
    ax.set(xlabel='原表行序（首个数据行为 1）',ylabel=unit)
    ax.set_title(column+'   /   '+str(len(arr))+' 个读数',loc='left')
    if relation:
        flags=(arr<=limit) if relation=='<=' else (arr>=limit)
        data.update(basis=h.clean(basis),relation=relation,limit=limit,matched=int(flags.sum()))
        ax.axhline(limit,label=f'{relation} {limit:g} {unit}',color='#cd602f',ls='--')
        ax.legend()
    out=d/uuid.uuid4().hex
    out.mkdir()
    save(fig,out,'metric','采集文件数值列，未认证来源。'+('比较依据   '+basis[:55] if basis else '未指定阈值。'))
    data.update(png=str(out/'metric.png'),svg=str(out/'metric.svg'))
    b.save(out/'metric.json',data)
    return data
