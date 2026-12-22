"""Local competition board templates and candidate export tracking."""
import base64, csv, hashlib, html, math, uuid
from pathlib import Path
import bridge as b

GROUPS = dict(VENT=range(4,10), DALI=(10,11,12), SUN=(13,14,15),
              BPV=(15,28,29,30), TERA=(16,17), ITES=(17,18), SEDU=(19,20),
              BECS=(22,23,24), BECH=(23,), BESI=(23,24), PHES=(22,23,24), CEEB=(25,26,27))

def rules(module='',rule_id=0,keyword=''):
    if module: module=b.module(module)
    if not 0<=rule_id<=36: raise ValueError('编号范围 1–36，0 表示全部')
    items=[]
    with Path(__file__).with_name('drawing_rules.csv').open(encoding='utf-8-sig',newline='') as f:
        for row in csv.DictReader(f):
            n=int(row['编号'])
            if rule_id and n!=rule_id:continue
            if keyword.casefold() not in ' '.join(row.values()).casefold():continue
            mods=[m for m,nums in GROUPS.items() if n in nums]
            if module and module not in mods:continue
            items.append(dict(row,modules=mods))
    return dict(count=len(items),items=items,note='模块仅表示专题关联。空列表表示跨专业或需另行取数。')

def artifacts(job_id):
    jid=b.valid(job_id)
    if (b.JOBS/jid/'state.json').exists():raise ValueError('独立求解器没有 CAD 回执')
    meta=b.read(b.BUS/(jid+'.json'))
    m=b.module(meta['module'])
    root=b.CASES/m
    dwg=Path(meta['dwg']).resolve()
    if (root.resolve()!=root or not dwg.is_relative_to(root) or dwg.suffix.lower()!='.dwg'
        or not dwg.is_file() or (meta['code'] not in b.CAT[m]['actions'] and meta['code'] not in b.CAD_EXPORTS and
                                 (m,meta['code'])!=('SUN','GBSSUNCSV'))):
        raise ValueError('需要已绑定的业务命令及有效 DWG 副本')
    status=b.status(jid)
    candidates=[]
    if status['state']=='command_ended':
        for path in status['changed_files']:
            p=Path(path).resolve()
            if not p.is_relative_to(dwg.parent):continue
            if p.suffix.lower() not in {'.pdf','.csv','.xlsx','.xls','.doc','.docx','.png','.jpg','.jpeg','.bmp','.res','.dwg','.dxf'}:continue
            st=p.stat()
            if not 0<st.st_size<=64*1024**2 or st.st_mtime<meta['submitted']:continue
            with p.open('rb') as f:sha=hashlib.file_digest(f,'sha256').hexdigest()
            candidates.append(dict(name=p.relative_to(dwg.parent).as_posix(),sha256=sha,bytes=st.st_size))
    return dict(job=jid,module=m,command=meta['code'],state=status['state'],files=candidates,
                native_verified=False,note='候选文件按目录、时间和变更筛选。须人工核对图纸、工况、图例和报告内容。')

def export(content,jid):
    file=b.JOBS/('board-'+uuid.uuid4().hex+'.html')
    file.write_text('<!doctype html><html lang="zh"><meta charset="utf-8"><meta name="viewport" content="width=device-width">'+
        '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'; img-src data:">'+
        '<title>GBSLink · 分析图</title>'+content+'</html>',encoding='utf8')
    return dict(path=str(file),job=jid,native_verified=False,
                sha256=hashlib.sha256(file.read_bytes()).hexdigest())

def esc(s):
    if not isinstance(s,str) or not s.strip() or len(s)>160:raise ValueError('请填入 1 至 160 个字符')
    return html.escape(s)

