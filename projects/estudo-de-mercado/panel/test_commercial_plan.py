import unittest
from commercial_plan import preview

class CommercialTests(unittest.TestCase):
    def test_discount_grosses_up_list_without_increasing_revenue(self):
        for discount,full in [(20,437.50),(30,500),(40,583.33)]:
            p=preview(350,discount,'ML_CLASSICO')
            self.assertEqual(p['list_price'],full)
            self.assertEqual(p['revenue_before_fees'],350)
            self.assertEqual(p['price_list_name'],'MELI CLASSICO')
            self.assertFalse(p['erp_write'])
    def test_premium_does_not_use_classic_list(self):
        self.assertEqual(preview(350,30,'ML_PREMIUM')['price_list_name'],'MELI PREMIUM')
    def test_invalid_values_rejected(self):
        for final,discount in [(0,30),(350,100),(350,-1),('NaN',30),(350,'Infinity')]:
            with self.assertRaises(ValueError):preview(final,discount,'ML_CLASSICO')
