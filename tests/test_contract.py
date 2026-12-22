"""Compile the actual C# source against a local event stub. No installed CAD instance is contacted."""
import os,json,sys,tempfile,subprocess,unittest
from unittest.mock import patch
from pathlib import Path
base=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(base))
import bridge as b
active={m:v for m,v in b.CAT.items() if v['installed'] and v['actions']}
supported=(os.name=='nt' and (base/'native/Catalog.cs').is_file() and bool(active))
class Contract(unittest.TestCase):
 @unittest.skipUnless(supported,'Requires a local Windows menu catalog and the .NET compiler')
 def test_contract(self):
  subprocess.run([sys.executable,'-X','utf8',__file__],cwd=base,check=True,timeout=180)
if __name__=='__main__' and not supported:
 raise SystemExit('Generate the local Windows menu catalog before running this optional mock test.')
if __name__=='__main__':
 tdir=tempfile.TemporaryDirectory(dir=base/'tests')
 t=tdir.name
 root=Path(t)
 b.BUS=root/'exchange'
 b.CASES=root/'cases'
 (root/'native').mkdir()
 exe=root/'native/FakeCAD.exe'
 csc=Path(os.environ['SYSTEMROOT'])/'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
 subprocess.run([str(csc),'/nologo','/codepage:65001','/out:'+str(exe),str(base/'native/Link.cs'),str(base/'native/Catalog.cs'),str(base/'tests/FakeCad.cs')],check=True)
 proc=subprocess.Popen([str(exe)],cwd=root,stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True)
 # Simulate the inventory only. The actual process start-time check stays active.
 import cad_runtime
 inventory=patch.object(cad_runtime,'host_ids',return_value={m:[proc.pid] for m in active})
 inventory.start()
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
   for code in b.CAD_EXPORTS:
    jid=b.submit(sid,code,True)['job']
    tick('ok')
    tick('idle')
    # The fake host simulates CAD events only. A command without a real
    # database rewrite, content hash and reader receipt must never count.
    assert b.status(jid)['state']=='export_unconfirmed'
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
  inventory.stop()
  proc.stdin.close()
  proc.wait(timeout=10)
  proc.stdout.close()
  tdir.cleanup()


