from test_panel import Base
from initial_analysis import prepare

class InitialTests(Base):
    def test_new_product_does_not_enqueue_market_research(self):
        item=self.st.create_item({'input':{'title':'Produto identificado','cost':20}})['item']
        prepare(self.st,item['id'],lambda sku:self.fail('Não precisa consultar SKU'))
        self.assertEqual(self.st.read_state()['requests'],[])
        self.assertIn('Solicite a pesquisa',self.item(item['id'])['initial_analysis']['message'])
    def test_default_package_is_explicit_estimate(self):
        item=self.st.create_item({'input':{'title':'Produto identificado','cost':20}})['item']
        prepare(self.st,item['id'],lambda sku:self.fail('Não precisa consultar SKU'),enqueue=False)
        result=self.item(item['id'])
        self.assertEqual(result['input']['weight_kg'],0.3)
        self.assertIn('estimado',result['input']['weight_source'])
    def test_sku_lookup_preserves_cost_and_calculates(self):
        item=self.st.create_item({'input':{'sku':'102401','cost':6.87},'channel':'ML_CLASSICO'})['item']
        prepare(self.st,item['id'],lambda sku:{'verified':True,'found':True,'title':'Disjuntor 16 A Steck','weight_kg':0.1},enqueue=False)
        result=self.item(item['id'])
        self.assertEqual(result['input']['title'],'Disjuntor 16 A Steck')
        self.assertEqual(result['input']['cost'],6.87)
        self.assertTrue(result['input']['pricing'])
        self.assertIsNotNone(result['result'])
        self.assertEqual(result['initial_analysis']['stage'],'ready')
    def test_unknown_sku_reports_missing_identity(self):
        item=self.st.create_item({'input':{'sku':'unknown','cost':20}})['item']
        prepare(self.st,item['id'],lambda sku:{'verified':True,'found':False,'message':'SKU não encontrado'},enqueue=False)
        self.assertEqual(self.item(item['id'])['initial_analysis']['stage'],'needs_identity')
