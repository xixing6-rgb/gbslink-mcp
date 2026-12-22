"""Native output discovery and format validation for a named Swell case copy."""
from __future__ import annotations
import csv, hashlib, re, subprocess, sys, time, uuid, zipfile, struct
from pathlib import Path
import bridge as b
import handoff as h
import native_params as n
ROOT=b.BASE/'studies'; MAX_BYTES=250_000_000
KINDS={'office':{'.doc','.docx','.xls','.xlsx'},'pdf':{'.pdf'},'cad':{'.dwg','.dxf'},'image':{'.png','.jpg','.jpeg','.bmp','.wmf','.svg'},'data':{'.csv','.txt','.dat','.res','.db','.db3','.yyfx'}}
ALL_EXTS=set().union(*KINDS.values())
def kind_for(path):
    ext=path.suffix.lower();return next((k for k,e in KINDS.items() if ext in e),'other')
def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()
def _zip_check(path):
    with zipfile.ZipFile(path) as z:
        if z.testzip() is not None:raise ValueError('压缩包校验失败')
        names=set(z.namelist())
        if '[Content_Types].xml' not in names:raise ValueError('Office 内容类型缺失')
        if any(x.lower().endswith('vbaproject.bin') for x in names):raise ValueError('含宏的 Office 文稿不自动验收')
        return {'entries':len(names)}
