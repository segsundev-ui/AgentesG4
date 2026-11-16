"""New study contract tested against real isolated store/calculator."""
import copy
import unittest
from test_panel import Base, iso, make_offer
from store import PanelError
import store as store_mod
from unittest.mock import patch


class StudyAPI(Base):
    def test_seed_and_recalc_never_use_item_date_as_cost_observation(self):
        self.seeded()
        it = self.item('teste-x1')
        self.assertIsNone(it['input']['cost_recorded_at'])
        self.assertIsNone(it['result']['study_provenance']['manager_cost']['observed_at'])
        self.recalc('teste-x1')
        current = self.item('teste-x1')
        self.assertIsNone(current['input']['cost_recorded_at'])
        self.assertIsNone(current['analysis_input']['cost_recorded_at'])
        self.assertIsNone(current['result']['study_provenance']['manager_cost']['observed_at'])
        self.assertIsNotNone(current['result_meta']['reference_at'])
        # A referência do recálculo também não é observação do custo.
        self.assertIsNone(current['result']['study_provenance']['manager_cost']['batch_processed_at'])

    def test_study_round_trip_and_older_client_preservation(self):
        self.seeded()
        study={'desired_margin':.12,'positioning':'Estudo sem taxa preenchida'}
        self.put('teste-x1',study=study)
        it=self.item('teste-x1')
        body={'expected_revision':it['revision'],'input':{k:v for k,v in it['input'].items() if k!='study'},'channel':it['channel'],'tracking':it['tracking']}
        self.st.update_item(it['id'],body)
        self.assertEqual(self.item(it['id'])['input']['study'],study)
        ci,reused=self.st._recalc_item(self.item(it['id']))
        self.assertTrue(reused)
        self.assertEqual(ci['study'],study)
        self.assertEqual(ci['cost_recorded_at'],it['input']['cost_recorded_at'])

    def test_composition_identity_invalidates_market(self):
        self.seeded()
        self.put('teste-x1',study={'components':[{'sku':'COMP','title':'Componente teste','quantity':2,'unit_cost':12.34,'source':'HipÃ³tese sintÃ©tica','observed_at':iso(self.clock.t)}]})
        self.assertTrue(self.item('teste-x1')['evidence_invalidated'])
        ci,reused=self.st._recalc_item(self.item('teste-x1'))
        self.assertFalse(reused)
        self.assertEqual(ci['offers'],[])

    def test_invalid_study_rejected_without_revision(self):
        self.seeded()
        old=self.st.read_state()['revision']
        with self.assertRaises(PanelError): self.put('teste-x1',study={'desired_margin':True})
        self.assertEqual(self.st.read_state()['revision'],old)

    def test_expired_research_blocks_even_after_recalculation(self):
        self.seeded()
        self.clock.advance(hours=49)
        it=self.item('teste-x1')
        self.st.recalculate({'items':[{'id':it['id'],'expected_revision':it['revision']}]})
        it=self.item('teste-x1')
        self.assertEqual(it['result_revision'],it['revision'])
        with self.assertRaises(PanelError) as raised:
            self.st.review({'id':it['id'],'expected_revision':it['revision'],'expected_result_generation':it['result_generation'],'decision':'continuar_avaliacao','comment':'Teste','acknowledge_limitations':True})
        self.assertEqual(raised.exception.status,409)
        self.assertIn('Pesquisa vencida',raised.exception.message)
        self.assertIsNone(self.item(it['id'])['review'])

    def test_public_alignment_exposes_used_cost_and_versions(self):
        self.seeded()
        self.put('teste-x1',cost=350)
        alignment=self.st.public_state()['items'][0]['study_alignment']
        self.assertTrue(alignment['stale'])
        self.assertEqual(alignment['cost_used'],50)
        self.assertEqual(alignment['input_revision'],2)
        self.assertEqual(alignment['result_revision'],1)
        self.assertFalse(alignment['erp_write'])

    def test_research_brief_never_receives_expenses(self):
        self.seeded()
        self.put('teste-x1',study={'desired_margin':.123456,'positioning':'Confidencial interno'})
        it=self.item('teste-x1')
        self.st.create_request({'scope':'selected','items':[{'id':it['id'],'expected_revision':it['revision']}]})
        brief=self.st.pending()['pending'][0]['research_brief'][0]
        self.assertNotIn('study',brief)
        self.assertNotIn('cost',brief)
        self.assertNotIn('desired_margin',brief)



    def review_body(self, iid='teste-x1', decision='continuar_avaliacao'):
        it=self.item(iid)
        return {'id':iid,'expected_revision':it['revision'],
                'expected_result_generation':it['result_generation'], 'decision':decision,
                'comment':'Teste sintético', 'acknowledge_limitations':True}

    def alter_item(self, fn, iid='teste-x1'):
        def change(state):
            fn(next(i for i in state['items'] if i['id']==iid))
            return None,True
        self.st._mutate(change)

    def test_calculation_records_real_hashes_and_study_input(self):
        self.seeded()
        old=self.item('teste-x1')
        self.assertNotIn('calculate_sha256',old['result_meta'])
        self.assertTrue(self.st.public_item(old)['study_alignment']['calculator_version_mismatch'])
        with self.assertRaises(PanelError) as raised: self.st.review(self.review_body())
        self.assertEqual(raised.exception.status,409)
        with patch.object(store_mod.subprocess,'run',wraps=store_mod.subprocess.run) as child:
            self.recalc('teste-x1')
        command=child.call_args.args[0]
        self.assertIn('-B',command)
        prefix=child.call_args.kwargs['env']['PYTHONPYCACHEPREFIX']
        self.assertTrue(str(prefix).startswith(str(self.scratch)))
        it=self.item('teste-x1'); meta=it['result_meta']
        for key in store_mod.CODE_META_KEYS:
            self.assertEqual(meta[key],store_mod._code_snapshot()[key])
        self.assertEqual(meta['study_input_sha256'],store_mod._study_sha256(it['analysis_input']['study']))
        self.assertFalse(self.st.public_item(it)['study_alignment']['calculator_version_mismatch'])
        self.st.review(self.review_body())

    def test_missing_or_changed_code_identity_blocks_review(self):
        self.seeded(); self.recalc('teste-x1')
        clean=copy.deepcopy(self.item('teste-x1')['result_meta'])
        for key in store_mod.CODE_META_KEYS:
            for value in (None,'divergent'):
                with self.subTest(key=key,value=value):
                    def alter(it):
                        it['result_meta']=copy.deepcopy(clean)
                        it['result_meta'][key]=value
                    self.alter_item(alter)
                    self.assertTrue(self.st.public_item(self.item('teste-x1'))['study_alignment']['calculator_version_mismatch'])
                    with self.assertRaises(PanelError) as caught: self.st.review(self.review_body())
                    self.assertEqual(caught.exception.status,409)

    def test_declared_weight_and_used_study_hash_mismatch(self):
        self.seeded(); self.recalc('teste-x1')
        clean=copy.deepcopy(self.item('teste-x1'))
        mutations=[lambda it:it['result'].__setitem__('weight_kg',9),
                   lambda it:it['analysis_input'].__setitem__('study',{'desired_margin':.25}),
                   lambda it:it['input'].__setitem__('study',{'desired_margin':.2}),
                   lambda it:it['result_meta'].__setitem__('study_input_sha256','forged')]
        for mutation in mutations:
            with self.subTest(mutation=mutation):
                def alter(it):
                    it.clear();it.update(copy.deepcopy(clean));mutation(it)
                self.alter_item(alter)
                alignment=self.st.public_item(self.item('teste-x1'))['study_alignment']
                self.assertTrue(alignment['declared_fact_mismatch'])
                self.assertTrue(alignment['stale'])
                with self.assertRaises(PanelError) as raised:self.st.review(self.review_body())
                self.assertEqual(raised.exception.status,409)

    def test_no_research_blocks_every_decision_and_keeps_locks(self):
        iid=self.st.create_item({'input':{'title':'Sem pesquisa','cost':10}})['item']['id']
        self.recalc(iid)
        for decision in store_mod.REVIEW_DECISIONS:
            with self.subTest(decision=decision):
                with self.assertRaises(PanelError) as raised:self.st.review(self.review_body(iid,decision))
                self.assertEqual(raised.exception.status,409)
                self.assertIn('Nenhuma pesquisa',raised.exception.message)
        it=self.item(iid)
        self.assertIsNone(it['review'])
        for result in (it['result'],it['result']['study_economics']):
            self.assertTrue(store_mod._locks_valid(result))

    def test_null_components_update_is_not_500(self):
        self.seeded()
        try:
            it=self.put('teste-x1',study={'components':None})
            self.assertIsNone(it['input']['study']['components'])
        except PanelError as caught:
            self.assertEqual(caught.status,422)

    def test_component_brief_is_identity_only_and_not_private_snapshot(self):
        self.seeded()
        components=[{'sku':'PART','title':'Peça sintética','quantity':2,'unit_cost':432.1,
                     'source':'Dado privado','observed_at':iso(self.clock.t)}]
        self.put('teste-x1',study={'components':components,'desired_margin':.123456,'positioning':'Comentário privado'})
        it=self.item('teste-x1')
        self.st.create_request({'scope':'selected','items':[{'id':it['id'],'expected_revision':it['revision']}],
                                'instructions':'instruções privadas'})
        brief=self.st.pending()['pending'][0]['research_brief'][0]
        self.assertEqual(brief['components'],[{'sku':'PART','title':'Peça sintética','quantity':2}])
        serialized=store_mod.strict_dumps(brief)
        for forbidden in ('unit_cost','expenses','432.1','Dado privado','Comentário privado',
                          'instructions','snapshot','desired_margin','credentials'):
            self.assertNotIn(forbidden,serialized)
        self.assertNotIn('cost',brief)
        self.assertNotIn('study',brief)

    def test_reordering_composition_preserves_evidence_but_quantity_does_not(self):
        self.seeded()
        parts=[{'sku':'A','title':'Parte A','quantity':1}, {'sku':'B','title':'Parte B','quantity':2}]
        self.put('teste-x1',study={'components':parts})
        it=self.item('teste-x1')
        rid=self.st.create_request({'scope':'selected','items':[{'id':it['id'],'expected_revision':it['revision']} ]})['request']['id']
        self.st.claim(rid)
        row=self.st._base_calc_item(it['id'],it['input'])
        row['offers']=[make_offer('Synthetic A',iso(self.clock.t),100),make_offer('Synthetic B',iso(self.clock.t),110)]
        path=self.tmp/'composition-research.json'
        path.write_text(store_mod.strict_dumps({'channel':it['channel'],'observed_at':iso(self.clock.t),'items':[row]}),encoding='utf-8')
        self.st.complete(rid,path)
        dates=[o['observed_at'] for o in self.item('teste-x1')['analysis_input']['offers']]
        self.put('teste-x1',study={'components':list(reversed(parts))})
        self.assertFalse(self.item('teste-x1')['evidence_invalidated'])
        ci,reused=self.st._recalc_item(self.item('teste-x1'))
        self.assertTrue(reused)
        self.assertEqual([o['observed_at'] for o in ci['offers']],dates)
        self.assertEqual(store_mod._study_sha256({'components':parts}),
                         store_mod._study_sha256({'components':list(reversed(parts))}))
        changed=copy.deepcopy(parts);changed[0]['quantity']=3
        self.put('teste-x1',study={'components':changed})
        self.assertTrue(self.item('teste-x1')['evidence_invalidated'])
        self.assertNotEqual(store_mod._composition_identity({'components':parts}),
                            store_mod._composition_identity({'components':parts+[parts[0]]}))

    def test_nested_result_locks_and_version_are_required(self):
        self.seeded();self.recalc('teste-x1')
        it=self.item('teste-x1');sent=it['analysis_input'];clean=it['result']
        for key,bad in [('recommended_price',99),('approval_ready',True),('write_enabled',True),
                        ('economics_validated',True),('version','old')]:
            for missing in (False,True):
                with self.subTest(key=key,missing=missing):
                    result=copy.deepcopy(clean)
                    if missing:result['study_economics'].pop(key)
                    else:result['study_economics'][key]=bad
                    with self.assertRaises(PanelError):store_mod._check_result_item(result,sent,it['channel'])
        result=copy.deepcopy(clean);result.pop('study_economics')
        with self.assertRaises(PanelError):store_mod._check_result_item(result,sent,it['channel'])
        # Historical state is readable, but never promoted to a validated result.
        self.alter_item(lambda row:row['result'].pop('study_economics'))
        self.assertTrue(self.st.public_item(self.item('teste-x1'))['study_alignment']['calculator_version_mismatch'])
        with self.assertRaises(PanelError) as raised:self.st.review(self.review_body())
        self.assertEqual(raised.exception.status,409)

    def test_code_changed_during_execution_is_not_committed(self):
        self.seeded();before=self.item('teste-x1')
        real=str(store_mod.CALC_PATH)
        code=("import sys,runpy,pathlib\n"
              "me=pathlib.Path(__file__)\n"
              f"sys.argv[0]={real!r}\n"
              f"try:\n    runpy.run_path({real!r},run_name='__main__')\nexcept SystemExit:\n    pass\n"
              "me.write_text(me.read_text()+'\\n# changed during calculation\\n')\n")
        self.st.calc_path=self.fake_calc(code)
        with self.assertRaises(PanelError) as raised:self.recalc('teste-x1')
        self.assertEqual(raised.exception.status,409)
        self.assertEqual(self.item('teste-x1'),before)

    def test_code_changed_between_calculation_and_commit_is_blocked(self):
        self.seeded();before=self.item('teste-x1')
        current=store_mod._code_snapshot()
        changed=copy.deepcopy(current);changed['study_sha256']='changed'
        def hook():
            mock.return_value=changed
        self.st._between_phases_hook=hook
        with patch.object(store_mod,'_code_snapshot',return_value=current) as mock:
            with self.assertRaises(PanelError) as raised:self.recalc('teste-x1')
        self.assertEqual(raised.exception.status,409)
        self.assertEqual(self.item('teste-x1'),before)


if __name__=='__main__': unittest.main()
