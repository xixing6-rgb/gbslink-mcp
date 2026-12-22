"""Local human-in-the-loop runs. No login data, GUI control or automatic certification."""
import hashlib
import math
import re
import shutil
import time
import uuid
from pathlib import Path

import bridge as b

# Inputs that an operator can read back from the project, not automation promises.
PROFILES = {
    "VENT": ("室外或室内/风向和参考风速及高度/地表及边界/截面高度/开口与织物/网格及收敛判据",
             "工程设置 → 风场范围 → 选择室外或室内风场 → 结果管理 → 对应报告", "分区风速 m/s、坐标与速度分量、压力单位、收敛记录"),
    "DALI": ("楼层和房间/天空或气象年/玻璃透射率/反射率与遮挡/工作面与网格",
             "采光设置 → 采光计算或动态采光 → 分析结果 → 采光报告", "房间照度 lx 或采光系数 %，年度指标另列阈值和占用时段"),
    "SUN": ("日期和时制/起止与步长/日照标准/窗点或区域及高度/遮挡",
            "日照标准 → 窗照或区域分析 → 等日照线 → 日照报告", "窗点或区域时数 h、逐时遮挡与连续或累计口径"),
    "BPV": ("气象年/安装面及遮挡/组件容量和效率/倾角方位与控制/损耗与自用口径",
            "工程设置 → 倾角与辐照分析 → 光伏发电 → 光电统计 → 光伏报告", "逐月交流电量 kWh、装机 kWp、遮挡。跟踪未建模请明确备注"),
    "BECS": ("气候区与标准/功能及面积/围护构造/窗墙比/参照建筑",
             "工程设置 → 模型观察 → 能耗或隔热计算 → 节能报告", "构件传热系数、参照及设计结果、判据"),
    "BESI": ("气象年/分区面积/围护结构/逐时日程/系统效率与设定温度",
             "工程设置 → 气象参数 → 负荷计算 → 能耗计算 → 报表输出", "分项逐月能耗 kWh 和总量、面积 m²"),
    "BECH": ("气象参数/分区/围护结构/人员设备新风/温控及日程",
             "工程设置 → 气象参数 → 全年负荷 → 负荷浏览或显示", "分区冷热峰值 kW 和同时发生时刻、全年负荷表"),
    "CEEB": ("面积与功能/计算期/核算阶段/材料工程量与因子/运行能源与抵扣",
             "工程设置 → 核实能源及光伏数据 → 碳排计算 → 报告书（Word）。需在图纸内插表时另选碳排专篇及 DWG 模版", "阶段排放 tCO₂e、每年强度与抵扣依据"),
    "ITES": ("房间与时段/空气及辐射温度/湿度和风速/服装与活动量/评价模型",
             "工程设置 → 自然室温或室内风场 → 适用的舒适报告", "PMV、PPD % 或适用指标、统计时段"),
    "TERA": ("典型日与气象/参考点/地表材料及植被/截面高度/统计区域",
             "工程设置 → 模型观察 → 热岛计算 → 热环报告", "逐时温度 ℃、温差及参考点"),
    "PHES": ("气象及标准/面积边界/气密与热桥/设备效率/使用日程",
             "工程设置 → 负荷计算 → 能耗计算 → 能耗结果窗口选择报告书", "供暖需求、能耗强度及参照值"),
    "SEDU": ("声源与运行时间/频谱或声级/屏障和构造/接收点及高度/时段与指标",
             "工程与计算设置 → 噪声计算和彩图分析或隔声计算 → 对应报告", "昼夜等声级 dB(A) 或构件隔声 dB，按指标分列"),
    "SPON": ("汇水分区与面积/设计降雨/径流系数/设施类型与容积/控制目标",
             "工程设置 → 指标分析 → 综合指标 → 海绵专篇", "分区径流、调蓄 m³、控制率 %"),
}
ROOT = b.BASE / 'handoffs'


