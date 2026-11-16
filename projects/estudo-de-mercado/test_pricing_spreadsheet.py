"""Testes independentes do perfil D12; stdlib, sem backend/rede."""
import copy
from decimal import Decimal, getcontext
import hashlib
import json
from pathlib import Path
import unittest

import calculate
p = calculate.pricing_engine


def item(**changes):
    data = {'input_id': 'x', 'title': 'Produto teste', 'cost': 7.12, 'weight_kg': 1,
            'weight_source': 'Ficha declarada', 'offers': [], 'pricing': p.default_pricing('ML_CLASSICO')}
    data.update(changes)
    return data


class TestPricingValidation(unittest.TestCase):
    def test_null_and_defaults_independent(self):
        self.assertIsNone(p.validate_pricing(None))
        a = p.default_pricing('ML_CLASSICO'); b = p.default_pricing('ML_CLASSICO')
        a['rates_pct']['commission'] = 90; a['disabled_rates'].append('ads')
        self.assertEqual(b['rates_pct']['commission'], 12)
        self.assertEqual(b['disabled_rates'], [])
        self.assertEqual(p.default_pricing('ML_PREMIUM')['rates_pct']['commission'], 17)
        with self.assertRaises(ValueError): p.default_pricing('SHOPEE')

    def test_malformed_profile(self):
        for raw in ([], True, 1, 'perfil', {}, {'profile': 'outro'}):
            with self.subTest(raw=raw), self.assertRaises(ValueError): p.validate_pricing(raw)

    def test_missing_rate_and_unknown_rate(self):
        for kind in ('missing', 'extra'):
            raw = p.default_pricing('ML_CLASSICO')
            if kind == 'missing': del raw['rates_pct']['taxes']
            else: raw['rates_pct']['unit'] = 1
            with self.assertRaises(ValueError): p.validate_pricing(raw)

    def test_bad_numeric_rate(self):
        for value in (True, False, -1, 100, float('nan'), float('inf'), '12%', '0', None, Decimal('12')):
            raw = p.default_pricing('ML_CLASSICO'); raw['rates_pct']['taxes'] = value
            with self.subTest(value=value), self.assertRaises(ValueError): p.validate_pricing(raw)

    def test_zero_explicit_and_sum(self):
        raw = p.default_pricing('ML_CLASSICO'); raw['rates_pct'] = dict.fromkeys(p.RATE_KEYS, 0)
        self.assertEqual(p.validate_pricing(raw)['rates_pct'], raw['rates_pct'])
        raw['rates_pct']['commission'] = 99; raw['rates_pct']['taxes'] = 1
        with self.assertRaises(ValueError): p.validate_pricing(raw)

    def test_adjustment_limits(self):
        for value in (-100, -101, 1001, True, '11%', float('nan'), float('-inf')):
            raw = p.default_pricing('ML_CLASSICO'); raw['adjustment_pct'] = value
            with self.subTest(value=value), self.assertRaises(ValueError): p.validate_pricing(raw)
        for value in (-99.99, 0, 1000):
            raw = p.default_pricing('ML_CLASSICO'); raw['adjustment_pct'] = value
            self.assertEqual(p.validate_pricing(raw)['adjustment_pct'], value)

    def test_disabled_validation_and_normalization(self):
        raw = p.default_pricing('ML_CLASSICO'); raw['disabled_rates'] = ['ads','profit']
        snapshot = copy.deepcopy(raw); got = p.validate_pricing(raw)
        self.assertEqual(raw, snapshot)
        self.assertEqual(got['rates_pct']['ads'], 0)
        self.assertEqual(got['rates_pct']['profit'], 0)
        for value in (['ads','ads'], ['bad'], [True], 'ads', None):
            raw['disabled_rates'] = value
            with self.subTest(value=value), self.assertRaises(ValueError): p.validate_pricing(raw)

    def test_shipping_validation(self):
        for value in (-1, 1000001, True, '10 BRL', float('nan'), float('inf')):
            raw = p.default_pricing('ML_CLASSICO'); raw['manual_shipping'] = value
            with self.subTest(value=value), self.assertRaises(ValueError): p.validate_pricing(raw)
        raw = p.default_pricing('ML_CLASSICO'); raw['shipping_mode'] = 'manual'
        with self.assertRaises(ValueError): p.validate_pricing(raw)
        raw['manual_shipping'] = 0
        with self.assertRaises(ValueError): p.validate_pricing(raw)
        raw['manual_shipping_source'] = 'Cotação declarada'
        self.assertEqual(p.validate_pricing(raw)['manual_shipping'], 0)

    def test_source_safety(self):
        for text in ('x'*301, 'origem\nextra', 'origem\x00', 'token=secreto', 'Bearer abc', 'https://u:pw@host/x', 'senha: abc'):
            for field in ('parameter_source','manual_shipping_source'):
                raw = p.default_pricing('ML_CLASSICO'); raw[field] = text
                with self.subTest(field=field,text=text), self.assertRaises(ValueError): p.validate_pricing(raw)
        raw['parameter_source'] = 'Fonte normal'; raw['manual_shipping_source'] = ''; raw['password'] = 'abc'
        with self.assertRaises(ValueError): p.validate_pricing(raw)


