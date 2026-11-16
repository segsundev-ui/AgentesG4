"""Contrato comercial novo, isolado do ajuste histórico."""
import copy
import unittest
from engine.pricing_spreadsheet import commercial_default_pricing, evaluate_pricing, validate_pricing

class CommercialPricing(unittest.TestCase):
    def config(self):
        p=commercial_default_pricing('ML_CLASSICO')
        p.update(shipping_mode='manual',manual_shipping=20,manual_shipping_source='Exemplo isolado')
        return p
    def result(self,p):
        return evaluate_pricing({'cost':100,'pricing':p},'ML_CLASSICO')
    def test_discount_does_not_reduce_revenue_or_gain(self):
        p=self.config(); before=copy.deepcopy(p)
        a=self.result(p)
        self.assertEqual((a['calculated_price'],a['adjusted_price'],a['commercial_list_price']), (184.62,184.62,307.69))
        self.assertEqual(a['calculated_gain'],9.23)
        self.assertEqual(a['margin_after_adjustment_pct'],5)
        p['promotion_discount_pct']=0;b=self.result(p)
        for key in ['calculated_price','adjusted_price','calculated_gain','contribution_after_adjustment','margin_after_adjustment_pct']:
            self.assertEqual(a[key],b[key])
        self.assertEqual(before['promotion_discount_pct'],40)
    def test_reject_mixed_semantics_and_invalid_discounts(self):
        for value in [-1,100,True,float('nan')]:
            p=self.config();p['promotion_discount_pct']=value
            with self.assertRaises(ValueError):validate_pricing(p)
        p=self.config();p['adjustment_pct']=40
        with self.assertRaises(ValueError):validate_pricing(p)
    def test_both_channels_and_independent_defaults(self):
        a=commercial_default_pricing('ML_CLASSICO');b=commercial_default_pricing('ML_PREMIUM')
        self.assertEqual(a['rates_pct']['commission'],12)
        self.assertEqual(b['rates_pct']['commission'],17)
        self.assertEqual((a['adjustment_pct'],b['promotion_discount_pct']),(0,40))
        self.assertEqual(validate_pricing(b)['promotion_discount_pct'],40)
