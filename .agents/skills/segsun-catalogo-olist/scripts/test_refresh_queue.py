import tempfile,time,unittest
from pathlib import Path
from unittest.mock import Mock
from queue_store import QueueStore
from refresh_queue import refresh_queue

class RefreshTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
  self.root=Path(self.tmp.name);self.store=QueueStore(self.root/'queue.db');self.now=int(time.time())-100
  self.store.observe([{'id':'1','sku':'KIT','fingerprint':'a','family_id':'1'}],self.now,manual_start=True)
  self.client=Mock();self.client.tags.return_value=[];self.client.product.return_value={'id':'1','codigo':'KIT','anexos':[{}]*8}
 def test_expired_without_write_and_removed_tag_retires(self):
  self.store.claim('old',self.now,lease_seconds=1)
  result=refresh_queue(self.client,self.store,self.root,'pending')
  self.assertEqual(len(result['retired']),1);self.assertFalse(self.store.summary(int(time.time()))['claim_blocked'])
  self.assertEqual(self.store.get(1)['status'],'cancelled')
 def test_write_journal_keeps_reconciliation_block(self):
  self.store.claim('old',self.now,lease_seconds=1)
  folder=self.root/'jobs'/'000001-1'/'transactions'/'1';folder.mkdir(parents=True);(folder/'attempt.json').write_text('{}')
  result=refresh_queue(self.client,self.store,self.root,'pending')
  self.assertFalse(result['retired']);self.assertTrue(self.store.summary(int(time.time()))['claim_blocked']);self.client.tags.assert_not_called()
 def test_tag_readded_during_read_is_not_retired(self):
  self.client.tags.side_effect=[[],['pending']]
  self.assertFalse(refresh_queue(self.client,self.store,self.root,'pending')['retired'])
  self.assertEqual(self.store.get(1)['status'],'waiting')
 def test_active_owner_is_never_retired(self):
  self.store.claim('live',int(time.time()),lease_seconds=7200)
  self.assertEqual(refresh_queue(self.client,self.store,self.root,'pending')['skipped'],'active_job')
  self.client.tags.assert_not_called()

if __name__=='__main__':unittest.main()
