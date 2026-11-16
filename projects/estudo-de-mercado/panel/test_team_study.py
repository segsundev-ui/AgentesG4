import copy
from datetime import timedelta
from test_panel import Base, make_offer as base_offer, iso
from store import PanelError
from team_study import attach, review, public_alignment

def make_offer(*args, **kwargs):
    row=base_offer(*args, **kwargs)
    row['equivalence']={'classification':'exact','reason':'Identidade e composição confirmadas na fixture','differences':[]}
    return row


class TeamStudyTests(Base):
    def setUp(self):
        super().setUp()
        self.iid=self.st.create_item({'input':{'title':'Huawei AP361','cost':350},'channel':'ML_CLASSICO'})['item']['id']

    def report(self):
        it=self.item(self.iid)
        return {'id':self.iid,'expected_revision':it['revision'],'expected_result_generation':it.get('result_generation',0),
                'observed_at':iso(self.clock.t),
                'assumptions':{'rates_pct':{'commission':12,'taxes':8,'profit':5,'ads':5,'affiliates':3,'packaging':2},
                               'desired_margin_pct':5,'shipping':None,'source':'Cenário da planilha; tarifas não autenticadas'},
                'offers':[make_offer('Loja A',iso(self.clock.t),price=298.8,marketplace='Mercado Livre',url='https://produto.mercadolivre.com.br/MLB-1111111111-teste-_JM'),make_offer('Loja B',iso(self.clock.t),price=431.9,marketplace='Mercado Livre',url='https://produto.mercadolivre.com.br/MLB-2222222222-teste-_JM')],
                'recommendation':{'action':'renegotiate_cost','headline':'Renegociar compra','explanation':'Custo incompatível com mercado','suggested_price':None},
                'team':[{'role':'Mercado','finding':'Duas páginas verificadas'},{'role':'Margens','finding':'Há perda antes do frete'},{'role':'Estratégia','finding':'Rever custo'}],
                'debate':[{'from':'Estratégia','to':'Mercado','message':'Verificar modelo'}]}

    def test_report_preserves_manager_input_and_original_result(self):
        before=copy.deepcopy(self.item(self.iid));attach(self.st,self.report());after=self.item(self.iid)
        self.assertEqual(before['input'],after['input']);self.assertEqual(before.get('result'),after.get('result'))
        f=after['team_study']['finance'];self.assertEqual(f['bounds_before_shipping']['break_even_price_lower_bound'],500)
        self.assertTrue(after['team_study']['market']['corroborated']);self.assertEqual(after['team_study']['market']['distinct_sellers'],2)
        self.assertEqual(after['team_study']['spreadsheet_calculation']['min'],571.77)
        self.assertEqual(after['team_study']['spreadsheet_calculation']['max'],942.85)
        self.assertIsNone(f['shipping']);self.assertIsNone(f['scenarios'][0]['contribution_amount'])

    def test_only_verified_equivalent_pages_count(self):
        p=self.report();p['offers'][1]['matched']=False;attach(self.st,p)
        r=self.item(self.iid)['team_study'];self.assertFalse(r['market']['corroborated']);self.assertIsNone(r['market']['min'])

    def test_explicit_similar_offer_excluded_even_when_matched_true(self):
        p=self.report();p['offers'][1]['equivalence']={'classification':'similar',
            'reason':'Marca diferente','differences':['Outra marca']}
        attach(self.st,p)
        self.assertFalse(self.item(self.iid)['team_study']['market']['corroborated'])

    def test_catalog_offer_is_not_an_audited_market_baseline(self):
        p=self.report();p['offers'][1]['baseline_eligible']=False
        attach(self.st,p)
        self.assertFalse(self.item(self.iid)['team_study']['market']['corroborated'])

    def test_other_pack_quantity_excluded_despite_exact_label(self):
        p=self.report();p['offers'][1]['units_per_pack']=10
        attach(self.st,p)
        self.assertFalse(self.item(self.iid)['team_study']['market']['corroborated'])

    def test_strategic_findings_saved_without_auto_approval(self):
        p=self.report();p['strategic_assessment']={'summary':'Verificar compra antes de avançar.',
            'facts':['Duas ofertas consultadas.'],'inferences':['Preço pode depender de condições.'],
            'missing_data':['Frete'],'opportunities':[],'absence_interpretation':'not_assessed'}
        attach(self.st,p)
        result=self.item(self.iid)['team_study']
        self.assertEqual(result['strategic_assessment']['summary'],'Verificar compra antes de avançar.')
        self.assertIsNone(result['manager_review']);self.assertFalse(result['write_enabled'])

    def test_review_requires_exact_report_and_revision(self):
        attach(self.st,self.report());it=self.item(self.iid);body={'id':self.iid,'team_study_id':it['team_study']['id'],'expected_revision':it['revision'],'decision':'validar_estrategia','comment':'Conferido'}
        out=review(self.st,body);self.assertFalse(out['erp_write']);self.assertEqual(self.item(self.iid)['team_study']['status'],'reviewed')
        with self.assertRaises(PanelError):review(self.st,dict(body,team_study_id='old'))

    def test_changed_input_stales_and_rejects_review(self):
        attach(self.st,self.report());it=self.item(self.iid);self.put(self.iid,cost=351);now=self.item(self.iid)
        self.assertTrue(public_alignment(now,self.clock.t)['stale'])
        with self.assertRaises(PanelError):review(self.st,{'id':self.iid,'team_study_id':it['team_study']['id'],'expected_revision':now['revision'],'decision':'validar_estrategia'})

    def test_no_overwrite_on_late_report(self):
        p=self.report();self.put(self.iid,cost=351)
        with self.assertRaises(PanelError):attach(self.st,p)
        self.assertNotIn('team_study',self.item(self.iid))

    def test_expired_report_cannot_be_approved(self):
        attach(self.st,self.report());it=self.item(self.iid);self.clock.advance(hours=49)
        with self.assertRaises(PanelError):review(self.st,{'id':self.iid,'team_study_id':it['team_study']['id'],'expected_revision':it['revision'],'decision':'nao_avancar'})

    def test_old_fixed_freight_report_requires_new_study_without_deleting_history(self):
        attach(self.st,self.report())
        it=self.item(self.iid);it['team_study']['schema']='team-study/v1'
        self.assertTrue(public_alignment(it,self.clock.t)['calculation_version_mismatch'])
        self.assertTrue(public_alignment(it,self.clock.t)['stale'])

    def test_team_cannot_replace_saved_manager_rates(self):
        cfg=self.report()['assumptions'];import store as sm
        self.put(self.iid,pricing=sm.calculate.pricing_engine.default_pricing('ML_CLASSICO'))
        p=self.report();p['assumptions']['rates_pct']['profit']=9
        with self.assertRaises(PanelError):attach(self.st,p)

    def configured(self, *, weight=None, disabled=None):
        import store as sm
        cfg=sm.calculate.pricing_engine.default_pricing('ML_CLASSICO')
        cfg['adjustment_pct']=40
        cfg['disabled_rates']=disabled or []
        fields={'cost':30,'pricing':cfg}
        if weight is not None:
            fields.update(weight_kg=weight,weight_source='Peso confirmado para este teste isolado')
        self.put(self.iid,**fields)
        p=self.report()
        p['assumptions']['rates_pct']=sm.calculate.pricing_engine.validate_pricing(cfg)['rates_pct']
        return p

    def test_disabled_rates_respected_by_strategy_and_calculation(self):
        p=self.configured(weight=.2,disabled=['ads','affiliates'])
        attach(self.st,p)
        report=self.item(self.iid)['team_study']
        self.assertEqual(report['finance']['expense_total_pct'],22)
        self.assertTrue(all(row['expense_breakdown']['ads']==0 and row['expense_breakdown']['affiliates']==0 for row in report['finance']['scenarios']))

    def test_table_uses_each_candidate_price_band_and_delta(self):
        p=self.configured(weight=.2)
        p['offers'][0]['price']=60
        p['offers'][1]['price']=82.17
        attach(self.st,p)
        finance=self.item(self.iid)['team_study']['finance']
        self.assertEqual(finance['shipping_mode'],'table_per_price')
        self.assertIsNone(finance['shipping'])
        low,high=finance['scenarios'][:2]
        self.assertEqual(low['shipping'],12.95)
        self.assertEqual(high['shipping'],12.95)
        self.assertEqual(low['contribution_amount'],-0.95)
        self.assertEqual(high['contribution_amount'],14.57)
        self.assertEqual(high['contribution_change_vs_first'],15.52)
        self.assertEqual(finance['break_even_price'],61.36)
        self.assertEqual(finance['target_margin_price'],66.08)
        self.assertEqual(high['discount_room_to_break_even'],20.81)
        self.assertEqual(high['discount_room_to_desired_margin'],16.09)
        self.assertTrue(any('Cálculo D12' in row['label'] for row in finance['scenarios']))
        self.assertTrue(any('Ajuste do gestor' in row['label'] for row in finance['scenarios']))

    def test_table_rejects_arbitrary_shipping_even_when_weight_missing(self):
        for weight in (None,.2):
            p=self.configured(weight=weight)
            p['assumptions']['shipping']=1
            with self.assertRaisesRegex(PanelError,'shipping=null'):attach(self.st,p)

    def test_unknown_table_shipping_preserves_bounds_without_inventing_weight(self):
        p=self.configured()
        attach(self.st,p)
        it=self.item(self.iid)
        finance=it['team_study']['finance']
        self.assertEqual(finance['shipping_mode'],'unknown')
        self.assertIsNone(it['input']['weight_kg'])
        self.assertTrue(all(s['shipping'] is None and s['contribution_amount'] is None for s in finance['scenarios']))
        self.assertEqual(finance['bounds_before_shipping']['break_even_price_lower_bound'],42.86)

    def test_sixty_offers_analyzed_without_exceeding_fifty_financial_scenarios(self):
        p=self.configured(weight=.2)
        sample=p['offers'][0]
        p['offers']=[]
        for number in range(60):
            offer=copy.deepcopy(sample)
            offer.update(seller='Loja '+str(number),price=100+number,
                         url=f'https://produto.mercadolivre.com.br/MLB-{1111111111+number}-teste-_JM')
            p['offers'].append(offer)
        attach(self.st,p)
        report=self.item(self.iid)['team_study']
        self.assertEqual(report['market']['distinct_sellers'],60)
        self.assertEqual(report['finance']['market_offers_analyzed'],60)
        self.assertLessEqual(len(report['finance']['scenarios']),50)
        self.assertTrue(report['finance']['scenarios_limited'])

    def test_relative_action_requires_confirmed_commercial_price_not_placeholder(self):
        p=self.report();p['recommendation'].update(action='increase',suggested_price=400)
        with self.assertRaisesRegex(PanelError,'preço comercial atual'):attach(self.st,p)
        p['current_commercial_price']={'price':.01,'source':'Preço base ERP','observed_at':iso(self.clock.t),
                                       'channel':'ML_CLASSICO','confirmed':True}
        with self.assertRaisesRegex(PanelError,'provisório'):attach(self.st,p)
        p['current_commercial_price']['price']=350
        attach(self.st,p)
        report=self.item(self.iid)['team_study']
        self.assertEqual(report['finance']['baseline_basis'],'confirmed_commercial_price')
        self.assertEqual(report['finance']['scenarios'][0]['price'],350)
        p=self.report();p['recommendation'].update(action='decrease',suggested_price=400)
        p['current_commercial_price']={'price':350,'source':'Lista MELI CLASSICO','observed_at':iso(self.clock.t),
                                       'channel':'ML_CLASSICO','confirmed':True}
        with self.assertRaisesRegex(PanelError,'contradiz'):attach(self.st,p)
