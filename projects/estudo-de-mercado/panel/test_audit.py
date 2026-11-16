# -*- coding: utf-8 -*-
"""RegressÃµes dos achados da auditoria. Fixtures sÃ£o sintÃ©ticas, nunca pesquisa real.
TemporÃ¡rios usam PANEL_TEST_TMP; subprocessos executam o calculate.py original.
"""
import copy
import io
import json
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from test_panel import Base, iso, make_offer, store_mod, PanelError
import cli


class TestAudit(Base):
    def request(self, ids):
        out = self.st.create_request({'scope': 'selected', 'items': [
            {'id': i, 'expected_revision': self.item(i)['revision']} for i in ids]})
        rid = out['request']['id']
        self.st.claim(rid)
        return rid

    def consolidated(self, ids):
        now = iso(self.clock.t)
        rows = []
        for iid in ids:
            item = self.item(iid)
            row = self.st._base_calc_item(iid, item['input'])
            row['olist'] = {'id': '1', 'current_price': 100.0}
            row['offers'] = [make_offer('Fixture A', now, 130.0), make_offer('Fixture B', now, 135.0)]
            rows.append(row)
        return {'channel': 'ML_CLASSICO', 'observed_at': now, 'items': rows}

    def save_input(self, data):
        p = self.tmp / 'audit-input.json'
        p.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
        return p

    def bad_calc(self, only_first=False):
        original = store_mod.run_calc_cli
        def run(rows, *args, **kwargs):
            rows = copy.deepcopy(rows)
            for i, row in enumerate(rows):
                if not only_first or i == 0:
                    row['olist'] = {'id': '1', 'current_price': 'not-a-number'}
            return original(rows, *args, **kwargs)
        return patch.object(store_mod, 'run_calc_cli', side_effect=run)

    def enriched_fixture(self, **declared):
        body = {'input': {'sku': '104729', 'title': None, 'cost': 398.75, 'units_per_pack': 1,
                          'weight_kg': None, 'weight_source': None, 'specifications': ''},
                'channel': 'ML_CLASSICO', 'tracking': True}
        body['input'].update(declared)
        iid = self.st.create_item(body)['item']['id']
        original = copy.deepcopy(self.item(iid)['input'])
        rid = self.request([iid])
        data = self.consolidated([iid])
        row = data['items'][0]
        title = 'PRODUTO SINTÃ‰TICO PARA TESTE DE ENRIQUECIMENTO'
        row['olist'].update({'sku': '104729', 'title': title, 'unit': 'UN', 'weight_gross_kg': 0.5})
        row['enrichment'] = {'source': 'ERP simulado â€” fixture de regressÃ£o', 'observed_at': data['observed_at'],
                             'olist_id': '1', 'sku': '104729', 'units_per_pack': 1, 'title': title,
                             'weight_kg': 0.5, 'weight_source': 'Peso bruto da fixture ERP',
                             'specifications': 'EspecificaÃ§Ã£o sintÃ©tica verificada na fixture'}
        row.update({'title': title, 'weight_kg': 0.5, 'weight_source': 'Peso bruto da fixture ERP',
                    'specifications': row['enrichment']['specifications']})
        return iid, rid, data, original

    def test_recalculation_cannot_overwrite_new_generation_and_review(self):
        self.seeded()
        self.recalc('teste-x1')  # historical code origin must not be invented
        before = self.item('teste-x1')
        def new_generation():
            def change(state):
                item = next(i for i in state['items'] if i['id'] == 'teste-x1')
                item['result_generation'] += 1
                item['analysis_input']['offers'][0]['price'] = 999.0
                item['last_research_at'] = iso(self.clock.t)
                return None, True
            self.st._mutate(change)
            current = self.item('teste-x1')
            self.st.review({'id': 'teste-x1', 'expected_revision': current['revision'],
                            'expected_result_generation': current['result_generation'],
                            'decision': 'continuar_avaliacao', 'comment': 'fixture geraÃ§Ã£o nova',
                            'acknowledge_limitations': True})
        self.st._between_phases_hook = new_generation
        with self.assertRaises(PanelError) as caught:
            self.recalc('teste-x1')
        self.assertEqual(caught.exception.status, 409)
        after = self.item('teste-x1')
        self.assertEqual(after['result_generation'], before['result_generation'] + 1)
        self.assertEqual(after['analysis_input']['offers'][0]['price'], 999.0)
        self.assertEqual(after['review']['result_generation'], after['result_generation'])

    def test_two_recalculations_only_first_compatible_commit_wins(self):
        self.seeded()
        generation = self.item('teste-x1')['result_generation']
        def another():
            self.st._between_phases_hook = None
            self.recalc('teste-x1')
        self.st._between_phases_hook = another
        with self.assertRaises(PanelError):
            self.recalc('teste-x1')
        self.assertEqual(self.item('teste-x1')['result_generation'], generation + 1)

    def test_sku_enrichment_preserves_manager_input_and_reuses_original_dates(self):
        iid, rid, data, original = self.enriched_fixture()
        receipt = self.st.complete(rid, self.save_input(data))
        self.assertEqual(receipt['status'], 'completed')
        self.assertFalse(receipt['partial'])
        item = self.item(iid)
        self.assertEqual(item['input'], original)
        self.assertEqual(item['analysis_input']['title'], data['items'][0]['title'])
        self.assertEqual(item['analysis_input']['weight_kg'], 0.5)
        saved_dates = [o['observed_at'] for o in item['analysis_input']['offers']]
        research_at = item['last_research_at']
        self.put(iid, cost=350.0)
        self.clock.advance(minutes=2)
        recalculated = self.recalc(iid)['items'][0]
        self.assertEqual(recalculated['analysis_input']['cost'], 350.0)
        self.assertEqual(recalculated['analysis_input']['weight_kg'], 0.5)
        self.assertEqual(recalculated['analysis_input']['title'], data['items'][0]['title'])
        self.assertEqual([o['observed_at'] for o in recalculated['analysis_input']['offers']], saved_dates)
        self.assertEqual(recalculated['last_research_at'], research_at)
        self.assertFalse(recalculated['result_meta']['new_research'])
        self.assertIsNone(recalculated['result']['recommended_price'])
        for flag in ('write_enabled', 'approval_ready', 'economics_validated'):
            self.assertIs(recalculated['result'][flag], False)

    def test_identity_edit_invalidates_enrichment_and_old_equivalence(self):
        iid, rid, data, original = self.enriched_fixture()
        self.st.complete(rid, self.save_input(data))
        self.put(iid, sku='104730')
        result = self.recalc(iid)['items'][0]
        self.assertEqual(result['analysis_input']['offers'], [])
        self.assertNotIn('_panel_enrichment', result['analysis_input'])
        self.assertEqual(result['analysis_input']['title'], 'SKU 104730')
        self.assertIsNone(result['analysis_input']['weight_kg'])

    def test_unproven_enrichment_is_rejected_without_changing_manager_cost(self):
        iid, rid, data, original = self.enriched_fixture()
        data['items'][0]['enrichment']['sku'] = 'other'
        with self.assertRaises(PanelError) as caught:
            self.st.complete(rid, self.save_input(data))
        self.assertEqual(caught.exception.status, 422)
        self.assertEqual(self.item(iid)['input'], original)

    def test_enrichment_cannot_replace_declared_identity_or_cost(self):
        iid, rid, data, original = self.enriched_fixture()
        data['items'][0]['cost'] = 0.01
        with self.assertRaises(PanelError) as caught:
            self.st.complete(rid, self.save_input(data))
        self.assertEqual(caught.exception.status, 422)
        self.assertEqual(self.item(iid)['input'], original)

    def test_enrichment_rejects_overwriting_declared_title_specifications_and_weight(self):
        for declared in ({'title': 'TÃ­tulo definido pelo gestor'}, {'specifications': 'EspecificaÃ§Ãµes declaradas'},
                         {'weight_kg': 0.7, 'weight_source': 'Pesagem do gestor'}):
            iid, rid, data, original = self.enriched_fixture(**declared)
            with self.assertRaises(PanelError) as caught:
                self.st.complete(rid, self.save_input(data))
            self.assertEqual(caught.exception.status, 422)
            self.assertEqual(self.item(iid)['input'], original)

    def test_enrichment_rejects_boolean_or_mismatched_erp_units(self):
        for value in (True, 2):
            iid, rid, data, original = self.enriched_fixture()
            data['items'][0]['olist']['units_per_pack'] = value
            with self.assertRaises(PanelError) as caught:
                self.st.complete(rid, self.save_input(data))
            self.assertEqual(caught.exception.status, 422)
            self.assertEqual(self.item(iid)['input'], original)

    def test_bad_olist_numeric_type_rejected_before_calculation(self):
        self.seeded()
        rid = self.request(['teste-x1'])
        data = self.consolidated(['teste-x1'])
        before = self.item('teste-x1')
        data['items'][0]['olist']['current_price'] = 'not-a-number'
        with self.assertRaises(PanelError) as caught:
            self.st.complete(rid, self.save_input(data))
        self.assertEqual(caught.exception.status, 422)
        self.assertEqual(self.item('teste-x1')['result'], before['result'])
        self.assertEqual(self.st.read_state()['requests'][0]['status'], 'running')

    def test_nonobject_offers_rejected_with_index(self):
        self.seeded()
        rid = self.request(['teste-x1'])
        data = self.consolidated(['teste-x1'])
        for invalid in (None, 0, 'text', []):
            data['items'][0]['offers'] = [invalid]
            with self.assertRaises(PanelError) as caught:
                self.st.complete(rid, self.save_input(data))
            self.assertEqual(caught.exception.status, 422)
            self.assertIn('Oferta 0', caught.exception.message)

    def test_failed_research_preserves_previous_good_result(self):
        self.seeded()
        rid = self.request(['teste-x1'])
        data = self.consolidated(['teste-x1'])
        before = self.item('teste-x1')
        with self.bad_calc():
            receipt = self.st.complete(rid, self.save_input(data))
        self.assertEqual(receipt['status'], 'error')
        self.assertEqual(receipt['counts']['error'], 1)
        self.assertTrue(receipt['partial'])
        after = self.item('teste-x1')
        self.assertEqual(after['result'], before['result'])
        self.assertEqual(after['result_generation'], before['result_generation'])
        self.assertEqual(after['analysis_input'], before['analysis_input'])
        self.assertEqual(after['history'][-1]['type'], 'research_error')

    def test_mixed_research_marks_partial_and_isolates_real_item_error(self):
        self.seeded()
        rid = self.request(['teste-x1', 'teste-y2'])
        data = self.consolidated(['teste-x1', 'teste-y2'])
        before = self.item('teste-x1')
        with self.bad_calc(only_first=True):
            receipt = self.st.complete(rid, self.save_input(data))
        self.assertEqual(receipt['status'], 'completed')
        self.assertTrue(receipt['partial'])
        self.assertEqual(receipt['counts']['updated'], 1)
        self.assertEqual(receipt['counts']['error'], 1)
        self.assertEqual(self.item('teste-x1')['result'], before['result'])
        self.assertEqual(self.item('teste-y2')['result']['status'], 'ok')

    def test_failed_recalculation_reports_error_without_replacing_good_result(self):
        self.seeded()
        before = self.item('teste-x1')
        with self.bad_calc():
            receipt = self.recalc('teste-x1')
        self.assertEqual(receipt['items'], [])
        self.assertEqual(len(receipt['errors']), 1)
        after = self.item('teste-x1')
        self.assertEqual(after['result'], before['result'])
        self.assertEqual(after['result_generation'], before['result_generation'])

    def test_cli_does_not_return_integral_success_for_error_partial_or_stale(self):
        for status, partial, expected in [('error', True, 3), ('stale', True, 3),
                                         ('completed', True, 3), ('completed', False, 0)]:
            with patch.object(cli, 'PanelStore') as factory, redirect_stdout(io.StringIO()):
                factory.return_value.complete.return_value = {'status': status, 'partial': partial}
                self.assertEqual(cli.main(['complete', '--request-id', 'req-test', '--input', 'fixture.json']), expected)



    def test_zero_olist_cost_is_valid_comparative_fact_and_manager_cost_stays(self):
        self.seeded();rid=self.request(['teste-x1']);data=self.consolidated(['teste-x1'])
        data['items'][0]['olist']['cost']=0
        receipt=self.st.complete(rid,self.save_input(data))
        self.assertEqual(receipt['status'],'completed')
        it=self.item('teste-x1')
        self.assertEqual(it['input']['cost'],50)
        self.assertEqual(it['result']['cost'],50)
        self.assertEqual(it['result']['study_economics']['costs']['erp'],0)
        self.assertEqual(it['analysis_input']['olist']['cost'],0)
        self.assertFalse(it['result']['economics_validated'])

    def test_invalid_olist_cost_is_422_before_sanitizing_or_running_calc(self):
        self.seeded();rid=self.request(['teste-x1']);data=self.consolidated(['teste-x1'])
        req=self.st.read_state()['requests'][0];before=self.item('teste-x1')
        for invalid in (-1,'0','12',True,False,float('nan'),float('inf'),float('-inf')):
            with self.subTest(invalid=invalid):
                data['items'][0]['olist']['cost']=invalid
                with patch.object(store_mod,'run_calc_cli') as calc:
                    with self.assertRaises(PanelError) as raised:
                        self.st._consolidated_items(data,req,self.clock.t)
                    self.assertEqual(raised.exception.status,422)
                    self.assertIn('olist.cost',raised.exception.message)
                    calc.assert_not_called()
                self.assertEqual(self.item('teste-x1'),before)
        data['items'][0]['olist']['cost']=None
        self.st._consolidated_items(data,req,self.clock.t)  # explicit unknown remains unknown

    def test_research_records_execution_versions_hash_and_legitimate_enriched_weight(self):
        iid,rid,data,original=self.enriched_fixture()
        self.st.complete(rid,self.save_input(data))
        it=self.item(iid);meta=it['result_meta']
        for key in store_mod.CODE_META_KEYS:
            self.assertEqual(meta[key],store_mod._code_snapshot()[key])
        self.assertEqual(meta['study_input_sha256'],store_mod._study_sha256(it['analysis_input']['study']))
        alignment=self.st.public_item(it)['study_alignment']
        self.assertFalse(alignment['declared_fact_mismatch'])
        self.assertFalse(alignment['calculator_version_mismatch'])
        self.assertFalse(alignment['stale'])
        self.st.review({'id':iid,'expected_revision':it['revision'],
                        'expected_result_generation':it['result_generation'],
                        'decision':'continuar_avaliacao','acknowledge_limitations':True})
        def forge(state):
            row=next(i for i in state['items'] if i['id']==iid)
            row['analysis_input']['_panel_original']['sku']='unrelated'
            return None,True
        self.st._mutate(forge)
        alignment=self.st.public_item(self.item(iid))['study_alignment']
        self.assertTrue(alignment['declared_fact_mismatch'])
        with self.assertRaises(PanelError) as raised:
            self.st.review({'id':iid,'expected_revision':it['revision'],
                            'expected_result_generation':it['result_generation'],
                            'decision':'continuar_avaliacao','acknowledge_limitations':True})
        self.assertEqual(raised.exception.status,409)

    def test_research_code_change_before_commit_preserves_result_and_releases_claim(self):
        self.seeded();rid=self.request(['teste-x1']);data=self.consolidated(['teste-x1'])
        before=self.item('teste-x1');baseline=store_mod._code_snapshot()
        changed=copy.deepcopy(baseline);changed['calculate_sha256']='new-code'
        def hook():mock.return_value=changed
        self.st._between_phases_hook=hook
        with patch.object(store_mod,'_code_snapshot',return_value=baseline) as mock:
            with self.assertRaises(PanelError) as raised:self.st.complete(rid,self.save_input(data))
        self.assertEqual(raised.exception.status,409)
        self.assertEqual(self.item('teste-x1'),before)
        req=self.st.read_state()['requests'][0]
        self.assertEqual(req['status'],'running')
        self.assertNotIn('completing',req)
        self.assertIsNotNone(req['last_error'])


    def test_research_code_change_at_locked_commit_releases_only_own_token(self):
        self.seeded();rid=self.request(['teste-x1']);data=self.consolidated(['teste-x1'])
        before=self.item('teste-x1');original=store_mod._require_unchanged_code
        calls=[]
        def guard(*args,**kwargs):
            calls.append(1)
            if len(calls)==4:
                raise PanelError(409,'Código alterado no commit')
            return original(*args,**kwargs)
        with patch.object(store_mod,'_require_unchanged_code',side_effect=guard):
            with self.assertRaises(PanelError) as raised:self.st.complete(rid,self.save_input(data))
        self.assertEqual(raised.exception.status,409)
        self.assertEqual(self.item('teste-x1'),before)
        req=self.st.read_state()['requests'][0]
        self.assertEqual(req['status'],'running')
        self.assertNotIn('completing',req)
        self.assertEqual(req['last_error']['message'],'Código alterado no commit')

if __name__ == '__main__':
    unittest.main()
