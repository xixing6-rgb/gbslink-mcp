"""Compile the actual C# source against a local event stub. No installed CAD instance is contacted."""
import os,json,sys,tempfile,subprocess
from pathlib import Path
base=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(base))
import bridge as b
if not (base/'native/Catalog.cs').is_file():raise SystemExit('Run 01-setup.cmd first.')
active={m:v for m,v in b.CAT.items() if v['installed'] and v['actions']}
if not active:raise SystemExit('No local modules available for this mock test.')
with tempfile.TemporaryDirectory(dir=base/'tests') as t:
 root=Path(t)
 b.BUS=root/'exchange'
 b.CASES=root/'cases'
 (root/'native').mkdir()
 exe=root/'native/FakeCAD.exe'
 csc=Path(os.environ['SYSTEMROOT'])/'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
 subprocess.run([str(csc),'/nologo','/codepage:65001','/out:'+str(exe),str(base/'native/Link.cs'),str(base/'native/Catalog.cs'),str(base/'tests/FakeCad.cs')],check=True)
 proc=subprocess.Popen([str(exe)],cwd=root,stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True)
 def tick(line):
  proc.stdin.write(line+'\n');proc.stdin.flush()
  assert proc.stdout.readline().strip()=='ok'
 results={}
 try:
  for m,entry in active.items():
   tick('bind '+m)
   sid=next(s['id'] for s in b.sessions() if s['state']=='ready' and s['module']==m)
   actions=entry['actions']
   reports=[]
   for cmd in ['PING',*actions]:
    assert b.submit(sid,cmd)['preview'] and not (b.BUS/(sid+'.req')).exists()
    jid=b.submit(sid,cmd,True)['job']
    assert b.status(jid)['state']=='queued'
    tick('ok')
    tick('idle')
    record=b.status(jid)
    assert record['state']==('pong' if cmd=='PING' else 'command_ended'),record
    if cmd!='PING':
     assert [r['state'] for r in record['history']]==['queued','dispatched','started','command_ended']
     reports.append(cmd)
   if m=='SUN':
    jid=b.submit(sid,'GBSSUNCSV',True)['job']
    tick('ok')
    tick('idle')
    assert b.status(jid)['state']=='command_ended'
   else:
    try:b.submit(sid,'GBSSUNCSV',True)
    except ValueError:pass
    else:raise AssertionError('SUN export must be restricted to SUN')
   for test,expected in [('cancel','cancelled'),('fail','failed'),('unknown','unknown_command')]:
    jid=b.submit(sid,next(iter(actions)),True)['job']
    tick(test)
    tick('idle')
    assert b.status(jid)['state']==expected
   try:b.submit(sid,'UNLISTED',True)
   except ValueError:pass
   else:raise AssertionError('Unexpected action accepted')
   bad='1'*30+format(len(results),'02x')
   (b.BUS/(sid+'.req')).write_text(m+'\t'+bad+'\tUNLISTED')
   tick('ok')
   assert (b.BUS/(bad+'.ack')).read_text().startswith('rejected')
   results[m]=reports
  assert sum(map(len,results.values()))==sum(len(v['actions']) for v in active.values())
  print('Mock host only:',len(results),'modules',sum(map(len,results.values())),'menu routes checked')
  (base/'tests/verified_contract.json').write_text(json.dumps({'mode':'MOCK CAD - no native command executed','routes':results,'events':['pong','command_ended','cancelled','failed','unknown_command','rejected']},indent=2))
 finally:
  proc.stdin.close();proc.wait(timeout=10)


