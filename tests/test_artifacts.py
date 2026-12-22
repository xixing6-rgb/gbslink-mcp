import sys,tempfile,unittest,zipfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import artifact_tools as a
class ArtifactTests(unittest.TestCase):
 def make(self,suffix,data):
  d=tempfile.mkdtemp();p=Path(d)/('x'+suffix);p.write_bytes(data);return p
 def test_formats(self):
  cases=[('.pdf',b'%PDF-1.7\nbody\n%%EOF'),('.dwg',b'AC1032'+b'\0'*40),('.png',b'\x89PNG\r\n\x1a\n'+b'\0'*8+(1).to_bytes(4,'big')+(1).to_bytes(4,'big')),('.bmp',b'BM'+b'\0'*30),('.csv','a,b\n1,2\n'.encode()),('.dat',b'\x01\x02')]
  for ext,data in cases:
   with self.subTest(ext=ext):self.assertTrue(a.validate_file(self.make(ext,data))['valid'])
 def test_xlsx_container(self):
  d=tempfile.mkdtemp();p=Path(d)/'x.xlsx'
  with zipfile.ZipFile(p,'w') as z:z.writestr('[Content_Types].xml','<Types/>');z.writestr('xl/workbook.xml','<workbook/>')
  x=a.validate_file(p,'BECH');self.assertTrue(x['valid']);self.assertEqual(x['office_verified'],False)
 def test_rejects_bad_pdf_and_path(self):
  with self.assertRaises(ValueError):a.validate_file(self.make('.pdf',b'bad'))
  with self.assertRaises(ValueError):a.validate_file(Path('does-not-exist.dwg'))
if __name__=='__main__':unittest.main()
