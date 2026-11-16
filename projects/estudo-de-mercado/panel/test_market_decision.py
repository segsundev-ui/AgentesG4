import calculate
from market_decision import decision, record
from store import PanelError
from test_panel import Base


class MarketDecisionTests(Base):
    def test_promotion_stays_separate_and_price_uses_channel_current_cost(self):
        profile=calculate.pricing_engine.default_pricing('ML_PREMIUM')
        profile.update(shipping_mode='manual',manual_shipping=10,
                       manual_shipping_source='Conferido',adjustment_pct=20)
        item=self.st.create_item({'input':{'title':'iPhone 15 128 GB','cost':100,'pricing':profile},
                                  'channel':'ML_PREMIUM'})['item']
        def offer(i,seller,price,condition='standard'):
            return record(self.st,{'id':item['id'],'expected_revision':1,'seller':seller,'price':price,
                                   'condition':condition,'same_variant':True,
                                   'url':f'https://produto.mercadolivre.com.br/MLB-{i}-teste-_JM'})
        offer(101,'Loja A',200)
        offer(101,'Loja A',140,'cash')
        offer(102,' Loja A ',190)
        current=self.st._find_item(self.st.read_state(),item['id'])
        self.assertEqual(decision(current,self.st.now())['status'],'insufficient')
        offer(103,'Loja B',210)
        current=self.st._find_item(self.st.read_state(),item['id'])
        result=decision(current,self.st.now())
        self.assertEqual((result['status'],result['final_price'],result['list_price']),('suggested',200,250))
        current['input']['cost']=199
        self.assertEqual(decision(current,self.st.now())['status'],'below_target')
        current['input']['title']='iPhone 15 248 GB'
        self.assertEqual(decision(current,self.st.now())['standard_count'],0)

    def test_rejects_catalog_link_without_listing(self):
        with self.assertRaisesRegex(PanelError,'anúncio específico'):
            record(self.st,{'url':'https://www.mercadolivre.com.br/p/MLB123'})
