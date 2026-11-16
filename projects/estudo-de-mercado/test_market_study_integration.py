"""Regression integration: original calculator + explicitly separate study model."""
import copy
import json
import os
import tempfile
from pathlib import Path
import unittest
from datetime import datetime, timedelta, timezone
import calculate

NOW = datetime(2026, 10, 31, 21, 27, tzinfo=timezone.utc)
ISO = NOW.isoformat()


def offer(seller='Loja A', price=200, marketplace='ML', **extra):
    # URLs sintéticas coerentes com o canal; não representam páginas consultadas.
    host = {'ml': 'produto.mercadolivre.com.br', 'shopee': 'shopee.com.br', 'amazon': 'amazon.com.br'}.get(marketplace.casefold(), 'example.org')
    value = dict(title='Modelo exato novo', url=f'https://{host}/produto-sintetico', price=price,
                 shipping=None, seller=seller, matched=True, match_reason='Mesma marca, modelo, variante e unidade',
                 observed_at=ISO, available=True, conditional=False, marketplace=marketplace,
                 source_type='pagina', units_per_pack=1, condition='novo')
    value.update(extra)
    return value


def configured():
    entries = []
    values = {'commission': ('percent', .2), 'taxes': ('percent', .1),
              'ads': ('percent', 0), 'affiliates': ('percent', 0),
              'packaging': ('fixed', 2), 'seller_shipping': ('fixed', 10), 'fixed_fee': ('fixed', 0)}
    for code, (basis, value) in values.items():
        entries.append(dict(code=code, basis=basis, value=value, source='Hipótese sintética de regressão',
                            observed_at=ISO, valid_from=ISO, valid_until=(NOW+timedelta(days=1)).isoformat(), hypothesis=True))
    return dict(desired_margin=.1, positioning='Hipótese: faixa compatível com objetivo declarado', expenses=entries)


def item(**extra):
    value = dict(input_id='teste', title='Modelo exato novo', sku='X', cost=100, units_per_pack=1,
                 weight_kg=None, offers=[offer(), offer('Loja B', 220)], observed_at=ISO)
    value.update(extra)
    return value


def run(value, at=NOW):
    return calculate.process_item(value, 'ML_CLASSICO', set(), reference_at=at)


