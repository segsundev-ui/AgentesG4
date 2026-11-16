import copy
from decimal import getcontext
import json
import unittest

from engine.pricing_strategy import evaluate_strategy


RATES = {'commission':12,'taxes':8,'ads':5,'affiliates':3,'packaging':2,'profit':5}


class StrategyTests(unittest.TestCase):
    def run_strategy(self, **kwargs):
        values={'cost':350,'rates_pct':RATES,'shipping':24.45,'candidate_prices':[576.08,512.71],'desired_margin_pct':5}
        values.update(kwargs)
        return evaluate_strategy(**values)

    def test_huawei_hypothetical_freight_exposes_loss_after_discount(self):
        out=self.run_strategy()
        self.assertEqual(out['expense_total_pct'],30)
        self.assertEqual(out['break_even_price'],534.93)
        self.assertEqual(out['target_margin_price'],576.08)
        a,b=out['scenarios']
        self.assertEqual(a['contribution_amount'],28.81)
        self.assertEqual(a['contribution_margin_pct'],5)
        self.assertEqual(a['discount_room_to_break_even'],41.15)
        self.assertEqual(a['discount_room_to_break_even_pct'],7.14)
        self.assertEqual(b['status'],'loss')
        self.assertEqual(b['contribution_amount'],-15.55)
        self.assertEqual(b['contribution_margin_pct'],-3.03)
        self.assertEqual(b['contribution_change_vs_first'],-44.36)
        self.assertEqual(b['price_increase_to_break_even'],22.22)
        self.assertEqual(b['max_purchase_cost_for_desired_margin'],308.81)

    def test_profit_is_not_expense_and_target_is_explicit(self):
        alt=dict(RATES,profit=70)
        self.assertEqual(self.run_strategy(rates_pct=alt),self.run_strategy())
        out=self.run_strategy(desired_margin_pct=10)
        self.assertEqual(out['target_margin_price'],624.08)
        self.assertFalse(out['scenarios'][0]['meets_desired_margin'])

    def test_no_freight_never_becomes_free(self):
        out=self.run_strategy(shipping=None)
        self.assertEqual(out['status'],'pending')
        self.assertIsNone(out['break_even_price'])
        for row in out['scenarios']:
            self.assertIsNone(row['contribution_amount'])
            self.assertIsNone(row['discount_room_to_break_even'])
            self.assertIsNone(row['max_purchase_cost_for_desired_margin'])
            self.assertGreater(row['variable_expenses'],0)

    def test_explicit_zero_freight_and_exact_break_even(self):
        out=self.run_strategy(cost=70,shipping=0,candidate_prices=[100],desired_margin_pct=0)
        self.assertEqual(out['break_even_price'],100)
        self.assertEqual(out['target_margin_price'],100)
        self.assertEqual(out['scenarios'][0]['status'],'break_even')
        self.assertEqual(out['scenarios'][0]['contribution_amount'],0)
        self.assertTrue(out['scenarios'][0]['meets_desired_margin'])

    def test_unknown_shipping_can_prove_loss_without_claiming_free_shipping(self):
        out=self.run_strategy(shipping=None,candidate_prices=[298.80,431.90,600])
        self.assertIsNone(out['break_even_price'])
        self.assertEqual(out['bounds_before_shipping']['break_even_price_lower_bound'],500)
        self.assertEqual(out['bounds_before_shipping']['target_margin_price_lower_bound'],538.46)
        low,high,possible=out['scenarios']
        self.assertEqual(low['status'],'definite_loss_before_shipping')
        self.assertEqual(high['bounds_before_shipping']['contribution_upper_bound'],-47.67)
        self.assertEqual(high['bounds_before_shipping']['margin_upper_bound_pct'],-11.04)
        self.assertTrue(high['bounds_before_shipping']['cannot_cover_cost_even_before_shipping'])
        self.assertEqual(high['bounds_before_shipping']['max_purchase_cost_for_desired_margin_upper_bound'],280.74)
        self.assertEqual(high['bounds_before_shipping']['max_shipping_for_desired_margin'],-69.27)
        self.assertIsNone(high['contribution_amount'])
        self.assertEqual(possible['status'],'pending')
        self.assertFalse(possible['bounds_before_shipping']['cannot_cover_cost_even_before_shipping'])
        self.assertEqual(possible['bounds_before_shipping']['max_shipping_for_desired_margin'],40)

    def test_gain_and_loss_relative_first_scenario(self):
        out=self.run_strategy(cost=100,shipping=0,candidate_prices=[200,220,180])
        a,b,c=out['scenarios']
        self.assertEqual(a['contribution_amount'],40)
        self.assertEqual(b['contribution_change_vs_first'],14)
        self.assertEqual(b['price_change_vs_first_pct'],10)
        self.assertEqual(c['contribution_change_vs_first'],-14)
        self.assertEqual(c['price_change_vs_first_pct'],-10)

    def test_purchase_cost_can_be_negative_no_feasibility_fabricated(self):
        row=self.run_strategy(shipping=100,candidate_prices=[10])['scenarios'][0]
        self.assertEqual(row['max_purchase_cost_for_desired_margin'],-93.5)
        self.assertFalse(row['nonnegative_purchase_cost_feasible'])

    def test_unknown_or_unattainable_target_does_not_hide_contribution(self):
        out=self.run_strategy(desired_margin_pct=None)
        self.assertIsNone(out['target_margin_price'])
        self.assertIsNotNone(out['scenarios'][0]['contribution_amount'])
        out=self.run_strategy(desired_margin_pct=70)
        self.assertFalse(out['target_margin_possible'])
        self.assertIsNone(out['target_margin_price'])
        self.assertFalse(out['scenarios'][0]['meets_desired_margin'])

    def test_validation(self):
        variants=[{'cost':True},{'cost':0},{'cost':float('nan')},{'shipping':-1},{'shipping':True},
                  {'shipping':float('inf')},{'rates_pct':{'commission':12}},
                  {'rates_pct':dict(RATES,unknown=1)},{'rates_pct':dict(RATES,ads=True)},
                  {'rates_pct':dict(RATES,commission=82)}, {'desired_margin_pct':100},
                  {'candidate_prices':[]},{'candidate_prices':[0]},{'candidate_prices':[True]},
                  {'candidate_prices':[float('nan')]},{'candidate_prices':[{'price':100,'fake':1}]},
                  {'candidate_prices':[{'price':100,'label':'a\nb'}]}]
        for value in variants:
            with self.subTest(value=value),self.assertRaises(ValueError):
                self.run_strategy(**value)

    def test_labels_and_no_mutation_and_json(self):
        rates=copy.deepcopy(RATES);prices=[{'price':576.08,'label':'Base da planilha'},{'price':512.71,'label':'Ajuste −11%'}]
        original=copy.deepcopy((rates,prices))
        out=self.run_strategy(rates_pct=rates,candidate_prices=prices)
        self.assertEqual(out['scenarios'][1]['label'],'Ajuste −11%')
        self.assertEqual((rates,prices),original)
        json.dumps(out,allow_nan=False)
        for flag in ('economics_validated','approval_ready','write_enabled'):
            self.assertFalse(out[flag])
        self.assertIsNone(out['recommended_price'])

    def test_local_decimal_context(self):
        context=getcontext();previous=context.prec
        try:
            context.prec=6
            self.assertEqual(self.run_strategy()['target_margin_price'],576.08)
            self.assertEqual(context.prec,6)
        finally:
            context.prec=previous


if __name__=='__main__':
    unittest.main()
