"""Read-only health evidence tests; fixtures never touch actual catalog state."""
import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path
from dashboard_server import DashboardState,timezone

class HealthTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.dashboard=DashboardState({'state_root':str(self.root),'workspace':str(self.root),'discovery_hours':[8,13,17]})
    def at(self,h,m=0,day=3):
        return int(dt.datetime(2026,11,day,h,m,tzinfo=timezone()).timestamp())
    def scan(self,at,count=0):
        (self.root/'last_scan.json').write_text(json.dumps({'at':at,'tag_count':count,'folder':'private'}))
    def test_empty_state_does_not_claim_erp_or_automation_connected(self):
        r=self.dashboard.operation_health(self.at(9),[])
        self.assertEqual(r['olist_read']['status'],'unknown')
        self.assertTrue(r['dashboard_process']['alive'])
        self.assertEqual(r['automation']['status'],'not_monitored')
        self.assertNotIn('private',json.dumps(r))
    def test_zero_is_real_result_not_missing(self):
        self.scan(self.at(8,1));r=self.dashboard.operation_health(self.at(9),[])['olist_read']
        self.assertEqual(r['tag_count'],0);self.assertEqual(r['status'],'success')
        self.assertEqual(r['next_scheduled_at'],self.at(13))
    def test_missed_schedule_remains_stale_even_when_next_is_future(self):
        self.scan(self.at(8,1));r=self.dashboard.operation_health(self.at(16),[])['olist_read']
        self.assertEqual(r['status'],'stale');self.assertEqual(r['expected_after_success_at'],self.at(13))
        self.assertEqual(r['next_scheduled_at'],self.at(17))
    def test_no_alert_during_fifteen_minute_grace(self):
        self.scan(self.at(8,1));r=self.dashboard.operation_health(self.at(13,10),[])['olist_read']
        self.assertFalse(r['overdue'])
    def test_overnight_does_not_invent_hourly_runs(self):
        self.scan(self.at(17,1));r=self.dashboard.operation_health(self.at(23),[])['olist_read']
        self.assertEqual(r['next_scheduled_at'],self.at(8,day=4));self.assertFalse(r['overdue'])
    def test_failure_does_not_reset_last_success(self):
        self.scan(self.at(8,1));events=[{'at':self.at(13,1),'role':'demanda-controle','kind':'scan_failed','message':'token=secret consulta recusada'}]
        r=self.dashboard.operation_health(self.at(13,2),events)['olist_read']
        self.assertEqual(r['status'],'failed');self.assertEqual(r['last_success_at'],self.at(8,1))
        self.assertNotIn('secret',json.dumps(r));self.assertIn('[protegido]',r['last_failure']['message'])
    def test_event_fallback_recovers_persisted_success(self):
        events=[{'at':self.at(13,1),'role':'demanda-controle','kind':'scan_complete','metrics':{'pending_discovered':3}}]
        r=self.dashboard.operation_health(self.at(14),events)['olist_read'];self.assertEqual(r['tag_count'],3)
        self.assertEqual(r['source'],'scan_complete')
    def test_invalid_future_timestamp_is_not_proof(self):
        self.scan(self.at(17));r=self.dashboard.operation_health(self.at(9),[])['olist_read']
        self.assertEqual(r['status'],'unknown')
    def test_later_success_keeps_failure_as_history_only(self):
        self.scan(self.at(13,2));events=[{'at':self.at(13,1),'role':'demanda-controle','kind':'scan_failed','message':'Falha temporária'}]
        r=self.dashboard.operation_health(self.at(14),events)['olist_read'];self.assertEqual(r['status'],'success')

if __name__=='__main__':unittest.main()