class TestPricingCalculation(unittest.TestCase):
    def test_spreadsheet_examples(self):
        for cost, price, adjusted, base in ((7.12,33.18,29.53,55.31), (350,576.08,512.71,960.13)):
            with self.subTest(cost=cost):
                result = p.evaluate_pricing(item(cost=cost), 'ML_CLASSICO')
                self.assertEqual(result['status'], 'ready')
                self.assertEqual(result['calculated_price'], price)
                self.assertEqual(result['adjusted_price'], adjusted)
                self.assertEqual(result['base_price'], base)
                json.dumps(result, allow_nan=False)

    def test_adjust_positive_negative_no_intermediate_rounding(self):
        raw = p.default_pricing('ML_CLASSICO'); raw['adjustment_pct'] = 11
        result = p.evaluate_pricing(item(pricing=raw), 'ML_CLASSICO')
        self.assertEqual(result['adjusted_price'], 36.83)
        self.assertGreater(result['margin_after_adjustment_pct'], 5)
        raw['adjustment_pct'] = -11
        self.assertEqual(p.evaluate_pricing(item(pricing=raw), 'ML_CLASSICO')['adjusted_price'], 29.53)

    def test_negative_margin_and_band_recheck(self):
        raw = p.default_pricing('ML_CLASSICO'); raw['adjustment_pct'] = -90
        result = p.evaluate_pricing(item(pricing=raw), 'ML_CLASSICO')
        self.assertLess(result['margin_after_adjustment_pct'], 0)
        self.assertTrue(any('negativa' in w for w in result['warnings']))
        self.assertTrue(any('mudou o frete' in w for w in result['warnings']))
        self.assertEqual(result['shipping_used'], 14.45)
        self.assertEqual(result['adjusted_shipping_used'], 1.66)

    def test_finalized_freight_rules_and_full_price(self):
        raw = p.default_pricing('ML_CLASSICO')
        raw.update(adjustment_pct=40, rates_pct=dict(commission=12, taxes=8, ads=5, affiliates=0, packaging=2, profit=2))
        result = p.evaluate_pricing(item(cost=15.38, weight_kg=.3, pricing=raw), 'ML_CLASSICO')
        self.assertEqual((result['shipping_used'],result['calculated_price'],result['commercial_list_price']),
                         (12.95,39.90,66.50))
        raw.update(free_shipping=False,fixed_fee=1)
        result = p.evaluate_pricing(item(cost=15.38, weight_kg=.3, pricing=raw), 'ML_CLASSICO')
        self.assertEqual((result['shipping_used'],result['calculated_price']), (6.85,32.72))
        self.assertEqual(p.shipping_for_price(p._shipping_row(Decimal('.3')),Decimal(4)),Decimal(2))

    def test_weight_boundaries(self):
        for i, row in enumerate(p.SHIPPING_TABLE[1:], 1):
            boundary = row[0]-Decimal('.001')
            with self.subTest(weight=boundary):
                self.assertEqual(p._shipping_row(boundary), p.SHIPPING_TABLE[i-1][1:])
                self.assertEqual(p._shipping_row(boundary+Decimal('.000001')), row[1:])
        self.assertEqual(p._shipping_row(Decimal('1000')), p.SHIPPING_TABLE[-1][1:])

    def test_missing_weight_and_source_pending_no_study_inference(self):
        for changes in ({'weight_kg':None}, {'weight_source':None}, {'weight_source':' '},
                        {'weight_kg':None,'study':{'shipping_weight_kg':1,'weight_source':'ficha'}}):
            result = p.evaluate_pricing(item(**changes), 'ML_CLASSICO')
            self.assertEqual(result['status'], 'pending')
            self.assertIsNone(result['calculated_price'])
        self.assertIsNotNone(p.validate_pricing(item(weight_kg=None)['pricing']))

    def test_manual_dispenses_weight(self):
        raw = p.default_pricing('ML_CLASSICO')
        raw.update(shipping_mode='manual', manual_shipping=0, manual_shipping_source='Cotação gestor')
        result = p.evaluate_pricing(item(pricing=raw,weight_kg=None,weight_source=None), 'ML_CLASSICO')
        self.assertEqual(result['status'], 'ready')
        self.assertEqual(result['basis'], 'frete_manual')
        self.assertEqual(result['shipping_used'], 0)
        self.assertEqual(result['calculated_price'], 10.95)

    def test_invalid_item_numbers_and_unit(self):
        for field in ('cost','weight_kg'):
            for value in (-1,0,True,'1 kg',float('nan'),float('inf')):
                with self.subTest(field=field,value=value), self.assertRaises(ValueError):
                    p.evaluate_pricing(item(**{field:value}), 'ML_CLASSICO')
        for units in (0,-1,True,1.5,'2'):
            with self.assertRaises(ValueError): p.evaluate_pricing(item(units_per_pack=units), 'ML_CLASSICO')
        self.assertEqual(p.evaluate_pricing(item(units_per_pack=10), 'ML_CLASSICO')['calculated_price'], 33.18)

    def test_premium_adaptation_no_silent_rate_swap(self):
        classic = p.evaluate_pricing(item(), 'ML_PREMIUM')
        self.assertEqual(classic['calculated_price'], 33.18)
        self.assertEqual(classic['basis'], 'adaptacao_premium')
        premium = p.evaluate_pricing(item(pricing=p.default_pricing('ML_PREMIUM')), 'ML_PREMIUM')
        self.assertEqual(premium['calculated_price'], 35.95)

    def test_disabled_profit_and_locks(self):
        raw = p.default_pricing('ML_CLASSICO'); raw['disabled_rates'] = ['profit','ads']
        result = p.evaluate_pricing(item(pricing=raw), 'ML_CLASSICO')
        self.assertEqual(result['desired_margin_pct'], 0)
        self.assertEqual(result['parameters']['rates_pct']['ads'], 0)
        self.assertFalse(result['approval_ready']); self.assertFalse(result['write_enabled'])
        self.assertFalse(result['economics_validated']); self.assertIsNone(result['recommended_price'])

    def test_large_adjustment_has_no_commercial_list_price(self):
        raw = p.default_pricing('ML_CLASSICO'); raw['adjustment_pct'] = 1000
        result = p.evaluate_pricing(item(cost=10000, pricing=raw), 'ML_CLASSICO')
        self.assertEqual(result['status'], 'ready')
        self.assertIsNone(result['commercial_list_price'])
        self.assertIsNotNone(result['calculated_price'])

    def test_not_configured_no_import(self):
        data = item(); del data['pricing']
        result = p.evaluate_pricing(data, 'ML_CLASSICO')
        self.assertEqual(result['status'], 'not_configured')
        self.assertIsNone(result['parameters']); self.assertIsNone(result['calculated_price'])
        self.assertNotIn('pricing', data)

    def test_no_mutation_original_globals_or_context(self):
        before = copy.deepcopy({k:v for k,v in vars(calculate.motor).items() if not k.startswith('_') and isinstance(v,(list,dict))})
        precision = getcontext().prec; data = item(); snapshot = copy.deepcopy(data)
        p.evaluate_pricing(data, 'ML_CLASSICO')
        self.assertEqual(data, snapshot); self.assertEqual(getcontext().prec,precision)
        after = {k:v for k,v in vars(calculate.motor).items() if not k.startswith('_') and isinstance(v,(list,dict))}
        self.assertEqual(before, after)
        self.assertEqual(hashlib.sha256((Path(__file__).parent/'engine/motor_original.py').read_bytes()).hexdigest(),
                         'b009f4415a12e50491b415e39a4a6cd8e830dbc4b26a874d0e6fb3c7212ebe2f')

    def test_calculate_integration_and_isolated_error(self):
        valid = calculate.process_item(item(), 'ML_CLASSICO', set())
        self.assertEqual(valid['status'], 'ok')
        self.assertEqual(valid['spreadsheet_pricing']['calculated_price'], 33.18)
        raw = item(); raw['pricing']['rates_pct']['taxes'] = True
        invalid = calculate.process_item(raw, 'ML_CLASSICO', set())
        self.assertEqual(invalid['status'], 'erro')
        self.assertEqual(calculate.process_item(item(pricing=None), 'ML_CLASSICO', set())['spreadsheet_pricing']['status'], 'not_configured')


if __name__ == '__main__': unittest.main()
