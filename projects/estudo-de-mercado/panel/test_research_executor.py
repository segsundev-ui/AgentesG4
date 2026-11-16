"""Worker regressions with injected model runner; no Codex, network, or ERP.

The existing canonical calculate.py runs only against isolated temporary data.
"""
import copy
import json
from datetime import timedelta
from unittest.mock import patch

from test_panel import Base, make_offer, iso
from research_executor import ResearchExecutor, cli_environment, report_schema, local_team_proof, preserve_backend_provenance, reusable_market_reference, compact_discovery_for_prompt
from store import PanelError
import calculate


class ResearchExecutorTests(Base):
    def setUp(self):
        super().setUp()
        self.ids=[]
        for number in (1,2):
            profile=calculate.pricing_engine.default_pricing('ML_CLASSICO')
            profile.update(shipping_mode='manual',manual_shipping=10,
                           manual_shipping_source='Frete de teste declarado',adjustment_pct=7)
            profile['disabled_rates']=['affiliates']
            item=self.st.create_item({'input':{'title':f'Produto Teste X{number}',
                                              'sku':str(number),'cost':30*number,
                                              'pricing':profile},'channel':'ML_CLASSICO'})['item']
            self.ids.append(item['id'])
        self.request_id=self.st.create_request({'scope':'tracked'})['request']['id']
        self.calls=[]

    def request(self):
        return self.st._find_request(self.st.read_state(),self.request_id)

    def test_compact_prompt_preserves_market_and_leaves_original_untouched(self):
        original={'offers':[{'price':309,'seller_id':1,'observed_at':'2026-11-04T18:00:00-03:00',
                             'catalog_product_id':'MLB1','evidence':[{'field':'brand','status':'match'}]}],
                  'candidates':[{'id':'MLB1','evidence':[{'field':'brand','status':'match'}]}]}
        compact=compact_discovery_for_prompt(original)
        self.assertNotIn('evidence',compact['offers'][0])
        self.assertEqual(compact['offers'][0]['price'],309)
        self.assertEqual(compact['candidates'],original['candidates'])
        self.assertIn('evidence',original['offers'][0])

    def test_unconfigured_study_uses_commercial_default_without_importing_it(self):
        snapshot=copy.deepcopy(self.item(self.ids[0]));snapshot['input']['pricing']=None
        prompt=self.worker()._prompt(snapshot,self.request())
        self.assertIn('"promotion_discount_pct": 40',prompt)
        self.assertIn('"adjustment_pct": 0',prompt)
        self.assertNotIn('"adjustment_pct": -11',prompt)
        self.assertIsNone(snapshot['input']['pricing'])

    def test_archive_finished_consultation_preserves_products_and_audit(self):
        with self.assertRaises(PanelError):
            self.st.archive_request({'request_id':self.request_id})
        self.st.fail(self.request_id,'Falha de teste isolado')
        before=[self.item(iid)['input'] for iid in self.ids]
        self.assertTrue(self.st.archive_request({'request_id':self.request_id})['archived'])
        self.assertTrue(self.request().get('archived_at'))
        self.assertEqual(before,[self.item(iid)['input'] for iid in self.ids])
        self.assertEqual(self.request()['error'],'Falha de teste isolado')

    def test_batch_of_ten_completes_in_isolated_store(self):
        ids=[]
        for n in range(10):
            profile=calculate.pricing_engine.default_pricing('ML_CLASSICO')
            profile.update(shipping_mode='manual',manual_shipping=10,manual_shipping_source='Teste isolado')
            item=self.st.create_item({'input':{'title':f'Lote isolado X{n}','sku':f'LOTE{n}',
                                             'cost':30,'pricing':profile},'channel':'ML_CLASSICO'})['item']
            ids.append(item['id'])
        request=self.st.create_request({'scope':'selected','items':[{'id':iid,'expected_revision':1} for iid in ids]})['request']
        self.worker().process_request(request['id'])
        completed=self.st._find_request(self.st.read_state(),request['id'])
        self.assertEqual(completed['status'],'completed')
        self.assertEqual(completed['receipt']['counts']['updated'],10)
        self.assertTrue(all(self.item(iid)['input']['cost']==30 for iid in ids))

    def response(self, prompt, folder, progress):
        self.calls.append(folder.name)
        progress('research','Stub de teste, sem pesquisa externa')
        offers=[make_offer('Loja A',iso(self.clock.t),price=100,
                           marketplace='Mercado Livre',url='https://produto.mercadolivre.com.br/MLB-1111111111-teste-_JM'),
                make_offer('Loja B',iso(self.clock.t),price=110,
                           marketplace='Mercado Livre',url='https://produto.mercadolivre.com.br/MLB-2222222222-teste-_JM')]
        for offer in offers:
            offer['equivalence']={'classification':'exact','reason':'Modelo, quantidade e versão da fixture confirmados','differences':[]}
        return {'observed_at':iso(self.clock.t),'offers':offers,'limitations':[],
                'current_commercial_price':None,
                'strategic_assessment':{
                    'summary':'Duas referências sintéticas; avaliar preço por contribuição.',
                    'facts':['Duas ofertas equivalentes na fixture.'],
                    'inferences':['Há espaço para um teste, sem promessa de vendas.'],
                    'opportunities':[{'kind':'margin','hypothesis':'Testar margem maior no cenário isolado',
                                      'evidence':['Ofertas 100 e 110 da fixture.'],
                                      'risks':['Anúncios não comprovam giro.'],
                                      'next_test':'Comparar ganho e conversão num teste aprovado.'}],
                    'absence_interpretation':'not_assessed','missing_data':[]},
                'recommendation':{'action':'test_price','headline':'Teste revisável',
                                  'explanation':'Premissas sintéticas em diretório temporário',
                                  'suggested_price':105,'price':105},
                'team':[{'role':role,'finding':'Fixture isolada'} for role in
                        ('precificacao_mercado','precificacao_margens','precificacao_estrategista')],
                'debate':[{'from':'precificacao_estrategista','to':'precificacao_mercado',
                          'message':'Verificação simulada apenas neste teste'}],
                '_execution':{'provider':'stub_for_test','spawned_threads':['test1','test2','test3']}}

    def worker(self,runner=None):
        return ResearchExecutor(self.st,enabled=True,runner=runner or self.response)

    def test_api_only_persists_context_and_does_not_invoke_codex(self):
        observed=iso(self.clock.t)
        reference={'connected':True,'offers':[{'price':120,'seller_id':42,'item_id':'MLB42',
                                               'baseline_eligible':False}],'candidates':[],
                   'limitations':[],'observed_at':observed}
        worker=ResearchExecutor(self.st,enabled=True,api_only=True)
        with patch('mercado_api.discover',return_value=reference), patch.object(worker,'_run_codex') as codex:
            worker.process_request(self.request_id)
        codex.assert_not_called()
        self.assertEqual(self.request()['status'],'completed')
        self.assertEqual(self.request()['execution']['mode'],'api_local')
        for iid in self.ids:
            it=self.item(iid)
            self.assertEqual(it['api_market_reference']['offers'][0]['price'],120)
            self.assertIsNone(it.get('team_study'))

    def test_single_strategist_report_completes_without_synthetic_debate(self):
        def single(prompt, folder, progress):
            result=self.response(prompt,folder,progress)
            result['team']=[result['team'][-1]]
            result['debate']=[]
            return result
        self.worker(single).process_request(self.request_id)
        for iid in self.ids:
            report=self.item(iid)['team_study']
            self.assertEqual([row['role'] for row in report['team']],['precificacao_estrategista'])
            self.assertEqual(report['debate'],[])
            self.assertFalse(report['write_enabled'])

    def test_reuse_prior_reference_preserves_timestamp_on_failed_api(self):
        iid=self.ids[0]
        observed=iso(self.clock.t)
        def install(state):
            item=self.st._find_item(state,iid)
            item['api_market_reference']={'observed_at':observed,'item_revision':item['revision'],
                'offers':[{'item_id':'MLB1111111111','price':100,'observed_at':observed}],
                'candidates':[]}
            return None,True
        self.st._mutate(install)
        snapshot=self.item(iid)
        worker=ResearchExecutor(self.st,enabled=True)
        with patch('mercado_api.discover',return_value={'observed_at':observed,'api_error':True,'offers':[],'limitations':['Falha']}):
            prompt=worker._prompt(snapshot,{'created_at':observed})
        self.assertIn('referencia_api_anterior',prompt)
        self.assertIn('"price": 100',prompt)
        self.assertEqual(worker._discovery_by_item[iid]['offers'][0]['observed_at'],observed)
        self.assertEqual(self.item(iid)['api_market_reference']['observed_at'],observed)

    def test_reference_reuse_rejects_expiry_future_and_identity_changes(self):
        item={'revision':2,'history':[{'type':'edit','from_revision':1,'to_revision':2,
                                      'evidence_invalidated':False}],
              'api_market_reference':{'item_revision':1,'observed_at':'2026-11-04T12:00:00+00:00',
                                      'offers':[{'price':100}]}}
        self.assertIsNotNone(reusable_market_reference(item,'2026-11-04T13:00:00+00:00'))
        self.assertIsNone(reusable_market_reference(item,'2026-11-06T12:00:00+00:00'))
        self.assertIsNone(reusable_market_reference(item,'2026-11-04T11:59:59+00:00'))
        item['history'][0]['evidence_invalidated']=True
        self.assertIsNone(reusable_market_reference(item,'2026-11-04T13:00:00+00:00'))

    def test_failed_api_imports_only_proven_prior_offers_as_context(self):
        old=iso(self.clock.t-timedelta(hours=2))
        for iid in self.ids:
            def install(state):
                item=self.st._find_item(state,iid)
                item['api_market_reference']={'observed_at':old,'item_revision':item['revision'],
                    'offers':[{'item_id':'MLB1111111111','price':100,'observed_at':old,
                               'identity_match':'unverified','baseline_eligible':False}],
                    'candidates':[]}
                return None,True
            self.st._mutate(install)
        worker=ResearchExecutor(self.st,enabled=True)
        failed={'connected':False,'api_error':True,'observed_at':iso(self.clock.t),
                'offers':[],'limitations':['API indisponível']}
        with patch('mercado_api.discover',return_value=failed), patch.object(worker,'_run_codex',side_effect=self.response):
            worker.process_request(self.request_id)
        self.assertEqual(self.request()['execution']['status'],'completed')
        for iid in self.ids:
            item=self.item(iid)
            self.assertEqual(len(item['team_study']['offers']),1)
            self.assertEqual(item['team_study']['offers'][0]['price'],100)
            self.assertEqual(item['team_study']['offers'][0]['observed_at'],old)
            self.assertFalse(item['team_study']['offers'][0]['baseline_eligible'])
            self.assertFalse(item['team_study']['market']['corroborated'])

    def test_batch_two_items_completes_and_preserves_cost_and_profile(self):
        before={iid:copy.deepcopy(self.item(iid)['input']) for iid in self.ids}
        self.worker().process_request(self.request_id)
        req=self.request()
        self.assertEqual(req['status'],'completed')
        self.assertEqual(req['execution']['status'],'completed')
        self.assertEqual(req['receipt']['counts']['updated'],2)
        self.assertFalse(req['receipt']['erp_write'])
        self.assertEqual(set(self.calls),set(self.ids))
        for iid in self.ids:
            item=self.item(iid)
            self.assertEqual(item['input'],before[iid])
            self.assertEqual(item['result']['cost'],before[iid]['cost'])
            self.assertFalse(item['team_study']['write_enabled'])
            self.assertEqual(item['team_study']['recommendation']['suggested_price'],105)
            self.assertIsNone(item['team_study']['manager_review'])
            self.assertEqual(item['team_study']['strategic_assessment']['opportunities'][0]['kind'],'margin')
            self.assertEqual(req['execution']['items'][iid]['status'],'completed')

    def test_one_runner_failure_keeps_success_and_marks_partial(self):
        def runner(prompt,folder,progress):
            if folder.name==self.ids[1]:
                raise PanelError(503,'Limite do Codex indisponível no cenário de teste')
            return self.response(prompt,folder,progress)
        self.worker(runner).process_request(self.request_id)
        req=self.request()
        self.assertEqual(req['status'],'completed')
        self.assertEqual(req['execution']['status'],'partial')
        self.assertEqual(req['receipt']['counts']['updated'],1)
        self.assertEqual(req['execution']['items'][self.ids[1]]['status'],'error')
        self.assertIn('team_study',self.item(self.ids[0]))
        self.assertNotIn('team_study',self.item(self.ids[1]))

    def test_edit_during_model_run_is_not_overwritten(self):
        def runner(prompt,folder,progress):
            result=self.response(prompt,folder,progress)
            if folder.name==self.ids[0]:
                self.put(self.ids[0],cost=99,title='Nome corrigido pelo gestor')
            return result
        self.worker(runner).process_request(self.request_id)
        changed=self.item(self.ids[0])
        self.assertEqual(changed['input']['cost'],99)
        self.assertEqual(changed['input']['title'],'Nome corrigido pelo gestor')
        self.assertNotIn('team_study',changed)
        self.assertEqual(self.request()['execution']['status'],'partial')
        self.assertIn('team_study',self.item(self.ids[1]))

    def test_edit_after_calculation_receipt_cannot_rebase_old_recommendation(self):
        original=self.st.complete
        def complete_then_edit(*args):
            receipt=original(*args)
            self.put(self.ids[0],cost=88,title='Outra identidade após o cálculo')
            return receipt
        with patch.object(self.st,'complete',side_effect=complete_then_edit):
            self.worker().process_request(self.request_id)
        changed=self.item(self.ids[0])
        self.assertEqual(changed['input']['cost'],88)
        self.assertNotIn('team_study',changed)
        self.assertEqual(self.request()['execution']['status'],'partial')

    def test_duplicate_request_and_reprocessing_do_not_run_twice_or_damage_receipt(self):
        duplicate=self.st.create_request({'scope':'tracked'})
        self.assertTrue(duplicate['duplicate'])
        self.assertEqual(duplicate['request']['id'],self.request_id)
        worker=self.worker();worker.process_request(self.request_id)
        before=self.request()
        worker.process_request(self.request_id)
        after=self.request()
        self.assertEqual(len(self.calls),2)
        self.assertEqual(before,after)

    def test_login_unavailable_preserves_data_and_reports_actionable_failure(self):
        def unavailable(*args):
            raise PanelError(503,'Codex sem login; entre na sua conta local')
        before={iid:copy.deepcopy(self.item(iid)) for iid in self.ids}
        worker=self.worker(unavailable);worker.process_request(self.request_id)
        req=self.request()
        self.assertEqual(req['status'],'error')
        self.assertEqual(req['execution']['status'],'error')
        self.assertTrue(all('login' in item['message'] for item in req['execution']['items'].values()))
        for iid in self.ids:
            self.assertEqual(self.item(iid),before[iid])

    def test_child_environment_does_not_forward_provider_or_erp_secrets(self):
        import os
        with patch.dict(os.environ,{'OPENAI_API_KEY':'test-key','CODEX_API_KEY':'test-key',
                                    'OLIST_SESSION_TOKEN':'test-key','OLIST_V3_CLIENT_SECRET':'test-key',
                                    'TINY_API_KEY':'test-key','PATH':'test-path'}):
            environment=cli_environment()
        self.assertEqual(environment['PATH'],'test-path')
        self.assertFalse(any(k.upper() in ('OPENAI_API_KEY','CODEX_API_KEY') or
                             k.upper().startswith(('OLIST_','TINY_')) for k in environment))

    def test_codex_binary_missing_does_not_claim_work_as_completed(self):
        with patch('research_executor.codex_path',return_value=None):
            worker=ResearchExecutor(self.st,enabled=True)
            self.assertFalse(worker.status()['available'])
            self.assertEqual(worker.notify()['status'],'unavailable')
        self.assertEqual(self.request()['status'],'queued')

    def test_schema_uses_strategic_price_field_from_importer(self):
        fields=report_schema()['properties']['recommendation']['properties']
        self.assertIn('suggested_price',fields)

    def test_new_report_schema_requires_equivalence_and_assessment(self):
        schema=report_schema()
        self.assertIn('strategic_assessment',schema['required'])
        self.assertIn('current_commercial_price',schema['required'])
        offer=schema['properties']['offers']['items']
        self.assertIn('equivalence',offer['required'])
        self.assertEqual(offer['properties']['equivalence']['properties']['classification']['enum'],
                         ['exact','similar','unverified'])

    def test_discovery_receives_public_identity_and_pack_without_financial_data(self):
        snapshot=copy.deepcopy(self.request()['snapshot']['items'][0])
        snapshot['input'].update(brand='Marca da fixture',model='X1',version='V2',
                                 specifications='Somente identidade pública',units_per_pack=5)
        reference={'connected':True,'offers':[],'limitations':[],
                   'observed_at':iso(self.clock.t)}
        worker=ResearchExecutor(self.st,enabled=True)
        with patch('mercado_api.discover',return_value=reference) as discover:
            prompt=worker._prompt(snapshot,self.request())
        identity=discover.call_args.args[0]
        self.assertEqual(identity['units_per_pack'],5)
        self.assertEqual(identity['version'],'V2')
        self.assertEqual(identity['brand'],'Marca da fixture')
        self.assertFalse({'cost','pricing','weight_kg'} & set(identity))
        self.assertIn('strategic_assessment',prompt)

    def test_catalog_metadata_cannot_be_laundered_by_copying_url(self):
        # Real executor path discovers context, then the model drops every flag
        # and claims exact/matched/available using the same listing URL.
        source={'url':'https://www.mercadolivre.com.br/p/MLB123?wid=MLB1111111111',
                'item_id':'MLB1111111111','catalog_product_id':'MLB123',
                'baseline_eligible':False,'identity_match':'similar',
                'comparison':'Marca diferente','differences':['Outra marca'],
                'missing_fields':['accessories'],'evidence':[{'field':'brand','status':'different'}]}
        reference={'connected':True,'offers':[source],'candidates':[],
                   'limitations':[],'observed_at':iso(self.clock.t)}
        worker=ResearchExecutor(self.st,enabled=True)
        with patch('mercado_api.discover',return_value=reference), patch.object(worker,'_run_codex',side_effect=self.response):
            worker.process_request(self.request_id)
        for iid in self.ids:
            item=self.item(iid)
            self.assertEqual(item['result']['market_reference']['strong_offers_count'],0)
            self.assertFalse(item['team_study']['market']['corroborated'])
            offer=item['team_study']['offers'][0]
            self.assertFalse(offer['baseline_eligible'])
            self.assertFalse(offer['matched'])
            self.assertEqual(offer['identity_match'],'similar')
            self.assertEqual(offer['missing_fields'],['accessories'])

    def test_catalog_url_alias_preserves_restriction(self):
        report=self.response('',self.st.data_dir,lambda *a:None)
        source={'item_id':'MLB1111111111','baseline_eligible':False,
                'identity_match':'unverified','differences':[],'missing_fields':['brand']}
        result=preserve_backend_provenance(report,{'offers':[source],'candidates':[]})
        self.assertEqual(result['offers'][0]['backend_provenance'],'catalog_context')
        self.assertEqual(result['offers'][0]['equivalence']['classification'],'unverified')
        self.assertFalse(result['offers'][1]['baseline_eligible'])
        self.assertEqual(result['offers'][1]['backend_provenance'],'unverified_model_source')

    def test_similar_and_other_quantity_never_enter_canonical_calculation(self):
        def runner(prompt,folder,progress):
            report=self.response(prompt,folder,progress)
            report['offers'][0]['equivalence']={'classification':'similar','reason':'Outra marca','differences':['Marca diferente']}
            report['offers'][1]['units_per_pack']=5
            return report
        self.worker(runner).process_request(self.request_id)
        for iid in self.ids:
            item=self.item(iid)
            self.assertEqual(item['result']['market_reference']['strong_offers_count'],0)
            self.assertFalse(item['team_study']['market']['corroborated'])

    def test_verified_current_commercial_price_reaches_importer(self):
        def runner(prompt,folder,progress):
            report=self.response(prompt,folder,progress)
            report['current_commercial_price']={'price':95,'source':'Lista comercial verificada na fixture',
                'observed_at':iso(self.clock.t),'channel':'ML_CLASSICO','confirmed':True}
            return report
        self.worker(runner).process_request(self.request_id)
        for iid in self.ids:
            self.assertEqual(self.item(iid)['team_study']['current_commercial_price']['price'],95)

    def test_real_discovery_discards_model_declared_current_price_and_rejects_increase(self):
        def runner(prompt,folder,progress):
            report=self.response(prompt,folder,progress)
            report['recommendation']['action']='increase'
            report['current_commercial_price']={'price':95,'source':'Autodeclarado pelo modelo',
                'observed_at':iso(self.clock.t),'channel':'ML_CLASSICO','confirmed':True}
            return report
        reference={'connected':True,'offers':[],'candidates':[],
                   'limitations':[],'observed_at':iso(self.clock.t)}
        worker=ResearchExecutor(self.st,enabled=True)
        with patch('mercado_api.discover',return_value=reference),patch.object(worker,'_run_codex',side_effect=runner):
            worker.process_request(self.request_id)
        for iid in self.ids:
            item=self.item(iid)
            self.assertNotIn('team_study',item)
            self.assertEqual(self.request()['execution']['items'][iid]['status'],'error')
        original=runner('',self.st.data_dir,lambda *a:None)
        safe=preserve_backend_provenance(original,reference)
        self.assertIsNone(safe['current_commercial_price'])
        self.assertEqual(safe['recommendation']['action'],'increase')
        self.assertTrue(any('autodeclarado' in line for line in safe['limitations']))

    def test_session_proof_checks_parent_role_and_completed_turn(self):
        from pathlib import Path
        root=Path(self.temp.name)/'sessions' if hasattr(self,'temp') else self.st.data_dir/'sessions'
        day=root/'2026'/'11'/'03';day.mkdir(parents=True)
        parent='11111111-1111-1111-1111-111111111111'
        (day/f'rollout-{parent}.jsonl').write_text('{}\n',encoding='utf-8')
        for name,owner,complete in [('market',parent,True),('margins',parent,False),('unrelated','other',True)]:
            rows=[{'payload':{'id':name,'source':{'subagent':{'thread_spawn':{'parent_thread_id':owner,'agent_role':name}}}}},
                  {'type':'event_msg','payload':{'type':'task_started'}}]
            if complete:rows.append({'type':'event_msg','payload':{'type':'task_complete'}})
            (day/f'{name}.jsonl').write_text('\n'.join(json.dumps(r) for r in rows),encoding='utf-8')
        proof=local_team_proof(parent,root)
        self.assertEqual({r['role'] for r in proof},{'market','margins'})
        self.assertEqual({r['role'] for r in proof if r['completed']},{'market'})
        self.assertEqual(local_team_proof('../other',root),[])