def cad_sheet(title,rule_id,panels):
    if not rule_id or not 1<=len(panels)<=6:raise ValueError('指定一条规则和 1–6 幅图')
    rule=rules(rule_id=rule_id)['items'][0]
    parts=[]
    for item in panels:
        jid=b.valid(item['job'])
        proof=artifacts(jid)
        if rule['modules'] and proof['module'] not in rule['modules']:raise ValueError('模块与专题不符')
        entry=next((x for x in proof['files'] if x['sha256']==item['sha256']),None)
        if not entry or entry['bytes']>8*1024**2:raise ValueError('需要匹配的新图像，单张上限 8 MB')
        path=Path(b.read(b.BUS/(jid+'.json'))['dwg']).resolve().parent
        p=(path/entry['name']).resolve()
        if not p.is_relative_to(path):raise ValueError('路径超出范围')
        raw=p.read_bytes()
        mime='png' if raw.startswith(b'\x89PNG\r\n\x1a\n') else 'jpeg' if raw.startswith(b'\xff\xd8\xff') else ''
        if not mime or hashlib.sha256(raw).hexdigest()!=entry['sha256']:raise ValueError('仅接受未变化的 PNG 或 JPEG')
        parts.append(f'<section><h2>{esc(item["label"])}</h2><img src="data:image/{mime};base64,{base64.b64encode(raw).decode()}">'
                     f'<p>{esc(item["conditions"])}</p><small>{proof["module"]} · {jid} · {entry["sha256"][:16]}</small></section>')
    return export('<style>body{font:18px Microsoft YaHei;color:#19393c;margin:4%}main{display:grid;grid-template-columns:repeat(2,1fr);gap:28px}img{width:100%}section{border-top:2px solid #166a69;break-inside:avoid}small{overflow-wrap:anywhere}</style>'
                  f'<body>CAD 输出候选图　/　待人工复核　　{rule_id:02d}　{esc(rule["图表"])}<h1>{esc(title)}</h1>'
                  f'<p>{esc(rule["绘制"])}</p><main>{"".join(parts)}</main><p>复核要点　{esc(rule["核对"])}</p></body>',
                  [i['job'] for i in panels])


PALETTE=['#263955','#336185','#488f9c','#8ec7ae','#e6dd9e','#f4b45e','#dc683b']
STYLE="""
<style>
*{box-sizing:border-box}body{background:#dbe0dd;margin:0;color:#173739;font:18px 'Microsoft YaHei',sans-serif}
article{width:1600px;height:1200px;background:#faf9f3;margin:0 auto 16px;padding:42px 54px;break-after:page}
header,footer,.row{display:flex;justify-content:space-between;align-items:center}
header{height:114px;border-bottom:3px solid #173739;padding-bottom:19px}h1{font-size:42px;letter-spacing:2px;margin:6px 0 0}
em{font:600 16px Arial;color:#197d76;letter-spacing:3px}b{font-weight:600}aside{font-size:17px;line-height:1.85;text-align:right}
strong{color:#c3542c;font:600 32px Arial}small,footer{font-size:16px;color:#516966}
main{display:grid;grid-template-columns:448px 448px 1fr;gap:22px;margin-top:26px}
h2{font-size:23px;margin:0 0 14px}section{border-top:1px solid #91aaa1;padding:14px 0}
svg{width:100%;display:block} .caption{margin:8px 0 7px;font-size:17px}
.legend{display:inline-flex;gap:2px;margin:0 12px;vertical-align:middle}.legend i{width:54px;text-align:center;font:17px/30px Arial}
footer{border-top:1px solid #91aaa1;margin-top:16px;padding-top:13px}
table{border-collapse:collapse;width:100%;font-size:17px;margin-top:6px}td,th{padding:5px 5px;text-align:right;border-bottom:1px solid #cad5cb}
td:first-child,th:first-child{text-align:left}th{font-weight:500;color:#526965}p{line-height:1.65;margin:12px 0}
.frames{display:grid;grid-template-columns:repeat(5,1fr);gap:16px;margin:12px 0}
@page{size:1600px 1200px;margin:0}@media print{article{margin:0}body{print-color-adjust:exact;-webkit-print-color-adjust:exact}article:last-child{break-after:auto}}
</style>"""

