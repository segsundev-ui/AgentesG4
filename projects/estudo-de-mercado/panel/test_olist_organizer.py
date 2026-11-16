from test_olist_execution import FakeAPI
from test_panel import Base
from olist_organizer import start

class OrganizerTests(Base):
    def setUp(self):
        super().setUp();self.api=FakeAPI()
        self.it=self.st.create_item({'input':{'sku':'SKU1','title':'Produto teste','cost':5}})['item']
    def run_organizer(self,proposal):
        return start(self.st,{'id':self.it['id'],'expected_revision':1,'instruction':'Faça kit com duas unidades'},self.api,
            runner=lambda *args:{'proposals':[proposal],'questions':[]})
    def test_free_sku_and_cost_checked_without_writes(self):
        self.run_organizer({'sku':'','title':'Kit 2 produtos','product_type':'kit','components':[{'sku':'SKU1','quantity':2}],'variations':[],'variation_axis':'','explanation':'Kit separado.'})
        job=self.item(self.it['id'])['olist_organizer'];p=job['proposals'][0]
        self.assertEqual(job['status'],'ready');self.assertFalse(p['found']);self.assertEqual(p['component_cost_total'],10)
        self.assertEqual(p['components'][0]['id'],1);self.assertEqual(self.api.writes,[])
    def test_existing_simple_is_identified_not_converted(self):
        self.run_organizer({'sku':'SKU1','title':'Kit 2 produtos','product_type':'kit','components':[{'sku':'SKU1','quantity':2}],'variations':[],'variation_axis':'','explanation':'Pedido do gestor.'})
        p=self.item(self.it['id'])['olist_organizer']['proposals'][0]
        self.assertEqual(p['operation'],'update');self.assertTrue(p['notes']);self.assertEqual(p['id'],1);self.assertEqual(self.api.writes,[])
    def test_organizer_schema_does_not_collect_commercial_description(self):
        from olist_organizer import schema
        self.assertNotIn('description',schema()['properties']['proposals']['items']['properties'])
    def test_equivalent_kit_with_different_sku_is_reused(self):
        self.api.products['SKU1']['descricao']='Access Point AP361'
        self.api.products['KITANTIGO']={'id':2,'sku':'KITANTIGO','descricao':'Kit AP361 antigo','tipo':'K','kit':[{'produto':{'id':1},'quantidade':2}]}
        pages=self.api.pages
        self.api.pages=lambda path:[self.api.products['KITANTIGO']] if path.startswith('/produtos?') else pages(path)
        self.run_organizer({'sku':'','title':'Kit 2 Access Points AP361','product_type':'kit','components':[{'sku':'SKU1','quantity':2}],'variations':[],'variation_axis':'','explanation':''})
        p=self.item(self.it['id'])['olist_organizer']['proposals'][0]
        self.assertEqual(p['sku'],'KITANTIGO');self.assertEqual(p['operation'],'update')
        self.assertEqual(p['units_per_pack'],2);self.assertEqual(self.api.writes,[])