class Integration(unittest.TestCase):
    def test_invalid_seller_id_does_not_abort_two_item_cli_batch(self):
        for invalid in (123, '', None, [], {}, True, 'x' * 501):
            with self.subTest(seller_id=invalid), tempfile.TemporaryDirectory(dir=os.environ.get('PANEL_TEST_TMP')) as directory:
                source = Path(directory) / 'input.json'
                destination = Path(directory) / 'output.json'
                source.write_text(json.dumps(dict(channel='ML_CLASSICO', observed_at=ISO,
                    items=[item(input_id='bad-offer', offers=[offer(seller_id=invalid)]), item(input_id='valid')])), encoding='utf-8')
                self.assertEqual(calculate.run(str(source), str(destination)), 0)
                result = json.loads(destination.read_text(encoding='utf-8'))
                self.assertEqual(result['items_ok'], 2)
                self.assertEqual([r['input_id'] for r in result['items']], ['bad-offer', 'valid'])
                self.assertTrue(any('seller_id' in x['reason'] for x in result['items'][0]['exclusions']))
                self.assertFalse(result['write_enabled'])

    def test_conflicting_platform_and_host_are_excluded(self):
        for label, url in [('ML','https://amazon.com.br/item'),('Shopee','https://mercadolivre.com.br/item'),('ML','https://mercadolivre.com.br.example.org/item')]:
            with self.subTest(label=label, url=url):
                result = run(item(study=configured(), offers=[offer(url=url,marketplace=label),offer('Loja B',220,url=url,marketplace=label)]))
                self.assertEqual(result['market_reference']['channel_groups']['mercado_livre']['item_price_only']['distinct_sellers'], 0)
                self.assertIsNone(result['study_economics']['market_range']['median'])
                self.assertEqual(len(result['exclusions']), 2)

    def test_same_seller_with_and_without_id_has_one_vote(self):
        result = run(item(study=configured(), offers=[offer(seller_id='ML-1'),offer('  LOJA A ',220)]))
        group = result['market_reference']['channel_groups']['mercado_livre']
        self.assertEqual(group['item_price_only']['distinct_sellers'], 1)
        self.assertFalse(group['corroborated'])
        self.assertIsNone(result['study_economics']['suggested_study_range'])

    def test_provenance_does_not_invent_cost_date_or_shipping_weight(self):
        result = run(item(weight_kg=.5,weight_source='Hipótese legada',cost_source='Gestor'))
        provenance = result['study_provenance']
        self.assertIsNone(provenance['manager_cost']['observed_at'])
        self.assertEqual(provenance['manager_cost']['batch_processed_at'], ISO)
        self.assertIsNone(provenance['shipping_weight_kg'])
        self.assertIsNone(provenance['weight_source'])
        self.assertEqual(provenance['legacy_weight']['value'], .5)

    def test_invalid_erp_cost_is_visible_as_pending_comparison(self):
        for value in (0, -5, '12', True):
            with self.subTest(erp=value):
                result = run(item(olist={'cost':value}, study=configured()))
                self.assertIn('erp_cost_nonpositive_or_invalid', result['study_economics']['missing'])
                self.assertEqual(result['study_economics']['effective_cost'], 100)
                self.assertFalse(result['study_economics']['write_enabled'])

    def test_missing_expenses_does_not_invent_floor(self):
        result = run(item(cost=350, olist={'cost':398.75,'source':'Olist leitura','observed_at':ISO}))
        self.assertEqual(result['status'], 'ok')
        self.assertIsNone(result['study_economics']['break_even_price'])
        self.assertIsNone(result['study_economics']['suggested_study_range'])
        self.assertEqual(result['study_provenance']['erp_cost']['value'],398.75)
        self.assertEqual(result['study_economics']['costs']['manager'],350)
        self.assertFalse(result['write_enabled'])

    def test_hand_calculated_contribution(self):
        result = run(item(study=configured()))['study_economics']
        self.assertEqual(result['break_even_price'],160)
        self.assertEqual(result['target_margin_price'],186.67)
        self.assertEqual(result['max_purchase_cost_range'],{'min':108.0,'max':120.0})
        self.assertEqual(result['market_range']['median'],210)
        self.assertFalse(result['economics_validated'])
        self.assertFalse(result['approval_ready'])
        self.assertIsNone(result['recommended_price'])

    def test_retail_is_not_mercado_livre(self):
        result = run(item(study=configured(), offers=[offer(marketplace='varejista'),offer('Loja B',220,marketplace='varejista')]))
        self.assertTrue(result['market_reference']['channel_groups']['lojas_proprias']['corroborated'])
        self.assertIsNone(result['study_economics']['market_range']['median'])
        self.assertIsNone(result['study_economics']['suggested_study_range'])

    def test_shopee_does_not_aggregate_amazon_into_its_range(self):
        value=item(study=configured(), offers=[offer(marketplace='Shopee'),offer('Loja B',220,marketplace='Shopee'),offer('Amazon C',999,marketplace='Amazon')])
        result=calculate.process_item(value,'SHOPEE_V2',set(),reference_at=NOW)['study_economics']
        self.assertEqual(result['market_range']['median'],210)
        self.assertEqual(result['market_range']['distinct_sellers'],2)
        self.assertEqual(result['market_range']['max'],220)

    def test_buyer_shipping_never_becomes_seller_expense(self):
        a = run(item(study=configured()))['study_economics']
        b = run(item(study=configured(), offers=[offer(shipping=999),offer('Loja B',220,shipping=0)]))['study_economics']
        self.assertEqual(a,b)

    def test_conditional_payment_and_limits_excluded(self):
        result=run(item(offers=[offer(payment_type='Pix'),offer('Loja B',promotion_limit='mínimo 3 unidades')]))
        self.assertEqual(result['market_reference']['strong_offers_count'],0)
        self.assertEqual(len(result['exclusions']),2)

    def test_inaccessible_and_used_are_not_strong(self):
        for extra in ({'page_status':'404'},{'condition':'usado'},{'source_type':'snippet'},{'available':None}):
            with self.subTest(extra=extra):
                result=run(item(offers=[offer(**extra)]))
                self.assertEqual(result['market_reference']['strong_offers_count'],0)

    def test_one_legal_seller_one_vote(self):
        result=run(item(offers=[offer(seller_id='empresa-a'),offer('Site B',300,seller_id='empresa-a'),offer('Empresa C',220,seller_id='empresa-c')]))
        stats=result['market_reference']['strong_all']
        self.assertEqual(stats['distinct_sellers'],2)
        self.assertEqual(stats['median_price'],235)
        self.assertEqual(stats['min_price'],220)
        self.assertEqual(stats['max_price'],250)

    def test_market_observation_not_renewed(self):
        value=item(study=configured())
        result=run(value,NOW+timedelta(hours=49))
        self.assertEqual(result['market_reference']['strong_offers_count'],0)
        self.assertEqual(result['offers'][0]['observed_at'],ISO)

    def test_component_subtotal_not_free_kit(self):
        study={'components':[dict(sku='101809',title='Garen TX Max preto',quantity=2,unit_cost=12.34,source='Olist leitura',observed_at=ISO)],'additional_costs':[]}
        result=run(item(cost=24.68,units_per_pack=2,olist={'cost':0},study=study,offers=[]))
        self.assertEqual(result['study_economics']['cost_composition']['computed_cost'],24.68)
        self.assertEqual(result['study_provenance']['erp_cost']['value'],0)
        self.assertEqual(result['study_economics']['costs']['erp'],0)
        self.assertEqual(result['study_economics']['effective_cost'],24.68)
        self.assertIsNone(result['study_economics']['target_margin_price'])

    def test_incomplete_components_do_not_turn_missing_extras_into_zero(self):
        study={'components':[dict(sku='101809',title='Garen TX Max preto',quantity=2,unit_cost=12.34,source='Olist leitura',observed_at=ISO)]}
        result=run(item(cost=24.68,units_per_pack=2,olist={'cost':0},study=study,offers=[]))['study_economics']
        self.assertEqual(result['cost_composition']['components_total'],24.68)
        self.assertFalse(result['cost_composition']['complete'])
        self.assertIsNone(result['cost_composition']['computed_cost'])
        self.assertIsNone(result['break_even_price'])

    def test_captured_window_is_evidence_not_fabricated_offer_date(self):
        value=offer(observed_at=None,captured_at=ISO,captured_at_source='registro_de_execucao',price_card_total=210)
        result=run(item(offers=[value]))
        self.assertEqual(result['offers'][0]['captured_at'],ISO)
        self.assertEqual(result['offers'][0]['price_card_total'],210)
        self.assertIsNone(result['offers'][0]['observed_at'])
        self.assertEqual(result['market_reference']['strong_offers_count'],0)

    def test_bad_study_isolated_to_item(self):
        self.assertEqual(run(item(study={'desired_margin':True}))['status'],'erro')
        self.assertEqual(run(item())['status'],'ok')

    def test_secrets_in_extended_offer_fields_filtered(self):
        result=run(item(offers=[offer(token='secret', evidence_note='Página lida',buyer_shipping=None)]))
        self.assertNotIn('token',result['offers'][0])
        self.assertEqual(result['offers'][0]['evidence_note'],'Página lida')


if __name__ == '__main__': unittest.main()