def profile(module):
    m = b.module(module)
    fields, steps, outputs = PROFILES[m]
    return dict(module=m, name=b.CAT[m]['name'], steps=steps, outputs=outputs,
                required=['场址与真北', '方案及图纸版本', *fields.split('/')],
                installed_actions={**b.CAT[m]['actions'],**(b.CAD_EXPORTS if b.CAT[m].get('installed') else {}),
                                   **({'GBSSUNCSV':'导出日照结果图层标注'} if m=='SUN' else {})}, native_verified=False)


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def case_path(m, name):
    root = b.CASES / m
    p = (root / name).resolve()
    if root.resolve()!=root or not p.is_relative_to(root) or p.suffix.lower() != '.dwg' or not p.is_file() or ':' in p.name:
        raise ValueError('只允许 cases/对应模块 内的 DWG 副本')
    return p


def clean(t):
    if not isinstance(t, str) or not t.strip() or len(t) > 300 or any(ord(c)<32 for c in t):
        raise ValueError("请提供简短的单行文字")
    if re.search(r'password|token|密码|口令|密钥', t, re.I):
        raise ValueError('不要在任务中填写账号或凭据')
    return t.strip()


def create(module, scenario, drawing, parameters, cad_job=''):
    info = profile(module)
    m = info['module']
    src = case_path(m, drawing)
    if cad_job:
        meta = b.read(b.BUS / (b.valid(cad_job)+'.json'))
        if meta['module'] != m or Path(meta['dwg']).resolve() != src or meta['code']=='PING':
            raise ValueError('回执和目标图纸或模块不匹配')
    scenario = clean(scenario)
    if set(parameters) - set(info['required']):
        raise ValueError('仅填写 profile 的 required 字段，含单位')
    actual = {k:clean(v) for k,v in parameters.items()}
    task = uuid.uuid4().hex
    d = ROOT/task
    d.mkdir(parents=True)
    (d/'return').mkdir()
    info.update(task=task, scenario=scenario, source=str(src), created=time.time(),
                drawing_sha256=digest(src), cad_job=cad_job, planned=actual)
    b.save(d/'plan.json',info)
    checklist='\n'.join(f"- {k}　{actual.get(k, '操作员填写并回报')}" for k in info['required'])
    (d/'操作单.txt').write_text(f"""GBSLink / {m} {info['name']} / {scenario}
任务 {task}
测试副本 {src}
导出位置 {d/'return'}

1. 从开始菜单启动对应模块，在本机完成授权。仅操作上面的测试副本。
   全人工方式无需 NETLOAD。若已派发命令，先确认是否正在运算、等选区或等参数，勿重复启动。
2. 按实际界面完成以下步骤。菜单仅作定位，不支持的功能请反馈。
{info['steps']}
3. 核对参数，逐项向助手回报实际设置。若与计划不同，以实际为准并注明原因。
{checklist}
4. 等计算结束，保存并重开工程后复查。将本次新导出的报告和数据复制到 return 目录。
建议导出 {info['outputs']}。只有截图可以反馈进度，不能完成报告核对。
5. 复制回复下列内容，助手会调用 handoff_status 和 handoff_return。
任务 {task}，已导出，重开后核对的指标名称、单位、报告数值、重开数值、页码或表号为____。
实际参数____。若卡住，回复任务号、当前步骤及界面提示。请勿发送账号密码。
""",encoding='utf-8-sig')
    return status(task)


def folder(task):
    d = ROOT / b.valid(task)
    if d.resolve()!=d or (d/'return').resolve()!=d/'return' or not (d/'plan.json').is_file():
        raise ValueError('任务目录异常或不存在')
    return d


