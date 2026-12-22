"""Synthetic data in a private directory. No native application or result claims."""
import datetime
import hashlib
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import boards
import bridge as b
import sungrid

class Boards(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home=Path(tmp.name).resolve()
        p=patch.multiple(b,BASE=home,BUS=home/'exchange',JOBS=home/'jobs',CASES=home/'cases',
                         CAT={**b.CAT,'SUN':{'actions':{'LJ_RZ_QYFX':'区域分析'}}})
        p.start()
        self.addCleanup(p.stop)
        for f in [b.BUS,b.JOBS,b.CASES/'SUN',home/'models']:f.mkdir(parents=True)
        self.jid='1'*32
        self.dwg=b.CASES/'SUN'/'样例.dwg'
        self.dwg.write_bytes(b'fixture')
        self.meta=dict(module='SUN',code='LJ_RZ_QYFX',dwg=str(self.dwg),submitted=time.time()-2,before=b.files(self.dwg.parent))
        b.save(b.BUS/(self.jid+'.json'),self.meta)
        self.ack=b.BUS/(self.jid+'.ack')
        self.stamp=datetime.datetime.now(datetime.timezone.utc).isoformat()
        self.ack.write_text('command_ended\tLJ_RZ_QYFX\t'+self.stamp)
        self.csv=self.dwg.with_suffix('.sun-'+'a'*32+'.csv')
        self.csv.write_text('handle,x_mm,y_mm,z_mm,label,aci\n1,0,0,0,1+,2\n2,1000,0,0,3,4\n')

    def test_rules(self):
        data=boards.rules()['items']
        self.assertEqual([int(i['编号']) for i in data],list(range(1,37)))
        self.assertEqual(len(set(i['专题'] for i in data)),12)
        self.assertTrue(all(i['取数'] and i['核对'] and i['绘制'] and i['来源'] for i in data))
        self.assertEqual(boards.rules('VENT')['count'],6)
        self.assertEqual(boards.rules('sun',13,'日照')['count'],1)
        self.assertRaises(ValueError,boards.rules,'BAD')

    def test_receipts(self):
        self.assertFalse(boards.artifacts(self.jid)['native_verified'])
        self.assertEqual(len(boards.artifacts(self.jid)['files']),1)
        self.ack.write_text('command_ended\tLJ_RZ_QYFX\t2000-01-01T00:00:00Z')
        self.assertEqual(boards.artifacts(self.jid)['state'],'invalid_receipt')
        self.ack.write_text('command_ended\tLJ_OTHER\t'+self.stamp)
        self.assertEqual(boards.artifacts(self.jid)['state'],'invalid_receipt')
        self.assertFalse(boards.artifacts(self.jid)['files'])
        self.ack.write_text('cancelled')
        self.assertFalse(boards.artifacts(self.jid)['files'])
        self.meta['code']='PING'
        b.save(b.BUS/(self.jid+'.json'),self.meta)
        self.assertRaises(ValueError,boards.artifacts,self.jid)
        self.assertRaises(ValueError,boards.artifacts,'../abc')

    def test_labels(self):
        digest=hashlib.sha256(self.csv.read_bytes()).hexdigest()
        a=boards.sun_labels(self.jid,digest,'<test>','example')
        self.assertEqual(a['labels'],{'1+':1,'3':1})
        self.assertIn('&lt;test&gt;',Path(a['path']).read_text(encoding='utf8'))
        self.csv.write_text('changed')
        self.assertRaises(ValueError,boards.sun_labels,self.jid,digest,'test','scenario')

    def test_native_grid_requires_an_explicit_group_for_overlaps(self):
        with self.csv.open("a",encoding="utf8") as f:
            f.write("3,0,0,0,2+,5\n4,1000,0,0,2+,5\n")
        digest=hashlib.sha256(self.csv.read_bytes()).hexdigest()
        with self.assertRaisesRegex(ValueError,"group"):
            boards.sun_labels(self.jid,digest,'test','example')
        record=boards.sun_labels(self.jid,digest,'test','example',1000,2)
        self.assertEqual(record["labels"],{"2+":2})
        self.assertEqual(record["selected_group"],2)
        self.assertEqual(record["first_handle"],"3")
        self.assertIn("导出组 2",Path(record["path"]).read_text(encoding="utf8"))

    def test_native_board_rejects_a_grid_that_collapses_two_points(self):
        with self.csv.open("a",encoding="utf8") as f:
            f.write("3,1001,0,0,2+,5\n")
        digest=hashlib.sha256(self.csv.read_bytes()).hexdigest()
        with self.assertRaisesRegex(ValueError,"同一格"):
            boards.sun_labels(self.jid,digest,'test','example',1000)

    def test_case_only(self):
        self.meta['dwg']=str(b.BASE/'outside.dwg')
        b.save(b.BUS/(self.jid+'.json'),self.meta)
        self.assertRaises(ValueError,boards.artifacts,self.jid)
        self.assertRaises(ValueError,sungrid.submit,'../fixture.json',36)

    def test_preview(self):
        tri=[[0,0,0],[1,0,0],[1,1,0]]
        model=b.BASE/'models'/'a.json'
        b.save(model,dict(points=tri,base=[tri],canopy=[tri]))
        self.assertTrue(sungrid.submit(model.name,36)['preview'])
        self.assertFalse(list(b.JOBS.iterdir()))
        b.save(model,dict(points=[[float('nan'),0,0]],base=[tri],canopy=[tri]))
        self.assertRaises(ValueError,sungrid.submit,model.name,36)

    def test_reject_offline_and_old(self):
        new=b.JOBS/self.jid
        new.mkdir()
        b.save(new/'state.json',dict(state='done'))
        self.assertRaises(ValueError,boards.artifacts,self.jid)
        self.meta['before']=b.files(self.dwg.parent)
        b.save(b.BUS/(self.jid+'.json'),self.meta)
        (new/'state.json').unlink()
        self.assertEqual(boards.artifacts(self.jid)['files'],[])

if __name__=='__main__':unittest.main()
