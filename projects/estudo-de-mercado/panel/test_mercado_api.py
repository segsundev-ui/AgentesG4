import unittest
import urllib.error
from unittest.mock import patch
import mercado_api
from mercado_api import discover, classify_identity


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.cooldown=patch.object(mercado_api,'_rate_limit_until',0.0)
        self.cooldown.start();self.addCleanup(self.cooldown.stop)
    def test_only_public_identity_and_read_endpoint(self):
        calls=[]
        def get(path):
            calls.append(path)
            return {'results':[{'id':'MLB123','name':'Huawei AP361 referência','attributes':[{'id':'BRAND','value_name':'Marca'}],'price':100}]}
        report=discover({'title':'Huawei AP361','cost':200},get)
        self.assertTrue(report['connected'])
        self.assertNotIn('200',calls[0])
        self.assertTrue(calls[0].startswith('/products/search?'))
        self.assertFalse(report['candidates'][0]['price_is_offer'])
        self.assertNotIn('price',report['candidates'][0])
        self.assertIn('não inferida',report['credential_owner'])

    def test_denial_is_limitation_not_offer(self):
        def denied(path):raise urllib.error.HTTPError(path,403,'denied',{},None)
        report=discover({'title':'Huawei AP361'},denied)
        self.assertFalse(report['connected'])
        self.assertTrue(report['api_error'])
        self.assertEqual(report['candidates'],[])
        self.assertIn('403',report['limitations'][0])

    def test_internal_sku_not_searched(self):
        report=discover({'sku':'123'},lambda path:self.fail('Não deve consultar'))
        self.assertEqual(report['candidates'],[])

    def test_rate_limit_is_explained_without_claiming_auth_failure(self):
        def limited(path):raise urllib.error.HTTPError(path,429,'rate limited',{},None)
        report=discover({'title':'Huawei AP361'},limited)
        self.assertTrue(report['api_error'])
        self.assertIn('429',report['limitations'][0])
        self.assertIn('Aguarde',report['limitations'][0])
        followup=discover({'title':'Outro item'},lambda path:self.fail('Não consultar durante a pausa'))
        self.assertTrue(followup['api_error'])
        self.assertIn('429',followup['limitations'][0])

    def test_selling_prices_are_read_from_catalog_listings(self):
        def get(path):
            if path.startswith('/products/search?'):
                return {'results':[{'id':'MLB123','name':'Huawei AP361','attributes':[]}]}
            self.assertEqual(path,'/products/MLB123/items?limit=10')
            return {'results':[{'item_id':'MLB999','seller_id':10,'price':302,'currency_id':'BRL','condition':'new'},
                               {'item_id':'MLB998','seller_id':11,'price':1,'currency_id':'USD','condition':'new'}]}
        report=discover({'title':'Huawei AP361','cost':200},get)
        self.assertEqual(len(report['offers']),1)
        self.assertEqual(report['offers'][0]['price'],302)
        self.assertNotIn('cost',report['offers'][0])

    def test_partial_failure_preserves_observed_offers(self):
        def get(path):
            if path.startswith('/products/search?'):
                return {'results':[{'id':'MLB123','name':'Huawei AP361','attributes':[]},
                                   {'id':'MLB124','name':'Huawei AP361','attributes':[]}]}
            if 'MLB124' in path:raise urllib.error.HTTPError(path,404,'not found',{},None)
            return {'results':[{'item_id':'MLB999','seller_id':10,'price':302,'currency_id':'BRL','condition':'new'}]}
        report=discover({'title':'Huawei AP361'},get)
        self.assertTrue(report['partial'])
        self.assertTrue(report['api_error'])
        self.assertEqual(report['offers'][0]['price'],302)
        self.assertTrue(any('404' in message for message in report['limitations']))


