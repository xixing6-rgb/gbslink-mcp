"""Run a fixed OEM report action on one test drawing, retaining the vendor's original output."""
import ctypes as ct
import re
import subprocess
import sys
import time
import uuid
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET
import native_params as n
from suite_profiles import REPORTS

b,h=n.b,n.h
MARKERS={
 "BECS":("建筑节能设计报告书",),"TERA":("住区热环境设计报告书",),
 "BESI":("建筑能效测评报告书","建筑能耗计算书"),"CEEB":("碳排放计算专篇","建筑碳排放"),
 "ITES":("室内舒适温度达标比例报告","自然室温","室内热环境"),"SEDU":("场地噪声","室外噪声"),"BECH":("负荷",),
 "PHES":("超低能耗","近零能耗"),"BPV":("光伏发电","光伏分析"),"SPON":("海绵城市",),
 "VENT":("室外通风","室外风环境"),"SUN":("日照分析",),"DALI":("采光分析","天然采光"),
}
def verify(file,module):
    """Require readable Office XML and module-specific text, never a success message."""
    file=Path(file)
    table=file.suffix.lower()=='.xlsx'
    if file.suffix.lower() not in ('.docx','.xlsx') or table!=(module=='BECH'):
        raise ValueError('文件类型与模块不符')
    with zipfile.ZipFile(file) as z:
        if sum(i.file_size for i in z.infolist())>250_000_000 or any(i.lower().endswith('vbaproject.bin') for i in z.namelist()):
            raise ValueError('文件过大或包含宏')
        if z.testzip() or '[Content_Types].xml' not in z.namelist():raise ValueError('文档损坏')
        files=['word/document.xml']
        if table:
            files=[i for i in z.namelist() if re.fullmatch(r'xl/worksheets/sheet\d+\.xml',i)]
            if not files or 'xl/workbook.xml' not in z.namelist():raise ValueError('缺少工作表')
            files+=['xl/workbook.xml']
            if 'xl/sharedStrings.xml' in z.namelist():files.append('xl/sharedStrings.xml')
        words=[]
        images=sum(i.startswith('word/media/') for i in z.namelist())
        for name in files:
            raw=z.read(name)
            if b'<!DOCTYPE' in raw: raise ValueError('文档声明异常')
            root=ET.fromstring(raw)
            words.extend(y.text or '' for y in root.iter() if y.tag.split('}')[-1] in ('t','v'))
            if table:words.extend(y.attrib.get('name','') for y in root.iter() if y.tag.endswith('}sheet'))
        text=re.sub(r'\s+','',''.join(words))
        marker=next((k for k in MARKERS[module] if k in text),None)
        if not marker or len(text)<100:raise ValueError('没有找到足够正文或模块标题')
        return dict(path=str(file),sha256=h.digest(file),bytes=file.stat().st_size,characters=len(text),images=images,marker=marker)

def office():
    import pythoncom as c,win32com.client as win
    rot=c.GetRunningObjectTable()
    ctx=c.CreateBindCtx(0)
    docs={}
    for obj in rot:
        try:
            key=obj.GetDisplayName(ctx,None)
            if not re.fullmatch(r'(?:文字文稿|文档|Document|工作簿|Book)\d+',key):continue
            doc=win.Dispatch(rot.GetObject(obj).QueryInterface(c.IID_IDispatch))
            if not doc.Path and doc.Name==key:
                docs.setdefault(key,[]).append(doc)
        except (AttributeError,c.com_error):continue
    return docs

def capture(module,prior,out):
    # Only unsaved native documents created during this operation. Do not touch existing files.
    found=[]
    for name,docs in office().items():
        if name in prior or len(docs)!=1:continue
        doc=docs[0]
        if module=='BECH':
            if not name.startswith(('工作簿','Book')):continue
            title=''.join(str(sheet.Name) for sheet in doc.Worksheets)
        else:
            if name.startswith(('工作簿','Book')):continue
            title=doc.Range(0,min(900,doc.Content.End-1)).Text
        if any(k in re.sub(r'\s+','',title) for k in MARKERS[module]):found.append(doc)
    if len(found)!=1:return
    doc=found[0]
    table=module=='BECH'
    dest=out/(module+('.xlsx' if table else '.docx'))
    if dest.exists() or doc.Path:raise ValueError('文稿状态改变')
    if table:doc.SaveCopyAs(str(dest))
    else:doc.SaveAs2(str(dest),12)
    return verify(dest,module)

