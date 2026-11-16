"""Regressões da correção D12: dados isolados, CLI real e nenhuma escrita ERP."""
import copy
import json
from unittest.mock import patch
from test_panel import Base, iso, make_offer
import store as sm
from store import PanelError, CalcError


class PricingAPI(Base):
    def config(self, channel='ML_CLASSICO'):
        return sm.calculate.pricing_engine.default_pricing(channel)

    def create(self, **kw):
        inp={'title':'Simulação da planilha','cost':7.12,'weight_kg':1,'weight_source':'Hipótese explícita de teste','pricing':self.config()}
        inp.update(kw)
        return self.st.create_item({'input':inp,'channel':'ML_CLASSICO'})['item']['id']

    def test_meta_defaults_read_only_and_independent(self):
        meta=self.st.meta()
        self.assertFalse(self.data.exists())
        self.assertEqual(meta['pricing_version'],sm.calculate.pricing_engine.VERSION)
        self.assertEqual(meta['pricing_defaults']['ML_CLASSICO']['rates_pct']['commission'],12)
        self.assertEqual(meta['pricing_defaults']['ML_PREMIUM']['rates_pct']['commission'],17)
        meta['pricing_defaults']['ML_CLASSICO']['rates_pct']['commission']=99
        self.assertEqual(self.st.meta()['pricing_defaults']['ML_CLASSICO']['rates_pct']['commission'],12)

    def test_explicit_import_and_real_cli_example(self):
        iid=self.create(); self.recalc(iid); it=self.item(iid); r=it['result']['spreadsheet_pricing']
        self.assertEqual((r['calculated_price'],r['adjusted_price'],r['base_price']),(33.18,29.53,55.31))
        self.assertEqual(it['result_generation'],1)
        self.assertEqual(it['result_revision'],it['revision'])
        self.assertEqual(it['analysis_input']['pricing'],it['input']['pricing'])
        self.assertEqual(it['result_meta']['pricing_input_sha256'],sm._pricing_sha256(it['input']['pricing']))
        self.assertEqual(it['result_meta']['pricing_version'],sm.calculate.pricing_engine.VERSION)
        self.assertEqual(it['result_meta']['pricing_sha256'],sm._code_snapshot()['pricing_sha256'])
        self.assertTrue(sm._locks_valid(r))
        self.assertFalse(self.st.public_item(it)['study_alignment']['stale'])

    def test_missing_profile_does_not_silently_import(self):
        iid=self.create(pricing=None); self.recalc(iid); it=self.item(iid)
        self.assertIsNone(it['input']['pricing'])
        self.assertEqual(it['result']['spreadsheet_pricing']['status'],'not_configured')
        self.assertIsNone(it['result']['spreadsheet_pricing']['calculated_price'])

    def test_missing_weight_only_blocks_table_not_manual(self):
        iid=self.create(weight_kg=None,weight_source=None);self.recalc(iid)
        self.assertEqual(self.item(iid)['result']['spreadsheet_pricing']['status'],'pending')
        cfg=self.config();cfg.update(shipping_mode='manual',manual_shipping=7.15,manual_shipping_source='Frete manual declarado no teste')
        self.put(iid,pricing=cfg);self.recalc(iid)
        result=self.item(iid)['result']['spreadsheet_pricing']
        self.assertEqual(result['status'],'ready');self.assertEqual(result['calculated_price'],21.95)
        self.assertIsNone(self.item(iid)['input']['weight_kg'])

    def test_old_client_omission_preserves_config_and_history(self):
        iid=self.create();before=self.item(iid)
        inp=copy.deepcopy(before['input']);inp.pop('pricing');inp['cost']=8
        self.st.update_item(iid,{'expected_revision':before['revision'],'input':inp,'channel':before['channel'],'tracking':before['tracking']})
        after=self.item(iid)
        self.assertEqual(after['input']['pricing'],before['input']['pricing'])
        self.assertEqual(after['history'][-1]['previous']['input'],before['input'])

    def test_config_edit_stales_result_preserves_research_and_cost_date(self):
        self.seeded();iid='teste-x1';before=self.item(iid);date=before['last_research_at']
        self.put(iid,pricing=self.config())
        self.assertEqual(self.item(iid)['last_research_at'],date)
        self.assertFalse(self.item(iid)['evidence_invalidated'])
        self.assertTrue(self.st.public_item(self.item(iid))['study_alignment']['stale'])
        self.recalc(iid);after=self.item(iid)
        self.assertEqual(after['last_research_at'],date)
        self.assertEqual(after['input']['cost_recorded_at'],before['input']['cost_recorded_at'])
        self.assertEqual(after['analysis_input']['offers'],before['analysis_input']['offers'])

    def test_invalid_config_never_changes_state(self):
        iid=self.create();before=self.st.state_path.read_bytes()
        variants=[{'adjustment_pct':True},{'adjustment_pct':-100},{'shipping_mode':'bad'}, {'rates_pct':{'commission':12}}, {'disabled_rates':['unknown']}, {'manual_shipping':-2}]
        for change in variants:
            config=self.config();config.update(change)
            with self.subTest(change=change):
                with self.assertRaises(PanelError) as e:self.put(iid,pricing=config)
                self.assertEqual(e.exception.status,422)
                self.assertEqual(self.st.state_path.read_bytes(),before)

    def test_disabled_rate_roundtrip_and_explicit_zero(self):
        cfg=self.config();cfg['disabled_rates']=['ads','affiliates'];cfg['rates_pct']['packaging']=0
        iid=self.create(pricing=cfg);self.recalc(iid)
        self.assertEqual(self.item(iid)['result']['spreadsheet_pricing']['parameters'],sm.calculate.pricing_engine.validate_pricing(cfg))

    def test_public_alignment_rejects_tampered_pricing_facts(self):
        iid=self.create();self.recalc(iid);clean=copy.deepcopy(self.item(iid))
        mutations=[lambda x:x['input']['pricing'].__setitem__('adjustment_pct',10),
                   lambda x:x['analysis_input']['pricing'].__setitem__('adjustment_pct',10),
                   lambda x:x['result_meta'].__setitem__('pricing_input_sha256','forged'),
                   lambda x:x['result']['spreadsheet_pricing']['parameters'].__setitem__('adjustment_pct',10)]
        for mutation in mutations:
            row=copy.deepcopy(clean);mutation(row)
            a=self.st.public_item(row)['study_alignment']
            self.assertTrue(a['pricing_input_mismatch']);self.assertTrue(a['stale'])
        row=copy.deepcopy(clean);row['result_meta']['pricing_version']='old'
        self.assertTrue(self.st.public_item(row)['study_alignment']['calculator_version_mismatch'])

    def test_output_contract_rejects_tampering(self):
        iid=self.create();self.recalc(iid);it=self.item(iid)
        for field,value in [('write_enabled',True),('version','old'),('cost',900),('channel','SHOPEE_V2')]:
            res=copy.deepcopy(it['result']);res['spreadsheet_pricing'][field]=value
            with self.subTest(field=field):
                with self.assertRaises(CalcError):sm._check_result_item(res,it['analysis_input'],it['channel'])
        res=copy.deepcopy(it['result']);res['spreadsheet_pricing']['parameters']['adjustment_pct']=20
        with self.assertRaises(CalcError):sm._check_result_item(res,it['analysis_input'],it['channel'])

    def test_pricing_code_change_before_commit_rejected(self):
        iid=self.create();before=copy.deepcopy(self.item(iid));original=sm._code_snapshot
        def changed(*args,**kwargs):
            x=original(*args,**kwargs);x['pricing_sha256']='changed';return x
        active=[]
        def hook():
            mock=patch.object(sm,'_code_snapshot',side_effect=changed);mock.start();active.append(mock)
        self.st._between_phases_hook=hook
        try:
            with self.assertRaises(PanelError) as e:self.recalc(iid)
            self.assertEqual(e.exception.status,409)
        finally:
            for mock in active:mock.stop()
        self.assertEqual(self.item(iid),before)

    def test_public_brief_omits_private_config(self):
        cfg=self.config();cfg['parameter_source']='Declaração privada 73129'
        iid=self.create(pricing=cfg);it=self.item(iid)
        self.st.create_request({'scope':'selected','items':[{'id':iid,'expected_revision':it['revision']}]})
        brief=self.st.pending()['pending'][0]['research_brief'][0]
        raw=json.dumps(brief)
        for forbidden in ('pricing','rates_pct','73129','cost','adjustment_pct'):self.assertNotIn(forbidden,raw)

    def test_research_cannot_replace_manager_pricing(self):
        iid=self.create();it=self.item(iid)
        req=self.st.create_request({'scope':'selected','items':[{'id':iid,'expected_revision':it['revision']}]})['request']['id']
        self.st.claim(req)
        row=self.st._base_calc_item(iid,it['input']);row['pricing']['adjustment_pct']=99;row['offers']=[]
        path=self.tmp/'tamper.json';path.write_text(sm.strict_dumps({'channel':'ML_CLASSICO','observed_at':iso(self.clock.t),'items':[row]}),encoding='utf-8')
        with self.assertRaises(PanelError) as e:self.st.complete(req,path)
        self.assertEqual(e.exception.status,422)
        self.assertEqual(self.item(iid)['input']['pricing'],it['input']['pricing'])

    def test_no_research_allows_math_not_review(self):
        iid=self.create();self.recalc(iid);it=self.item(iid)
        self.assertEqual(it['result']['spreadsheet_pricing']['status'],'ready')
        with self.assertRaises(PanelError) as e:self.st.review({'id':iid,'expected_revision':it['revision'],'expected_result_generation':it['result_generation'],'decision':'continuar_avaliacao','comment':'Teste','acknowledge_limitations':True})
        self.assertEqual(e.exception.status,409)
        self.assertIsNone(self.item(iid)['review'])