class IdentityTests(unittest.TestCase):
    def test_iphone_capacity_must_match_and_multiple_variants_stay_unverified(self):
        wanted={'title':'iPhone 15 128 GB','units_per_pack':1}
        base=dict(BRAND='Apple',MODEL='iPhone 15',UNITS_PER_PACK=1)
        wrong=classify_identity(wanted,self.candidate('iPhone 15 248 GB',**base,INTERNAL_MEMORY='248 GB'))
        self.assertEqual(wrong['identity_match'],'similar')
        self.assertIn('248 GB',' '.join(wrong['differences']))
        ambiguous=classify_identity(wanted,self.candidate('iPhone 15 128/248 GB',**base,INTERNAL_MEMORY='128 GB'))
        self.assertEqual(ambiguous['identity_match'],'unverified')
        self.assertIn('storage',ambiguous['missing_fields'])
        correct=classify_identity(wanted,self.candidate('iPhone 15 128 GB',**base,INTERNAL_MEMORY='128 GB'))
        self.assertEqual(correct['identity_match'],'exact')

    def test_minipa_hyphenated_model_and_gtin_search_precede_full_title(self):
        paths=[]
        def get(path):
            paths.append(path)
            if path.startswith('/products/search?'):
                return {'results':[self.candidate('Alicate Minipa ET-3122B',BRAND='Minipa',MODEL='ET-3122B',UNITS_PER_PACK=1),
                                   dict(self.candidate('Alicate Minipa ET3200',BRAND='Minipa',MODEL='ET3200',UNITS_PER_PACK=1),id='MLB321')]}
            return {'results':[]}
        report=discover({'title':'Alicate Amperímetro Minipa ET-3200','units_per_pack':1,
                         'specifications':'Marca: Minipa\nEAN: 7893179600712'},get)
        self.assertIn('product_identifier=7893179600712',paths[0])
        self.assertIn('q=Minipa+ET-3200',paths[1])
        self.assertEqual(report['candidates'][0]['id'],'MLB321')
        self.assertEqual(report['candidates'][0]['identity_match'],'exact')

    def test_tx_max_kit_with_tx_car_is_not_same_model_context(self):
        wanted={'title':'Kit 2 Controles Remotos Garen TX Max','units_per_pack':2}
        candidate=self.candidate('Kit 2 Controles Garen TX MAX + TX CAR',BRAND='Garen',MODEL='TX MAX',UNITS_PER_PACK=2)
        row=classify_identity(wanted,candidate)
        self.assertEqual(row['identity_match'],'similar')
        self.assertIn('TXCAR',' '.join(row['differences']))

    def candidate(self, title='Huawei AP361', **attributes):
        return {'id':'MLB123','name':title,'attributes':[
            {'id':key,'value_name':str(value)} for key,value in attributes.items()]}

    def identity(self, **values):
        return dict(title='Huawei AP361',brand='Huawei',model='AP361',units_per_pack=1,**values)

    def test_exact_requires_core_proof_but_is_not_commercial_baseline(self):
        row=classify_identity(self.identity(),self.candidate(BRAND='Huawei',MODEL='AP361',UNITS_PER_PACK=1))
        self.assertEqual(row['identity_match'],'exact')
        self.assertFalse(row['baseline_eligible'])
        self.assertEqual(row['differences'],[])
        self.assertTrue(all(x['status']=='match' for x in row['evidence']))

    def test_missing_brand_or_pack_is_not_equality(self):
        row=classify_identity(self.identity(),self.candidate())
        self.assertEqual(row['identity_match'],'unverified')
        self.assertIn('brand',row['missing_fields'])
        self.assertIn('quantity',row['missing_fields'])

    def test_other_brand_is_similar_even_if_model_and_price_match(self):
        row=classify_identity(self.identity(),self.candidate(BRAND='Outra',MODEL='AP361',UNITS_PER_PACK=1))
        self.assertEqual(row['identity_match'],'similar')
        self.assertTrue(any('marca' in x for x in row['differences']))
        self.assertIn('não comprovam qualidade',row['quality_note'])

    def test_same_brand_different_model_is_similar(self):
        row=classify_identity(self.identity(),self.candidate('Huawei AP362',BRAND='Huawei',MODEL='AP362',UNITS_PER_PACK=1))
        self.assertEqual(row['identity_match'],'similar')
        self.assertTrue(any('modelo' in x for x in row['differences']))

    def test_current_and_poles_are_critical(self):
        wanted={'title':'Disjuntor JNG 10 A monopolar','brand':'JNG','model':'DZ','units_per_pack':1}
        actual=self.candidate('Disjuntor JNG 16 A tripolar',BRAND='JNG',MODEL='DZ',UNITS_PER_PACK=1)
        row=classify_identity(wanted,actual)
        self.assertEqual(row['identity_match'],'similar')
        self.assertTrue(any('corrente' in x for x in row['differences']))
        self.assertTrue(any('polos' in x for x in row['differences']))

    def test_decimal_current_not_confused_with_integer(self):
        wanted={'title':'Disjuntor JNG 1,6 A','brand':'JNG','model':'DZ','units_per_pack':1}
        row=classify_identity(wanted,self.candidate('Disjuntor JNG 16 A',BRAND='JNG',MODEL='DZ',UNITS_PER_PACK=1))
        self.assertTrue(any('corrente' in x for x in row['differences']))

    def test_kit_quantity_not_normalized_to_single_unit(self):
        wanted={'title':'Kit 5 Huawei AP361','brand':'Huawei','model':'AP361','units_per_pack':5}
        row=classify_identity(wanted,self.candidate('Huawei AP361 unidade',BRAND='Huawei',MODEL='AP361'))
        self.assertEqual(row['identity_match'],'similar')
        self.assertTrue(any('quantidade' in x for x in row['differences']))

    def test_input_default_quantity_cannot_override_kit_title(self):
        wanted={'title':'Kit 5 Huawei AP361','brand':'Huawei','model':'AP361','units_per_pack':1}
        row=classify_identity(wanted,self.candidate('Huawei AP361 unidade',BRAND='Huawei',MODEL='AP361',UNITS_PER_PACK=1))
        self.assertEqual(row['identity_match'],'unverified')
        self.assertTrue(any(e['status']=='conflict' and e['source'].startswith('input:') for e in row['evidence']))

    def test_catalog_quantity_cannot_override_kit_title(self):
        row=classify_identity(self.identity(),self.candidate('Kit 5 Huawei AP361',BRAND='Huawei',MODEL='AP361',UNITS_PER_PACK=1))
        self.assertEqual(row['identity_match'],'unverified')
        self.assertTrue(any(e['status']=='conflict' and e['source'].startswith('catalog:') for e in row['evidence']))

    def test_title_version_and_missing_accessories_block_exact(self):
        wanted={'title':'Huawei AP361 v2','brand':'Huawei','model':'AP361','units_per_pack':1,'accessories':'Fonte PoE'}
        row=classify_identity(wanted,self.candidate('Huawei AP361 v1',BRAND='Huawei',MODEL='AP361',UNITS_PER_PACK=1))
        self.assertEqual(row['identity_match'],'similar')
        self.assertIn('accessories',row['missing_fields'])
        self.assertTrue(any('versão' in x for x in row['differences']))

    def test_title_only_model_is_not_sufficient(self):
        row=classify_identity({'title':'Huawei AP361'},self.candidate('Huawei AP361',BRAND='Huawei'))
        self.assertEqual(row['identity_match'],'unverified')
        self.assertFalse(row['baseline_eligible'])

    def test_unspecified_target_version_does_not_confirm_competitor_variant(self):
        row=classify_identity(self.identity(),self.candidate('Huawei AP361 v2',BRAND='Huawei',MODEL='AP361',UNITS_PER_PACK=1))
        self.assertEqual(row['identity_match'],'unverified')
        self.assertIn('version',row['missing_fields'])
        self.assertEqual(row['comparison_group'],'same_model')
        self.assertFalse(row['baseline_eligible'])

    def test_same_model_requires_both_brand_and_model_proof(self):
        row=classify_identity(self.identity(),self.candidate('Huawei AP361',MODEL='AP361',UNITS_PER_PACK=1))
        self.assertEqual(row['comparison_group'],'incomplete')
        row=classify_identity(self.identity(),self.candidate('Huawei AP362',BRAND='Huawei',MODEL='AP362',UNITS_PER_PACK=1))
        self.assertEqual(row['comparison_group'],'similar')

    def test_breaker_curve_is_a_critical_difference(self):
        wanted={'title':'Disjuntor JNG DZ47 10 A Curva C monopolar','brand':'JNG','model':'DZ47','units_per_pack':1}
        row=classify_identity(wanted,self.candidate('Disjuntor JNG DZ47 10 A Curva B monopolar',BRAND='JNG',MODEL='DZ47',UNITS_PER_PACK=1))
        self.assertEqual(row['identity_match'],'similar')
        self.assertTrue(any('curva' in x for x in row['differences']))

    def test_buttons_and_frequency_must_match(self):
        wanted={'title':'Controle Garen TXMAX 2 botões 433,92 MHz','brand':'Garen','model':'TXMAX','units_per_pack':1}
        actual=self.candidate('Controle Garen TXMAX 4 botões 315MHz',BRAND='Garen',MODEL='TXMAX',UNITS_PER_PACK=1)
        row=classify_identity(wanted,actual)
        self.assertEqual(row['identity_match'],'similar')
        self.assertTrue(any('botões' in x for x in row['differences']))
        self.assertTrue(any('frequência' in x for x in row['differences']))

    def test_missing_control_discriminants_cannot_be_exact(self):
        wanted={'title':'Controle Garen TXMAX 2 botões 433,92 MHz','brand':'Garen','model':'TXMAX','units_per_pack':1}
        row=classify_identity(wanted,self.candidate('Controle Garen TXMAX',BRAND='Garen',MODEL='TXMAX',UNITS_PER_PACK=1))
        self.assertEqual(row['identity_match'],'unverified')
        self.assertIn('buttons',row['missing_fields'])
        self.assertIn('frequency_mhz',row['missing_fields'])

    def test_frequency_units_and_curve_attribute_normalized(self):
        wanted={'title':'Controle Garen TXMAX 2 botões 433,92 MHz','brand':'Garen','model':'TXMAX','units_per_pack':1}
        row=classify_identity(wanted,self.candidate('Controle Garen TXMAX',BRAND='Garen',MODEL='TXMAX',UNITS_PER_PACK=1,
                                                 NUMBER_OF_BUTTONS=2,FREQUENCY='0.43392 GHz'))
        self.assertEqual(row['identity_match'],'exact')
        wanted={'title':'Disjuntor JNG DZ47 Curva C','brand':'JNG','model':'DZ47','units_per_pack':1}
        row=classify_identity(wanted,self.candidate('Disjuntor JNG DZ47',BRAND='JNG',MODEL='DZ47',UNITS_PER_PACK=1,TRIPPING_CURVE='C'))
        self.assertEqual(row['identity_match'],'exact')

    def test_connection_mismatch_or_unknown_prevents_exact(self):
        wanted={'title':'Carregador Livoltek ABC123 Tipo 2','brand':'Livoltek','model':'ABC123','units_per_pack':1}
        row=classify_identity(wanted,self.candidate('Carregador Livoltek ABC123 Tipo 1',BRAND='Livoltek',MODEL='ABC123',UNITS_PER_PACK=1))
        self.assertEqual(row['identity_match'],'similar')
        self.assertTrue(any('conexões' in x for x in row['differences']))
        row=classify_identity(wanted,self.candidate('Carregador Livoltek ABC123',BRAND='Livoltek',MODEL='ABC123',UNITS_PER_PACK=1))
        self.assertEqual(row['identity_match'],'unverified')

    def test_classification_reaches_offers_and_different_models_remain_context(self):
        def get(path):
            if path.startswith('/products/search?'):
                return {'results':[self.candidate('Huawei AP362',BRAND='Huawei',MODEL='AP362',UNITS_PER_PACK=1)]}
            return {'results':[{'item_id':'MLB999','seller_id':10,'price':300,'currency_id':'BRL','condition':'new'}]}
        report=discover(self.identity(),get)
        self.assertEqual(report['offers'][0]['identity_match'],'similar')
        self.assertFalse(report['offers'][0]['baseline_eligible'])
        self.assertEqual(report['offers'][0]['reference_rank'],2)

    def test_nonfinite_price_never_becomes_offer(self):
        def get(path):
            if path.startswith('/products/search?'):
                return {'results':[self.candidate(BRAND='Huawei',MODEL='AP361',UNITS_PER_PACK=1)]}
            return {'results':[{'item_id':'MLB999','seller_id':10,'price':float('inf'),'currency_id':'BRL','condition':'new'}]}
        self.assertEqual(discover(self.identity(),get)['offers'],[])