def solar_sheet(job_id,title,notes,zone=None):
    import numpy as np
    jid=b.valid(job_id)
    d=b.JOBS/jid
    if d.resolve()!=d or b.read(d/'state.json')['state']!='done' or b.read(d/'params.json')['kind']!='SUNGRID':
        raise ValueError('请选择已完成的 project_sungrid 任务')
    rec=b.read(d/'result.json')
    def checked(name,sha):
        file=d/name
        if file.resolve()!=file or file.stat().st_size>32*1024**2 or hashlib.sha256(file.read_bytes()).hexdigest()!=sha:
            raise ValueError('输入或结果已变化，请重算')
        return file
    checked('scene.json',rec['input_sha256'])
    data={}
    points=None
    for key in ['base','full']:
        for season in ['winter','summer']:
            filename=key+'_'+season+'.csv'
            a=np.loadtxt(checked(filename,rec['sha256'][filename]),delimiter=',',skiprows=1,ndmin=2)
            if (a.shape[1]!=40 or not np.isfinite(a).all() or not np.isin(a[:,4:],[0,1]).all()
                or not np.allclose(a[:,3],a[:,4:].sum(axis=1)/6)):raise ValueError('时间列与累计值不一致')
            if points is not None and not np.array_equal(points,a[:,:3]):raise ValueError('比较图坐标不一致')
            points=a[:,:3]
            data[key,season]=a[:,3:]
    x,y,z=points.T
    if np.ptp(z)>1e-5 or len(np.unique(points,axis=0))!=len(x):raise ValueError('只支持单一标高的规则网格')
    steps=[np.diff(np.unique(v)) for v in (x,y)]
    if any(len(v)==0 for v in steps):raise ValueError('需要二维网格')
    step=min(v.min() for v in steps)
    u,v=(x-x.min())/step,(y.max()-y)/step
    if any(np.max(np.abs(k-np.rint(k)))>1e-4 or k.max()>600 for k in (u,v)):raise ValueError('需要等距方格且每轴最多 601 格')
    u,v=np.rint(u).astype(int),np.rint(v).astype(int)
    w,h=u.max()+1,v.max()+1
    reg=np.ones(len(x),bool)
    if zone:
        cx,cy,r=zone['x'],zone['y'],zone['r']
        if not all(type(k) in (int,float) and math.isfinite(k) for k in [cx,cy,r]) or r<=0:raise ValueError('圆形分区参数有误')
        reg=(x-cx)**2+(y-cy)**2<=r*r
        if not reg.any():raise ValueError('分区内没有测点')
    area=esc(zone['name']) if zone else '全场'
    title=esc(title)
    if len(title)>18 or (zone and len(zone['name'])>8) or len(notes)>75:raise ValueError('展板标题限 18 字，分区名 8 字，说明 75 字')
    def mapview(values,instant=False):
        colors=['#385e6c','#f2cc88'] if instant else PALETTE
        grid=np.full((h,w),-1,int)
        grid[v,u]=values.astype(int)
        paths=['']*len(colors)
        for j,line in enumerate(grid):
            edges=np.r_[0,np.where(np.diff(line))[0]+1,w]
            for start,end in zip(edges[:-1],edges[1:]):
                c=line[start]
                if c>=0:paths[c]+=f'M{start} {j}h{end-start}v1H{start}Z'
        shapes=''.join(f'<path fill="{c}" d="{p}"/>' for c,p in zip(colors,paths))
        mark=''
        if zone:
            mark=f'<circle cx="{(cx-x.min())/step+.5}" cy="{(y.max()-cy)/step+.5}" r="{r/step}" stroke="#152f32" stroke-width=".55" fill="none" stroke-dasharray="1.4 0.7"/>'
        return f'<svg height="{249 if instant else 396}" viewBox="0 0 {w} {h}"><rect width="{w}" height="{h}" fill="#d9dcd7"/><g shape-rendering="crispEdges">{shapes}</g>{mark}</svg>'
    def header(i,label):
        return f'<article><header><div><em>GBS LINK　 /　 SOLAR ACCESS　　0{i}　 —　 02</em><h1>{title}　·　{label}</h1></div><aside>北纬 {rec["latitude"]:g}°　/　假定模型 +Y 朝北 ↑　/　真太阳时 09:00–15:00<br>计算面 +{z[0]:g} m　 /　 {step:g} m 方格　 /　 {len(x):,} 点　 /　 10 min 步长</aside></header>'
    def footer():
        return f'<footer><span>DALI 随附 Radiance 独立求解　·　概念模型，仅算直射可见性，未经 SUN 原生报告核验</span><span>任务　{jid}</span></footer></article>'
    legend=''.join(f'<i style="background:{c};color:{"white" if i<3 else "#132f31"}">{i}{"–"+str(i+1) if i<6 else ""}</i>' for i,c in enumerate(PALETTE))
    first=header(1,'折檐下的日照时长')
    first+=f'<div class="row" style="margin:20px 0 8px"><span>累计直射时长（h）<span class="legend">{legend}</span>左闭右开，6 为满时段</span><span>灰色为无测点区　 /　{("虚线圈为"+area+"　 /　") if zone else ""}图幅 {w*step:g} × {h*step:g} m</span></div>'
    second=header(2,'逐时光影与遮阴')
    second+=f'<p>设计方案　　<span style="background:#385e6c;color:white">　阴影　</span>　<span style="background:#f2cc88">　直射　</span>　灰色为无测点区。每幅图右下角为{area}的遮阴点占比。图面朝向、范围及取点与前页一致。</p>'
    metrics={}
    for season,label in [('winter','冬至'),('summer','夏至')]:
        a=data['base',season];c=data['full',season]
        if np.any(c[:,1:]>a[:,1:]):raise ValueError('新增遮挡后可见性异常，请复核')
        first+='<main>'
        for k,arr in [('A　无屋盖',a),('B　折檐与光伏',c)]:
            first+=f'<section><div class="row"><h2>{label}　 /　 {k}</h2><small>全场均值 {arr[:,0].mean():.2f} h</small></div>{mapview(arr[:,0])}</section>'
        aa=a[reg];cc=c[reg];diff=aa[:,0].mean()-cc[:,0].mean()
        metrics[season]=dict(points=int(reg.sum()),base=float(aa[:,0].mean()),design=float(cc[:,0].mean()),reduction=float(diff))
        first+=f'<section><h2>{area}　/　{reg.sum():,} 点</h2>平均直射时长减少　<strong>{diff:.2f}</strong> h<table><tr><th>统计项</th><th>A</th><th>B</th><th>B − A</th></tr>'
        for key,func,unit in [('平均时长',lambda ar:ar[:,0].mean(),'h'),('无直射',lambda ar:100*(ar[:,0]==0).mean(),'%'),('满 6 小时',lambda ar:100*(ar[:,0]==6).mean(),'%')]:
            k1,k2=func(aa),func(cc)
            first+=f'<tr><td>{key}</td><td>{k1:.2f}{unit}</td><td>{k2:.2f}{unit}</td><td>{k2-k1:+.2f}{" 点" if unit=="%" else " h"}</td></tr>'
        first+='</table><div class="caption">各时刻直射点占比　　<span style="color:#167572">━ A</span>　<span style="color:#c3542c">━ B</span>　　点表示百分点</div>'
        first+='<svg viewBox="0 0 520 145" style="font:14px Arial;fill:#46625e">'
        for j in [0,50,100]:
            first+=f'<path d="M43 {115-j}h460" stroke="#c0cec5"/><text x="2" y="{120-j}">{j}%</text>'
        for ar,color in [(aa,'#167572'),(cc,'#c3542c')]:
            xy=' '.join(f'{43+(i+.5)*460/36:.2f},{115-q*100:.2f}' for i,q in enumerate(ar[:,1:].mean(axis=0)))
            first+=f'<polyline points="{xy}" stroke="{color}" stroke-width="3" fill="none"/>'
        first+=''.join(f'<text x="{43+i*460/6}" y="138" text-anchor="middle">{9+i:02d}:00</text>' for i in range(7))+'</svg></section></main>'
        second+=f'<section><h2>{label}　 /　太阳赤纬 {"−" if season=="winter" else "+"}23.44°</h2><div class="frames">'
        for i in [0,9,18,27,35]:
            hh,mm=divmod(545+10*i,60)
            second+=f'<div>{mapview(c[:,1+i],True)}<div class="row caption"><b>{hh:02d}:{mm:02d}</b><span>{100*(1-cc[:,1+i].mean()):.1f}% 遮阴</span></div></div>'
        second+='</div></section>'
    second+='<p>'+esc(notes)+'</p><small>每 10 分钟取中点，累计值为 36 次可见性判定之和除以 6。仅比较指定时段，不推算全年或规范达标率。</small>'
    second+=f'<p>统计范围　{area} · {reg.sum():,} 点。上方两组阴影图取自 36 个采样时刻。阴影比例按区内被遮挡点数占有效点数计算。</p>'
    first=first.replace('<main>','<main style="margin-top:8px">').replace('height="396"','height="361"')
    result=export(STYLE+'<body>'+first+footer()+second+footer()+'</body>',jid)
    result.update(metrics=metrics,rule_ids=[13,14,34,35],zone=zone,source='offline_solver')
    return result

