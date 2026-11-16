import hashlib,json,tempfile,unittest
from pathlib import Path
from catalog import approved_fiscal_fill,review_fingerprint
from test_catalog import product,record

class FiscalReferenceTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
  self.path=Path(self.tmp.name)/'source.json';self.path.write_text(json.dumps({'id':'99','codigo':'MOTOR-REF','ncm':'8501.40.29','origem':'2'}))
  p=product();p['ncm']='';p['origem']='';self.row=record(p)
  self.row['wanted'].update(ncm='8501.40.29',origem='2')
  self.row['fiscal_reference']={'source':'olist','authorized':True,'product_id':'99','sku':'MOTOR-REF','snapshot_file':str(self.path),'sha256':hashlib.sha256(self.path.read_bytes()).hexdigest(),'equivalence_reason':'Mesmo tipo de motor e mesma função da mercadoria.'}
 def test_new_equivalent_sku_can_fill_blanks(self):
  self.assertTrue(approved_fiscal_fill(self.row,'ncm'));self.assertTrue(approved_fiscal_fill(self.row,'origem'))
 def test_existing_fiscal_value_cannot_be_replaced(self):
  self.row['before']['origem']='0';self.assertFalse(approved_fiscal_fill(self.row,'origem'))
 def test_changed_snapshot_and_wrong_source_values_are_rejected(self):
  self.row['wanted']['origem']='0';self.assertFalse(approved_fiscal_fill(self.row,'origem'))
  self.path.write_text('{}');self.assertFalse(approved_fiscal_fill(self.row,'ncm'))
 def test_reference_is_bound_to_review(self):
  before=review_fingerprint(self.row);self.row['fiscal_reference']['product_id']='100'
  self.assertNotEqual(before,review_fingerprint(self.row))

if __name__=='__main__':unittest.main()
