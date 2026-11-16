"""Prévia usa o cálculo salvo sem mudar estado, revisões ou datas."""
import copy
from test_panel import Base
import store as sm
from store import PanelError


class PreviewTests(Base):
    def config(self):
        return sm.calculate.pricing_engine.default_pricing('ML_CLASSICO')

    def create(self):
        return self.st.create_item({'input':{'title':'Simulação','cost':7.12,'weight_kg':1,'weight_source':'Hipótese explícita de teste','pricing':self.config()},'channel':'ML_CLASSICO'})['item']['id']
    def test_preview_matches_saved_calculation_without_writing(self):
        iid = self.create()
        it = self.item(iid)
        before = self.st.state_path.read_bytes()
        inp = {k:copy.deepcopy(v) for k,v in it['input'].items() if k in ('sku','title','cost','units_per_pack','weight_kg','weight_source','specifications','study','pricing')}
        out = self.st.preview_pricing({'input':inp,'channel':it['channel']})
        self.assertFalse(out['saved'])
        self.assertEqual(before,self.st.state_path.read_bytes())
        self.assertEqual(out['preview']['calculated_price'],33.18)
        self.assertEqual(out['preview']['adjusted_price'],29.53)
        self.recalc(iid)
        self.assertEqual(out['preview'],self.item(iid)['result']['spreadsheet_pricing'])

    def test_preview_rejects_bad_rates_and_browser_results(self):
        inp={'title':'Teste','cost':350,'pricing':self.config()}
        inp['pricing']['rates_pct']['profit']=99
        with self.assertRaises(PanelError):
            self.st.preview_pricing({'input':inp,'channel':'ML_CLASSICO'})
        inp['pricing']=self.config();inp['offers']=[]
        with self.assertRaises(PanelError):
            self.st.preview_pricing({'input':inp,'channel':'ML_CLASSICO'})

    def test_missing_weight_and_manual_shipping(self):
        inp={'title':'Huawei em teste isolado','cost':350,'pricing':self.config()}
        out=self.st.preview_pricing({'input':inp,'channel':'ML_CLASSICO'})['preview']
        self.assertIsNone(out['calculated_price'])
        inp['pricing'].update(shipping_mode='manual',manual_shipping=24.45,manual_shipping_source='Hipótese de teste')
        out=self.st.preview_pricing({'input':inp,'channel':'ML_CLASSICO'})['preview']
        self.assertEqual(out['calculated_price'],576.08)
        self.assertEqual(out['adjusted_price'],512.71)

    def test_live_price_gain_and_reverse_price_never_write(self):
        self.create()
        before=self.st.state_path.read_bytes()
        inp={'title':'Simulação isolada','cost':350,'pricing':self.config()}
        inp['pricing'].update(shipping_mode='manual',manual_shipping=24.45,manual_shipping_source='Simulação')
        out=self.st.preview_pricing({'input':inp,'channel':'ML_CLASSICO','target_price':600})
        live=out['live']
        self.assertEqual(live['summary']['adjusted_price'],{'min':512.71,'max':512.71})
        self.assertEqual(live['summary']['contribution_after_adjustment']['min'],-15.55)
        self.assertEqual(live['summary']['margin_after_adjustment_pct']['min'],-3.03)
        self.assertEqual(live['test_price']['contribution']['min'],45.55)
        self.assertEqual(live['test_price']['margin']['min'],7.59)
        inp['pricing']['adjustment_pct']=10
        after=self.st.preview_pricing({'input':inp,'channel':'ML_CLASSICO'})
        self.assertGreater(after['live']['summary']['adjusted_price']['min'],512.71)
        self.assertEqual(before,self.st.state_path.read_bytes())

    def test_unknown_weight_generates_explicit_ranges_without_inventing_weight(self):
        self.create()
        before=self.st.state_path.read_bytes()
        inp={'title':'Simulação isolada','cost':350,'pricing':self.config()}
        out=self.st.preview_pricing({'input':inp,'channel':'ML_CLASSICO','target_price':600})['live']
        self.assertEqual(out['mode'],'weight_scenarios')
        self.assertEqual(out['scenario_count'],30)
        self.assertEqual(out['summary']['calculated_price'],{'min':571.77,'max':942.85})
        self.assertNotIn('weight_kg',inp)
        self.assertEqual(before,self.st.state_path.read_bytes())

    def test_reverse_price_requires_positive_finite_number(self):
        inp={'title':'Simulação isolada','cost':350,'pricing':self.config()}
        for value in [0,-1,True,'600',float('inf'),float('nan')]:
            with self.subTest(value=value),self.assertRaises(PanelError):
                self.st.preview_pricing({'input':inp,'channel':'ML_CLASSICO','target_price':value})