def sun_labels(job_id,sha256,title,conditions,grid_mm=1000,group=0):
    """Display native labels as categories. No numeric imputation for plus labels."""
    import re
    from collections import Counter,defaultdict
    if len(title)>20 or len(conditions)>75:raise ValueError("请将标题和工况分别控制在 20 和 75 字内")
    proof=artifacts(job_id)
    if proof['module']!='SUN' or proof['command'] not in ('LJ_RZ_QYFX','GBSSUNCSV'):
        raise ValueError('需要 SUN 区域分析任务')
    meta=b.read(b.BUS/(job_id+'.json'))
    dwg=Path(meta['dwg']).resolve()
    item=next((e for e in proof['files'] if e['sha256']==sha256 and
               re.fullmatch(re.escape(dwg.stem)+r'\.sun-[a-f0-9]{32}\.csv',e['name'])),None)
    if not item or grid_mm<1 or grid_mm>100000:raise ValueError('需指定本次导出 CSV 的 SHA-256 及有效网格')
    p=dwg.parent/item['name']
    from sun_records import load as load_labels
    src=load_labels(p,sha256)
    if src.problem:raise ValueError(src.problem)
    selected=src.choice(group,sha256)
    if selected is None:
        raise ValueError("图中存在多组网格。请先用 sun_labels 对照，再提供明确的 group 和完整源表摘要。")
    block=src.group(selected)
    points={}
    for entry in block:
        if not re.fullmatch(r'[0-9]{1,2}\+?',entry.tag):raise ValueError('仅支持整点和带 + 标注')
        points[entry.x/10000,entry.y/10000]=entry.tag
    group_note=f"　 /　导出组 {selected}（共 {src.total} 组）" if src.total>1 else ""
    counts=Counter(points.values())
    if not points or len(counts)>21:raise ValueError('无有效网格或标记种类超过 21')
    classes=sorted(counts,key=lambda x:(int(x.rstrip('+')),x.endswith('+')))
    x0=min(x for x,y in points)
    y0=max(y for x,y in points)
    paths=defaultdict(list)
    w=h=0
    occupied=set()
    for (x,y),label in points.items():
        u,v=(x-x0)/grid_mm,(y0-y)/grid_mm
        if max(abs(u-round(u)),abs(v-round(v)))>.01:raise ValueError('文字中心与网格不匹配')
        i,j=round(u),round(v)
        if (i,j) in occupied:raise ValueError('多个标注映射到同一格，请检查网格间距')
        occupied.add((i,j))
        w,h=max(i+1,w),max(j+1,h)
        paths[label].append(f'M{i} {j}h1v1h-1Z')
    if w*h>1000000:raise ValueError('网格过大')
    palette=['#213551','#254e72','#206886','#217e94','#33959d','#55a9a0','#80ba9c',
             '#aecb98','#ced593','#e9d789','#f4cd76','#f5b960','#f49c50','#e88041','#db6637','#c74c33','#a63631']
    layers=bars=''
    for i,label in enumerate(classes):
        color=palette[round(i*16/max(1,len(classes)-1))]
        layers+=f'<path fill="{color}" d="{"".join(paths[label])}"/>'
        n=counts[label]
        bars+=f'<div class="row" style="height:{min(42,755//len(classes))}px"><b style="width:44px">{label}</b><span style="width:48%;background:#e8eae1"><div style="height:16px;width:{100*n/max(counts.values()):.3f}%;background:{color}"></div></span><span style="width:76px;text-align:right">{n:,}</span><span style="width:76px;text-align:right">{100*n/len(points):.2f}%</span></div>'
    body=f'''<body><article><header><div><em>GBS LINK　/　SUN　　区域分析　·　原生工作图回读{group_note}</em>
    <h1>{esc(title)}</h1></div><aside>原始标注　{len(points):,} 点　 /　网格 {grid_mm} mm<br>
    文字中心范围　{(w-1)*grid_mm/1000:g} × {(h-1)*grid_mm/1000:g} m　 /　图上方为 +Y ↑</aside></header>
    <p style="color:#a33d27;font-weight:bold">{esc(conditions)}</p>
    <div style="display:grid;grid-template-columns:910px 1fr;gap:50px;height:853px"><div>
    <svg viewBox="0 0 {w} {h}" height="833"><rect width="{w}" height="{h}" fill="#deded7"/>
    <g shape-rendering="crispEdges">{layers}</g></svg></div>
    <section><h2>日照标记　 /　点数与占比</h2>{bars}</section></div>
    <small>原样保留“+”分档。灰色表示无标注，不计入分母。标注位置取文字外包框中心。工况由操作者填报，未作合规判定。</small>
    <footer><span>SUN　 /　{job_id}</span><span>CSV　SHA-256　{sha256[:24]}…　 /　规则 13、35</span></footer></article></body>'''
    if p.resolve()!=p or hashlib.sha256(p.read_bytes()).hexdigest()!=sha256:raise ValueError('制图期间文件变化')
    return dict(export(STYLE+body,job_id),labels=dict(counts),points=len(points),source_sha256=sha256,
                group_count=src.total,selected_group=selected,first_handle=block[0].raw[0],last_handle=block[-1].raw[0])
