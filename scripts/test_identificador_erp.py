import unittest
from gerar_identificador_erp import prepare,digit,ORIGIN

class Identifiers(unittest.TestCase):
    def test_only_missing_and_idempotent(self):
        rows=[{'sku':'A','gtin':''},{'sku':'B','gtin':'7890000000000'}];registry={}
        out=prepare(rows,rows,registry,lambda n:123456)
        self.assertEqual([r['sku'] for r in out],['A'])
        self.assertEqual(out[0]['origin'],ORIGIN)
        self.assertEqual(out[0]['gtin'][-1],digit(out[0]['gtin'][:-1]))
        self.assertEqual(prepare(rows,rows,registry,lambda n:self.fail('Não gerar de novo')),out)
    def test_missing_snapshot_and_collision(self):
        with self.assertRaises(ValueError):prepare([{'sku':'A','gtin':''}],[],{})
        registry={'A':{'gtin':'1234567890128','origin':ORIGIN}}
        with self.assertRaises(ValueError):prepare([{'sku':'A','gtin':''}],
             [{'sku':'A','gtin':''},{'sku':'B','gtin':'1234567890128'}],registry)