def form(m,path):
    import win32gui as g,win32process
    pid,=n.hosts(m)
    forms=[]
    def check(w,_):
        if not g.IsWindowVisible(w) or not g.IsWindowEnabled(w) or g.GetClassName(w)!='#32770':return
        if win32process.GetWindowThreadProcessId(w)[1]!=pid:return
        parent=g.GetAncestor(w,3)
        if not parent or (g.IsWindowEnabled(parent) and not (m=="PHES" and g.GetWindowText(w)=="能耗结果")) or win32process.GetWindowThreadProcessId(parent)[1]!=pid:return
        if not re.search(r'\['+re.escape(str(path))+r'\*?\]$',g.GetWindowText(parent),re.I):return
        forms.append((w,g.GetWindowText(w)))
    g.EnumWindows(check,None)
    return forms[0] if len(forms)==1 else (None,None)


def step(m,path,seen):
    import win32gui as g
    w,title=form(m,path)
    if not w or w in seen:return
    def control(i,kind):
        c=g.GetDlgItem(w,i)
        if not c or not g.IsWindowVisible(c) or not g.IsWindowEnabled(c) or g.GetClassName(c)!=kind:raise ValueError('控件不匹配')
        return c
    def button(i,label,selected=False):
        c=control(i,'Button')
        if n.read_text(c)!=label or selected and n.api(c,240)!=1:raise ValueError('报告选项与已验证布局不符')
        return c
    def choose(i,label):
        c=control(i,'ListBox')
        if g.GetWindowLong(c,-16)&0x30 or n.api(c,392)!=0 or n.api(c,394,0)>120:raise ValueError('请核对模板或评价标准')
        buf=ct.create_unicode_buffer(128)
        n.api(c,393,0,ct.addressof(buf))
        if buf.value!=label:raise ValueError('模板或评价标准不符')
    ident,caption=1,'确定'
    if m=='TERA' and title=='选择报告书':
        button(2032,'规定性设计',True)
        button(2034,'自动截取场地平面图、鸟瞰图',True)
    elif m=='BESI' and title=='能耗报告':
        button(230,'能耗计算书(&N)',True)
        caption='确 定 (&O)'
    elif m=='CEEB' and title=='选择模版':
        choose(1014,'碳排放计算专篇')
    elif m=='PHES' and title=='能耗结果':
        ident,caption=382,'报告书'
    elif m=='PHES' and title=='选择报告书':
        button(248,'报告书',True)
    elif m=='PHES' and title=='ZWCAD' and n.read_text(control(65535,'Static'))=='未进行过【负荷计算】，是否现在计算负荷？':
        ident,caption=6,'是(&Y)'
    elif m=='ITES' and title=='自然室温计算设置':
        if n.read_text(control(2032,'ComboBox'))!='整个图形':raise ValueError('非整图模式')
        button(2029,'计算完成后输出报告书',True)
        caption='确定(&O)'
    elif m=='ITES' and title=='标准选择':
        choose(1454,'《绿色建筑评价标准》2024')
    elif m=='SEDU' and re.fullmatch(r'场地噪声报告书-统计结论:.{1,28}',title):
        note=g.GetDlgItem(w,344)
        if note and g.IsWindowVisible(note) and '未准备好' in n.read_text(note):
            raise ValueError('缺少噪声彩图，请先完成计算及彩图分析')
        caption='输出报告书'
    else:return
    c=button(ident,caption)
    if form(m,path)!=(w,title):raise ValueError('窗口已改变')
    g.PostMessage(w,n.WM_COMMAND,ident,c)
    seen.add(w)
    return title+' / '+caption

def config(m,calculate):
    if m not in REPORTS:raise ValueError('模块错误')
    if calculate and m not in ('ITES','PHES'):raise ValueError('仅 ITES、PHES 有联合计算入口')
    if m=='PHES' and not calculate:raise ValueError('PHES 需显式允许随报告计算负荷和能耗')
    cmd={'PHES':'LJ_P_NHFX','ITES':'LJ_V_ZRSW'}.get(m) if calculate else REPORTS[m]
    if cmd not in b.CAT[m]['actions']:raise ValueError('当前版本没有该菜单')
    return cmd