def validate_file(path,module=''):
    path=Path(path)
    if not path.is_file() or path.resolve()!=path:raise ValueError('文件路径异常')
    size=path.stat().st_size
    if not 0<size<=MAX_BYTES:raise ValueError('文件为空或超过 250 MB')
    ext=path.suffix.lower();kind=kind_for(path);raw=path.read_bytes();head=raw[:24];meta={}
    if ext in {'.docx','.xlsx'}:
        meta=_zip_check(path)
        try:
            import native_report
            office=native_report.verify(path,module);office.pop('path',None);office.pop('sha256',None);office.pop('bytes',None);meta.update(office);meta['office_verified']=True
        except Exception as exc:meta.update(office_verified=False,office_reason=str(exc)[:160])
    elif ext in {'.doc','.xls'}:
        if not head.startswith(b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1'):raise ValueError('OLE Office 文件头异常')
    elif ext=='.pdf':
        if not head.startswith(b'%PDF-') or b'%%EOF' not in raw[-4096:]:raise ValueError('PDF 文件头或结束标记异常')
    elif ext=='.dwg':
        if not head.startswith(b'AC10'):raise ValueError('DWG 文件头异常')
        meta['version']=head[:6].decode('ascii','replace')
    elif ext=='.dxf':
        if b'SECTION' not in raw[:512].upper():raise ValueError('DXF 未找到 SECTION')
    elif ext=='.png':
        if not head.startswith(b'\x89PNG\r\n\x1a\n'):raise ValueError('PNG 文件头异常')
        meta['width'],meta['height']=struct.unpack('>II',raw[16:24])
    elif ext in {'.jpg','.jpeg'}:
        if not head.startswith(b'\xff\xd8'):raise ValueError('JPEG 文件头异常')
    elif ext=='.bmp':
        if not head.startswith(b'BM'):raise ValueError('BMP 文件头异常')
    elif ext=='.wmf':
        if head[:4] not in (b'\xd7\xcd\xc6\x9a',b'\x01\x00\x00\x00'):raise ValueError('WMF 文件头异常')
    elif ext=='.svg':
        if b'<svg' not in raw[:4096].lower():raise ValueError('SVG 根元素缺失')
    elif ext in {'.csv','.txt','.dat','.res','.yyfx'}:
        if ext in {'.csv','.txt'}:
            text=raw.decode('utf-8-sig','replace')
            if '\x00' in text[:4096]:raise ValueError('文本文件含有异常 NUL')
            meta['lines']=text.count('\n')+(1 if text else 0)
            if ext=='.csv':meta['columns']=max((len(x) for x in csv.reader(text.splitlines())),default=0)
    elif ext in {'.db','.db3'}:meta['sqlite']=head.startswith(b'SQLite format 3\x00')
    else:raise ValueError('不支持的成果格式')
    return dict(name=path.name,path=str(path),kind=kind,extension=ext,bytes=size,sha256=digest(path),valid=True,**meta)
def _files(module,drawing,since=0,kinds='all'):
    m=b.module(module);dwg=h.case_path(m,drawing);wanted=ALL_EXTS if kinds=='all' else KINDS[kinds];result=[]
    for p in sorted(dwg.parent.rglob('*')):
        if not p.is_file() or any(part.startswith('~') for part in p.relative_to(dwg.parent).parts) or p.suffix.lower() not in wanted:continue
        try:item=validate_file(p,m)
        except Exception as exc:item=dict(name=p.name,path=str(p),kind=kind_for(p),extension=p.suffix.lower(),bytes=p.stat().st_size,valid=False,reason=str(exc)[:180],sha256=digest(p))
        item['fresh']=p.stat().st_mtime>=since;result.append(item)
    return result
def start(module,drawing,kinds='all',command='',execute=False,timeout_s=300):
    m=b.module(module)
    if kinds!='all' and kinds not in KINDS:raise ValueError('成果类型应为 office、pdf、cad、image、data 或 all')
    path=h.case_path(m,drawing)
    if command and command not in b.CAT[m]['actions']:raise ValueError('命令不在该模块白名单')
    preview=dict(module=m,drawing=str(path),command=command,kinds=kinds,expected_extensions=sorted(KINDS[kinds] if kinds!='all' else ALL_EXTS),state='preview',native_verified=False)
    if not execute:
        preview['existing']=_files(m,drawing,kinds=kinds)
        preview['existing_count']=len(preview['existing'])
        return preview
    if not command:raise ValueError('执行扫描需要填写已确认的菜单命令')
    if len(n.hosts(m))!=1:raise ValueError('需要唯一的对应斯维尔进程')
    if not path.is_file():raise ValueError('测试副本不存在')
    before={x['path']:x['sha256'] for x in _files(m,drawing,kinds=kinds)};out=ROOT/uuid.uuid4().hex;out.mkdir(parents=True)
    record=dict(**preview,run=out.name,state='queued',time=time.time(),drawing_sha256=h.digest(path),before=before,timeout_s=max(10,min(timeout_s,1800)))
    b.save(out/'artifacts.json',record)
    subprocess.Popen([sys.executable,'-X','utf8',str(Path(__file__).resolve()),'run',out.name],cwd=b.BASE,creationflags=subprocess.CREATE_NO_WINDOW,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    return record
def export_pdf(module: str, drawing: str, execute: bool = False) -> dict:
    m=b.module(module); path=h.case_path(m,drawing)
    docs=[]
    for p in path.parent.rglob('*.docx'):
        if p.name.startswith('~$'):continue
        try:
            import native_report
            native_report.verify(p,m);docs.append(p)
        except Exception:continue
    preview=dict(module=m,drawing=str(path),state='preview',candidates=[str(x) for x in docs],native_verified=False)
    if not execute:return preview
    if len(docs)!=1:raise ValueError('需要唯一的已核验原生 Word 报告')
    src=docs[0];dest=src.with_suffix('.pdf')
    import win32com.client as win
    app=win.DispatchEx('kwps.Application');app.Visible=False
    try:
        doc=app.Documents.Open(str(src.resolve()),ReadOnly=True,AddToRecentFiles=False)
        try:doc.ExportAsFixedFormat(str(dest.resolve()),17)
        except Exception:doc.SaveAs(str(dest.resolve()),17)
        doc.Close(False)
    finally:app.Quit()
    item=validate_file(dest,m)
    return dict(module=m,drawing=str(path),state='exported',source=str(src),report=item,native_verified=True)

def status(run):
    p=ROOT/b.valid(run)
    if p.resolve()!=p or not (p/'artifacts.json').is_file():raise ValueError('成果任务不存在')
    return b.read(p/'artifacts.json')
def _run(run):
    p=ROOT/b.valid(run);rec=status(run);m=rec['module']
    try:
        doc=n.document(m,rec['drawing'])
        if doc.GetVariable('CMDACTIVE'):raise ValueError('CAD 正忙，保留现场')
        doc.SendCommand(rec['command']+'\n');started=time.monotonic();rec['state']='dispatched';b.save(p/'artifacts.json',rec)
        while time.monotonic()-started<rec['timeout_s']:
            time.sleep(1)
            if not doc.GetVariable('CMDACTIVE'):
                files=_files(m,rec['drawing'],rec['time'],rec['kinds']);changed=[x for x in files if x.get('fresh') and x['valid'] and rec['before'].get(x['path'])!=x['sha256']]
                rec.update(state='exported' if changed else 'no_new_artifact',files=files,changed=changed,native_verified=bool(changed),ended=time.time());b.save(p/'artifacts.json',rec);return
        rec.update(state='blocked',reason='命令未结束或等待原生窗口输入，未自动重发')
    except Exception as exc:rec.update(state='blocked',reason=str(exc)[:220])
    b.save(p/'artifacts.json',rec)
if __name__=='__main__' and len(sys.argv)==3 and sys.argv[1]=='run':_run(sys.argv[2])
