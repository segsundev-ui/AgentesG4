import copy
import tempfile
import unittest
from pathlib import Path
from olist_gtin_lote import read_csv, endpoint, prepare, execute


class FakeAPI:
    def __init__(self):
        self.product = {'id': 1, 'sku': 'SKU1', 'descricao': 'Produto', 'gtin': '',
                        'situacao': 'I', 'kit': [{'idProduto': 22, 'quantidade': 2}], 'precos': {'preco': 10}}
        self.writes = 0
        self.timeout = False
    def verify(self): return {'connected': True}
    def find(self, sku): return copy.deepcopy(self.product) if sku == 'SKU1' else None
    def get(self, path): return copy.deepcopy(self.product)
    def request(self, method, path, body):
        self.writes += 1
        self.product['gtin'] = body['gtin']
        if self.timeout: raise TimeoutError('Resposta incerta')


class GTINTests(unittest.TestCase):
    def test_validation_preserves_leading_zeros(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / 'itens.csv'
            p.write_text('sku;gtin\nSKU1;07897221218825\n', encoding='utf8')
            self.assertEqual(read_csv(p)[0]['gtin'], '07897221218825')
            p.write_text('sku;gtin\nSKU1;7897221218826\n', encoding='utf8')
            with self.assertRaises(ValueError): read_csv(p)

    def test_duplicates_are_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / 'itens.csv'
            p.write_text('sku,gtin\nA,7897221218825\nB,7897221218825\n', encoding='utf8')
            with self.assertRaises(ValueError): read_csv(p)

    def test_existing_code_requires_explicit_replacement(self):
        api = FakeAPI(); api.product['gtin'] = '7897221218832'
        with self.assertRaises(ValueError): prepare(api, [{'sku': 'SKU1', 'gtin': '7897221218825'}])
        self.assertEqual(api.writes, 0)

    def test_child_route(self):
        self.assertEqual(endpoint({'id': 2, 'produtoPai': {'id': 1}}), '/produtos/1/variacoes/2')

    def test_uncertain_write_reconciles_without_repeating(self):
        api = FakeAPI(); api.timeout = True
        plan = prepare(api, [{'sku': 'SKU1', 'gtin': '7897221218825'}])
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(TimeoutError): execute(api, plan, Path(d))
            self.assertEqual(execute(api, plan, Path(d), reconcile=True)[0]['status'], 'conferido')
            self.assertEqual(api.writes, 1)
            self.assertEqual(api.product['situacao'], 'I')
            self.assertEqual(api.product['kit'], plan['entries'][0]['before']['kit'])

    def test_protected_change_stops_before_write(self):
        api = FakeAPI(); plan = prepare(api, [{'sku': 'SKU1', 'gtin': '7897221218825'}])
        api.product['precos']['preco'] = 11
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ValueError): execute(api, plan, Path(d))
        self.assertEqual(api.writes, 0)


if __name__ == '__main__': unittest.main()
