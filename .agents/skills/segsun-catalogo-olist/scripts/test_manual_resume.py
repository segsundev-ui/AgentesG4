import json,tempfile,unittest,threading,urllib.request
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import manual_resume
from dashboard_server import Server,Handler,DashboardState

class ManualResumeTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.state=patch.object(manual_resume,'STATE',self.root);self.state.start();self.addCleanup(self.state.stop)
        self.config=patch.object(manual_resume,'CONFIG',{'workspace':str(self.root)});self.config.start();self.addCleanup(self.config.stop)
    def status(self):return json.loads((self.root/'manual-resume-status.json').read_text(encoding='utf-8'))
    def test_no_eligible_does_not_launch_codex(self):
        with patch('queue_store.QueueStore.summary',return_value={'eligible_count':0}),patch('manual_resume.subprocess.run') as run:
            self.assertEqual(manual_resume.run(),0);run.assert_not_called()
        self.assertEqual(self.status()['status'],'idle')
    def test_active_or_reconciliation_blocks_a_second_writer(self):
        with patch('queue_store.QueueStore.summary',return_value={'eligible_count':2,'claim_blocked':True}),patch('manual_resume.subprocess.run') as run:
            self.assertEqual(manual_resume.run(),1);run.assert_not_called()
        self.assertEqual(self.status()['status'],'blocked')
    def test_reference_pending_is_researched_even_without_eligible_items(self):
        with patch('queue_store.QueueStore.summary',return_value={'eligible_count':0,'counts':{'needs_reference':2}}),patch('manual_resume.executable',return_value='codex'),patch('manual_resume.subprocess.run',return_value=SimpleNamespace(returncode=0)) as run:
            self.assertEqual(manual_resume.run(),0)
        self.assertIn('Reavalie também os itens em needs_reference',run.call_args.kwargs['input'])
    def test_eligible_starts_one_executor_and_keeps_rules_in_prompt(self):
        with patch('queue_store.QueueStore.summary',return_value={'eligible_count':2}),patch('manual_resume.executable',return_value='codex'),patch('manual_resume.subprocess.run',return_value=SimpleNamespace(returncode=0)) as run:
            self.assertEqual(manual_resume.run(),0)
        self.assertIn('espera mínima',run.call_args.kwargs['input'])
        self.assertIn('image_gen',run.call_args.kwargs['input'])
        self.assertEqual(self.status()['status'],'finished')

    def test_refresh_endpoint_dispatches_only_with_local_csrf(self):
        server=Server(('127.0.0.1',0),Handler)
        server.state=DashboardState({'state_root':str(self.root),'workspace':str(self.root)})
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        self.addCleanup(server.server_close);self.addCleanup(server.shutdown)
        origin=f'http://127.0.0.1:{server.server_address[1]}'
        request=urllib.request.Request(origin+'/api/resume',data=b'{}',method='POST',headers={
            'Origin':origin,'Content-Type':'application/json','X-CSRF-Token':server.state.token})
        with patch('queue_store.QueueStore.summary',return_value={'eligible_count':1}),patch('dashboard_server.subprocess.run',return_value=SimpleNamespace(returncode=0)),patch('dashboard_server.subprocess.Popen') as launch:
            with urllib.request.urlopen(request,timeout=3) as response:self.assertEqual(response.status,202)
            launch.assert_called_once()

if __name__=='__main__':unittest.main()