def fresh(path,mod):
    return {str(p):p.stat().st_size for p in path.parent.rglob('*.xlsx' if mod=='BECH' else '*.docx') if p.is_file() and not p.name.startswith('~') and p.resolve()==p}

def run_work(out,r):
    m=r['module']
    path=h.case_path(m,r['drawing'])
    prior=office()
    old=fresh(path,m)
    r.update(state='dispatching',steps=[])
    save=lambda:b.save(out/'report.json',r)
    save()
    seen=set()
    with subprocess.Popen([sys.executable,'-X','utf8',str(Path(__file__).resolve()),'dispatch',m,str(path),str(int(r['calculate']))],cwd=b.BASE,creationflags=subprocess.CREATE_NO_WINDOW,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL) as worker:
        try:
            until=time.monotonic()+(1200 if r['calculate'] else 480)
            ended=None
            while time.monotonic()<until:
                time.sleep(.7)
                if worker.poll() not in (None,0):raise ValueError('原生命令派发失败或当前图纸忙')
                if worker.poll() is None or m=='PHES' and not any('选择报告书' in x for x in r['steps']):
                    action=step(m,path,seen)
                    if action:
                        r['steps'].append(action)
                        r.update(state='working')
                        save()
                    continue
                if ended is None:
                    ended=time.monotonic()
                    r.update(state='waiting_document')
                    save()
                if time.monotonic()-ended<2:continue
                new=fresh(path,m).keys()-old.keys()
                evidence=None
                if len(new)==1:
                    src=Path(next(iter(new)))
                    try:verify(src,m)
                    except (OSError,zipfile.BadZipFile,ValueError):continue
                    import shutil
                    dest=out/(m+src.suffix.lower())
                    shutil.copyfile(src,dest)
                    evidence=verify(dest,m)
                elif not new:
                    evidence=capture(m,prior,out)
                if evidence:
                    r.update(state='exported',report=evidence,export_verified=True)
                    save()
                    return
                if time.monotonic()-ended>35:break
            raise ValueError('未确认唯一新报告，保留现场，不自动重发')
        finally:
            if worker.poll() is None:worker.terminate()

def read(run):
    out=n.ROOT/b.valid(run)
    if out.resolve()!=out:raise ValueError('任务路径异常')
    return b.read(out/'report.json')

def start(module,drawing,execute=False,calculate=False):
    m=b.module(module)
    path=h.case_path(m,drawing)
    r=dict(module=m,drawing=str(path),command=config(m,calculate),calculate=calculate,state='preview',export_verified=False,simulation_verified=False)
    if not execute:return r
    out=n.ROOT/uuid.uuid4().hex
    out.mkdir(parents=True)
    r.update(run=out.name,state='queued',time=time.time(),drawing_sha256=h.digest(path))
    b.save(out/'report.json',r)
    subprocess.Popen([sys.executable,'-X','utf8',str(Path(__file__).resolve()),'run',out.name],cwd=b.BASE,creationflags=subprocess.CREATE_NO_WINDOW,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    return r

if __name__=='__main__':
    import msvcrt
    if sys.argv[1]=='dispatch':
        _,_,module,drawing,calculate=sys.argv
        path=h.case_path(module,drawing)
        doc=n.document(module,path)
        if doc.GetVariable('CMDACTIVE'):sys.exit(2)
        doc.SendCommand(config(module,calculate=='1')+'\n')
    elif sys.argv[1]=='run':
        run=b.valid(sys.argv[2])
        out=n.ROOT/run
        r=read(run)
        if r['state']!='queued':sys.exit(2)
        with (n.ROOT/'cad.lock').open('a+b') as f:
            try:
                f.seek(0)
                msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
                if read(run)['state']!='queued':sys.exit(2)
            except OSError:
                b.save(out/'report.json',dict(r,state='busy',reason='已有 CAD 任务'))
                sys.exit(2)
            try:
                if h.digest(h.case_path(r['module'],r['drawing']))!=r['drawing_sha256']:raise ValueError('图纸已变更')
                run_work(out,r)
            except Exception as e:
                b.save(out/'report.json',dict(r,state='blocked',reason=str(e)[:200]))