def collect(d, plan):
    items=[]
    for f in sorted((d/'return').iterdir()):
        if f.resolve()!=f or not f.is_file() or f.name.startswith(('~','.')): continue
        ext=f.suffix.lower()
        if ext not in {'.pdf','.doc','.docx','.xls','.xlsx','.csv','.txt','.html','.png','.jpg','.dwg','.res','.dat'}:
            continue
        s=f.stat()
        if not 0<s.st_size<=250_000_000 or len(items)>=40:
            raise ValueError('每批最多 40 个非空文件，单文件上限 250 MB')
        with f.open('rb') as stream: head=stream.read(8)
        signature={'.pdf':b'%PDF-', '.xlsx':b'PK', '.docx':b'PK', '.png':b'\x89PNG', '.dwg':b'AC10'}.get(ext)
        if signature and not head.startswith(signature):raise ValueError('文件头异常 '+f.name)
        sha=digest(f)
        if s.st_mtime_ns!=f.stat().st_mtime_ns:raise ValueError('文件仍在写入，请稍后重试')
        items.append(dict(name=f.name, bytes=s.st_size, sha256=sha,
                          fresh=s.st_mtime >= plan['created']-2, report=ext in {'.pdf','.doc','.docx','.xlsx','.xls','.csv','.html'}))
    return items


def status(task):
    d=folder(task)
    plan=b.read(d/'plan.json')
    files=collect(d,plan)
    state='awaiting_operator'
    if any(f['report'] and f['fresh'] for f in files):state='awaiting_readback'
    if (d/'receipt.json').exists():
        receipt=b.read(d/'receipt.json')
        state=('operator_reviewed' if receipt['files']==files and receipt['plan_sha256']==digest(d/'plan.json')
               and all((d/'archive'/f['name']).is_file() and digest(d/'archive'/f['name'])==f['sha256'] for f in files)
               else 'evidence_changed')
    return dict(task=task,state=state,plan=plan,files=files,guide=str(d/'操作单.txt'),
                return_to=str(d/'return'),native_verified=False,
                missing_inputs=[k for k in plan['required'] if k not in plan['planned']] if not (d/'receipt.json').exists() else [],
                note='人工复核记录，文件哈希只检查一致性，不证明软件来源、合规或自动验收。')


def receive(task, actual, report_file, metric, unit, reported, reopened, location, operator_confirmed, deviation=''):
    d=folder(task)
    summary=status(task)
    plan=summary['plan']
    if operator_confirmed is not True or summary['state']!='awaiting_readback':
        raise ValueError('请先在本机导出新报告，并由操作员确认已重开核对。已归档任务不可覆盖。')
    if not any(f['report'] and f['fresh'] and f['name']==report_file for f in summary['files']):
        raise ValueError('请选择本次新报告或表格')
    if not math.isfinite(reported) or reported!=reopened:raise ValueError('数值无效或两次读数不一致，请按相同显示精度核实')
    if set(actual)!=set(plan['required']):raise ValueError('请逐项回报所有实际参数')
    actual={k:clean(v) for k,v in actual.items()}
    if any(v in ('未知','待定','待核实','待填写','-') for v in actual.values()):raise ValueError('仍有未核实参数')
    delta=[k for k,v in plan['planned'].items() if actual[k]!=v]
    if delta and not deviation:raise ValueError('请说明参数变更 '+str(delta))
    r=dict(task=task,module=plan['module'],plan_sha256=digest(d/'plan.json'),files=summary['files'],
           actual=actual,report=report_file,metric=clean(metric),unit=clean(unit),reported=reported,
           reopened=reopened,location=clean(location),changed=delta,deviation=clean(deviation) if deviation else '',
           time=time.time(),mode='operator_attestation',native_verified=False)
    temp=d/uuid.uuid4().hex
    temp.mkdir()
    for f in summary['files']:
        src=d/'return'/f['name']
        if src.resolve()!=src:raise ValueError('目录或文件路径异常')
        dest=temp/src.name
        shutil.copyfile(src,dest)
        if digest(dest)!=f['sha256']:raise ValueError('文件在归档期间变化')
    temp.rename(d/'archive')
    b.save(d/'receipt.json',r)
    return dict(task=task,state='operator_reviewed',receipt=str(d/'receipt.json'),native_verified=False)
