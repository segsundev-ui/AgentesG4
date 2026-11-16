from test_panel import Base
from store import PanelError
from olist_plan import save_draft

class PlanTests(Base):
    def test_kit_variations_draft_uses_full_price_and_cannot_execute(self):
        item=self.st.create_item({'input':{'sku':'fixture','title':'Fixture','cost':200}})['item']
        receipt=save_draft(self.st,{'id':item['id'],'expected_revision':1,'operation':'create','product_type':'kit_variations','final_price':350,'discount_pct':30,'components':'A;2','variations':'B;kit;cor azul'})
        p=receipt['plan']
        self.assertEqual(p['pricing']['list_price'],500)
        self.assertEqual(p['pricing']['price_list_name'],'MELI CLASSICO')
        self.assertFalse(p['approved']);self.assertFalse(p['erp_write'])
        self.assertEqual(p,self.item(item['id'])['olist_plan'])
    def test_changed_revision_rejects_plan(self):
        item=self.st.create_item({'input':{'title':'Fixture','cost':200}})['item']
        with self.assertRaises(PanelError):save_draft(self.st,{'id':item['id'],'expected_revision':0})
        self.assertNotIn('olist_plan',self.item(item['id']))
