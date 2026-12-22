"""Local fixtures only. No real DWG, COM, solver, external file or login."""
import sys
import os
import time
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import bridge as b
import flows
import handoff as h
import figures


class Workflow(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root=Path(temp.name).resolve()
        for p in [patch.multiple(b,BASE=root,CASES=root/'cases',BUS=root/'bus',JOBS=root/'jobs',
                                CAT={'SUN':dict(installed=True,name='测试',actions={'LJ_RZ_QYFX':'区域'})}),
                  patch.object(h,'ROOT',root/'manual'),patch.object(flows,'ROOT',root/'studies')]:
            p.start()
            self.addCleanup(p.stop)
        self.dwg=b.CASES/'SUN/示例.dwg'
        self.dwg.parent.mkdir(parents=True)
        self.dwg.write_bytes(b'fixture')
        b.BUS.mkdir()
        self.d=flows.location('a'*32)
        self.d.mkdir(parents=True)
        self.plan=flows.native_plan('SUN',self.dwg.name,['LJ_RZ_QYFX','GBSSUNCSV'],'测试',{})['plan']
        self.a=dict(jobs=[],mode='cad',run=self.d.name,native_verified=False)
        b.save(self.d/'plan.json',self.plan)
        flows.update(self.d,self.a,'queued')

    def test_preview_and_scope(self):
        self.assertFalse(list(b.BUS.iterdir()))
        for cmd in ['LJ_V_GCSZ','SHELL','PING','LJ_RZ_QYFX\nother']:
            self.assertRaises(ValueError,flows.native_plan,'SUN',self.dwg.name,[cmd],'demo',{})
        self.assertRaises(ValueError,h.case_path,'SUN','../示例.dwg')
        self.assertRaises(ValueError,h.create,'SUN','demo',self.dwg.name,{'场址与真北':'密码'})

    def test_sequence_capture_and_table(self):
        sid='b'*32
        (b.BUS/(sid+'.session')).write_text('SUN\t'+str(self.dwg)+'\tready\t\tnow\t12\t34',encoding='utf8')
        sent=[]
        def ack(jid):
            meta=b.read(b.BUS/(jid+'.json'))
            (b.BUS/(sid+'.req')).unlink()
            cmd=meta['code']
            sent.append(cmd)
            if cmd=='GBSSUNCSV':
                self.dwg.with_suffix('.sun-'+'f'*32+'.csv').write_text(
                    'handle,x_mm,y_mm,z_mm,label,aci\n1,0,0,0,1+,7\n2,1000,0,0,2,4\n')
            return dict(state='pong' if cmd=='PING' else 'command_ended')
        with patch.object(b,'status',side_effect=ack),patch.object(time,'sleep'),patch.object(b,'_binding_matches',return_value=True):
            flows.native(self.d,self.a,self.plan)
        self.assertEqual(sent,['PING','LJ_RZ_QYFX','GBSSUNCSV'])
        self.assertEqual(self.a['state'],'files_captured')
        self.assertEqual(self.a['files'][0]['charts']['counts'],{'1+':1,'2':1})
        import delivery
        target=self.a['files'][0]['charts']['export_id']
        self.assertEqual(delivery.create([target])['counts']['modules'],1)
        args=[self.d.name,0,'aci','index','测试阈值','>=',5]
        self.assertEqual(figures.report(*args)['matched'],1)
        Path(self.a['files'][0]['file']).write_text('changed')
        self.assertRaises(ValueError,figures.report,*args)

    def test_missing_plot_library_keeps_the_captured_source(self):
        b.save(self.d/'before.json', b.files(self.dwg.parent))
        src = self.dwg.with_suffix('.sun-'+'c'*32+'.csv')
        src.write_text('handle,x_mm,y_mm,z_mm,label,aci\n1,0,0,0,1+,7\n')
        with patch.dict(sys.modules, {'figures': None}), patch.object(time,'sleep'):
            self.assertTrue(flows.collect(self.d, self.a, self.plan))
        self.assertEqual(self.a['state'],'files_captured')
        file = self.a['files'][0]
        self.assertIn('chart_error', file)
        self.assertEqual(Path(file['file']).read_bytes(),src.read_bytes())
        self.assertEqual(file['sha256'], h.digest(src))

    def test_failure_and_stop(self):
        with patch.object(flows,'attach',return_value={'id':'x'}),patch.object(b,'submit',return_value={'job':'test'}) as send,patch.object(b,'status',return_value={'state':'failed'}):
            flows.native(self.d,self.a,self.plan)
            self.assertEqual(self.a['state'],'command_blocked')
            (self.d/'stop').touch()
            flows.native(self.d,self.a,self.plan)
            self.assertEqual(self.a['state'],'stopped')
            self.assertEqual(send.call_count,1)

    def test_manual(self):
        t=h.create('SUN','test',self.dwg.name,{'场址与真北':'北'})
        task=t['task']
        report=Path(t['return_to'])/'test.csv'
        report.write_text('a,b\n1,2\n')
        os.utime(report,(1,1))
        self.assertEqual(h.status(task)['state'],'awaiting_operator')
        report.write_text('a,b\n1,2\n')
        actual={k:'测试值' for k in t['plan']['required']}
        args=[task,actual,report.name,'时数','h',2,3,'A1',True]
        self.assertRaises(ValueError,h.receive,*args)
        args[6]=2
        self.assertRaises(ValueError,h.receive,*args)
        h.receive(*args,deviation='现场更正')
        self.assertEqual(h.status(task)['state'],'operator_reviewed')
        self.assertRaises(ValueError,h.receive,*args)
        report.write_text('edited')
        self.assertEqual(h.status(task)['state'],'evidence_changed')


if __name__=='__main__':unittest.main()
