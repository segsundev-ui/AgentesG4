import copy
import threading
from unittest.mock import patch
from test_panel import Base
from store import PanelError
from olist_execution import prepare,audit,execute,reconcile,read_plan,approve_strategy
import olist_list_price as list_price

class FakeAPI:
    def __init__(self):
        self.products={'SKU1':{'id':1,'sku':'SKU1','descricao':'Produto teste','descricaoComplementar':'Descrição existente que deve ser preservada','tipo':'S','situacao':'I','precos':{'preco':12,'precoCusto':5},'gtin':'7894900011517','dimensoes':{'pesoBruto':0.5,'largura':10,'altura':5,'comprimento':15},'anexos':[{'url':'foto-original'}]}}
        self.list={'id':1850,'descricao':'MELI CLASSICO','acrescimoDesconto':0,'excecoes':[{'idProduto':999,'codigo':'OUTRO','preco':77,'precoPromocional':0}]}
        self.tags={1:[{'id':10,'idGrupoTag':1},{'id':20,'idGrupoTag':2}]}
        self.writes=[];self.fail=False
        self.balances={1:8}
    def verify(self):return {'connected':True}
    def find(self,sku):return copy.deepcopy(self.products.get(sku))
    def pages(self,path):
        return [{'id':1850,'descricao':'MELI CLASSICO'}] if path=='/listas-precos' else [{'id':30,'nome':'Descrição e foto','idGrupoTag':1}]
    def get(self,path):
        if path=='/listas-precos/1850':return copy.deepcopy(self.list)
        if path=='/depositos':return {'itens':[{'id':50,'descricao':'Geral'}]}
        parts=path.split('/')
        if parts[1]=='estoque':return {'id':int(parts[2]),'depositos':[{'id':50,'saldo':self.balances.get(int(parts[2]),0)}]}
        if len(parts)>=3 and parts[1]=='produtos':
            p=next(p for p in self.products.values() if p['id']==int(parts[2]))
            if parts[-1]=='tags':return {'tags':copy.deepcopy(self.tags.get(p['id'],[]))}
            if parts[-1]=='kit':return copy.deepcopy(p.get('kit',[]))
            return copy.deepcopy(p)
        raise AssertionError(path)
    def request(self,method,path,body):
        self.writes.append((method,path,copy.deepcopy(body)))
        if self.fail:raise PanelError(502,'Resposta incerta')
        if path=='/listas-precos/1850':self.list.update({k:v for k,v in body.items() if k!='itens'});self.list['excecoes']=copy.deepcopy(body['itens']);return None
        if path=='/produtos':
            self.products[body['sku']]=dict(copy.deepcopy(body),id=100,situacao='A')
            if body.get('variacoes'):
                variations=[]
                for i,v in enumerate(body['variacoes']):
                    pid=101+i
                    child=dict(copy.deepcopy(v),id=pid,descricao='Filho '+v['sku'],tipo='S',produtoPai={'id':100})
                    self.products[v['sku']]=child
                    variations.append(copy.deepcopy(child))
                self.products[body['sku']]['variacoes']=variations
            return {'id':100}
        if path.startswith('/estoque/'):
            self.balances[int(path.split('/')[-1])]=body['quantidade'];return None
        parts=path.split('/');p=next(p for p in self.products.values() if p['id']==int(parts[2]))
        if parts[-1]=='tags':
            self.tags[p['id']]=[{'id':x['idTag'],'idGrupoTag':1 if x['idTag']==30 else 2} for x in body];return None
        if parts[-1]=='kit':p['kit']=copy.deepcopy(body);return None
        p.update(copy.deepcopy(body));return None

class QuickListPriceTests(Base):
    def setUp(self):
        super().setUp()
        self.api = FakeAPI()

    def preview(self, sku='FUTURO', price='249,90'):
        return list_price.prepare(self.st, {'sku': sku, 'list_name': 'MELI CLASSICO', 'price': price}, self.api)

    def confirm(self, plan, confirmed=True):
        return list_price.execute(self.st, {'id': plan['id'], 'confirmed': confirmed}, self.api)

    def test_missing_sku_returns_notice_without_writable_preview(self):
        quote = self.preview()
        self.assertEqual(quote['status'], 'missing_sku')
        self.assertNotIn('id', quote)
        self.assertEqual(self.api.writes, [])

    def test_add_price_for_existing_product_preserves_other_entries(self):
        quote = self.preview('SKU1')
        self.assertIsNone(quote['before_price'])
        self.assertEqual(quote['product_status'], 'I')
        self.assertEqual(self.api.writes, [])
        self.assertEqual(self.confirm(quote)['status'], 'verified')
        self.assertEqual({row['idProduto']: row['preco'] for row in self.api.list['excecoes']}, {999: 77, 1: 249.90})
        self.assertEqual(self.api.products['SKU1']['situacao'], 'I')

    def test_sku_in_list_is_resolved_even_when_catalog_search_omits_it(self):
        self.api.list['excecoes'].append({'idProduto': 1, 'codigo': 'SKU1', 'preco': 185, 'precoPromocional': 0})
        with patch.object(self.api, 'find', return_value=None):
            quote = self.preview('SKU1')
            self.assertEqual(quote['before_price'], 185)
            self.assertEqual(self.api.writes, [])
            self.assertEqual(self.confirm(quote)['status'], 'verified')

    def test_change_in_product_status_requires_fresh_confirmation(self):
        quote = self.preview('SKU1')
        self.api.products['SKU1']['situacao'] = 'A'
        with self.assertRaises(PanelError):
            self.confirm(quote)
        self.assertEqual(self.preview('SKU1')['product_status'], 'A')
        self.assertEqual(self.api.writes, [])


class OlistExecutionTests(Base):
    def setUp(self):
        super().setUp();self.api=FakeAPI()
        bridge=patch('olist_execution.deliver_reference');bridge.start();self.addCleanup(bridge.stop)
        self.it=self.st.create_item({'input':{'sku':'SKU1','title':'Produto teste','cost':5}})['item']
    def body(self,**kw):
        return dict({'id':self.it['id'],'expected_revision':1,'sku':'SKU1','title':'Produto teste','operation':'auto','product_type':'simple','final_price':350,'discount_pct':30,
                     'ean':'7894900011517','ean_confirmed':True,'logistics_confirmed':True,
                     'dimensions':{'pesoBruto':0.5,'largura':10,'altura':5,'comprimento':15}},**kw)
    def approved(self,body=None):
        p=self.prepared(body)
        audit(self.st,{'plan_id':p['id']},runner=lambda p:{'approved':True,'findings':['Conferido independentemente em teste.']})
        return p
    def prepared(self,body=None):
        body=body or self.body()
        approval=approve_strategy(self.st,{'id':body['id'],'expected_revision':body['expected_revision'],'approver':'Gestor de teste','selection':body})['approval']
        body={**body,'strategy_approval_id':approval['id']}
        return prepare(self.st,body,self.api)['plan']
    def run_plan(self,p):return execute(self.st,{'plan_id':p['id'],'plan_hash':p['hash'],'confirmation':'CONFIRMAR '+p['sku'],'approver':'Gestor de teste'},self.api)
    def test_exact_confirmation_audit_and_preservation(self):
        p=self.prepared()
        with self.assertRaises(PanelError):self.run_plan(p)
        self.assertEqual(self.api.writes,[])
        audit(self.st,{'plan_id':p['id']},runner=lambda p:{'approved':True,'findings':[]})
        result=self.run_plan(p)
        self.assertTrue(result['erp_write'])
        self.assertEqual(read_plan(self.st,p['id'])['human_approver'],'Gestor de teste')
        self.assertEqual(self.api.list['excecoes'][0]['preco'],77)
        self.assertEqual(next(x for x in self.api.list['excecoes'] if x['idProduto']==1)['preco'],500)
        self.assertEqual(self.api.products['SKU1']['situacao'],'I')
        self.assertEqual(self.api.products['SKU1']['gtin'],'7894900011517')
        self.assertEqual(self.api.products['SKU1']['descricaoComplementar'],'Descrição existente que deve ser preservada')
        self.assertEqual({x['id'] for x in self.api.tags[1]},{20,30})
        with self.assertRaises(PanelError):self.run_plan(p)
    def test_uncertain_write_never_repeated(self):
        p=self.approved();self.api.fail=True
        with self.assertRaises(PanelError):self.run_plan(p)
        n=len(self.api.writes)
        self.assertEqual(read_plan(self.st,p['id'])['status'],'needs_reconciliation')
        with self.assertRaises(PanelError):self.run_plan(p)
        self.assertEqual(len(self.api.writes),n)
        with self.assertRaises(PanelError):prepare(self.st,self.body(),self.api)
    def test_market_list_changed_blocks_before_first_write(self):
        p=self.approved();self.api.list['excecoes'][0]['preco']=80
        with self.assertRaises(PanelError):self.run_plan(p)
        self.assertEqual(self.api.writes,[])
    def test_existing_cost_changes_only_when_explicitly_approved(self):
        self.api.products['SKU1']['precos']['precoCusto']=4
        p=self.approved(self.body(update_cost=True))
        proposed=next(x for x in p['changes'] if x['field']=='precos')['after']
        self.assertEqual(proposed['precoCusto'],5)
        self.assertTrue(self.run_plan(p)['erp_write'])
        self.assertEqual(self.api.products['SKU1']['precos']['precoCusto'],5)
    def test_family_cost_is_not_copied_to_variation_children(self):
        p=self.prepared(self.body(sku='NOVOPAI',product_type='variations',variation_axis='Cor',update_cost=True,
                                  variations=[{'sku':'FILHO1','value':'Azul','ean':'7894900011524'}]))
        self.assertTrue(any('custo do estudo a todos os SKUs filhos' in x for x in p['pending']))
    def test_existing_simple_cannot_be_duplicated_as_new_variation(self):
        body=self.body(sku='PAI',operation='create',product_type='variations',variation_axis='Cor',variations=[{'sku':'SKU1','value':'Azul','ean':'7894900011517'}])
        approval=approve_strategy(self.st,{'id':body['id'],'expected_revision':body['expected_revision'],'approver':'Gestor de teste','selection':body})['approval']
        p=prepare(self.st,{**body,'strategy_approval_id':approval['id']},self.api)['plan']
        self.assertTrue(any('já existe' in x for x in p['pending']))
        audit(self.st,{'plan_id':p['id']},runner=lambda p:{'approved':True,'findings':[]})
        self.assertEqual(read_plan(self.st,p['id'])['audit']['status'],'blocked')
        with self.assertRaises(PanelError):self.run_plan(p)
        self.assertEqual(self.api.writes,[])
    def test_new_kit_structure_verified(self):
        p=self.approved(self.body(sku='KITNOVO',operation='create',product_type='kit',components=[{'sku':'SKU1','quantity':2}]))
        self.assertTrue(self.run_plan(p)['erp_write'])
        self.assertEqual(self.api.products['KITNOVO']['kit'][0]['quantidade'],2)

    def test_premium_uses_its_exact_price_list(self):
        inp=self.it['input']
        self.it=self.st.update_item(self.it['id'],{'expected_revision':1,'input':{
            'sku':inp['sku'],'title':inp['title'],'cost':inp['cost']},
            'channel':'ML_PREMIUM','tracking':True})['item']
        self.api.list['descricao']='MELI PREMIUM'
        with patch.object(self.api,'pages',side_effect=lambda path:[
            {'id':1850,'descricao':'MELI PREMIUM'}] if path=='/listas-precos' else [
            {'id':30,'nome':'Descrição e foto','idGrupoTag':1}]):
            plan=self.approved(self.body(expected_revision=self.it['revision']))
        self.assertEqual(plan['pricing']['price_list_name'],'MELI PREMIUM')
        self.assertTrue(self.run_plan(plan)['erp_write'])
        self.assertEqual(self.api.list['excecoes'][1]['preco'],500)

    def test_creating_kit_with_variations_stays_blocked(self):
        plan=self.prepared(self.body(sku='KITPAI',operation='create',product_type='kit_variations',
            variation_axis='Quantidade',variations=[{'sku':'KITFILHO','value':'2','ean':'7894900011524'}]))
        self.assertTrue(any('kit com variações' in message for message in plan['pending']))
        audit(self.st,{'plan_id':plan['id']},runner=lambda p:{'approved':True,'findings':[]})
        with self.assertRaises(PanelError):self.run_plan(plan)
        self.assertEqual(self.api.writes,[])

    def test_update_linked_kit_variation_preserves_parent_and_child_ids(self):
        child=dict(copy.deepcopy(self.api.products['SKU1']),id=11,sku='KITFILHO',tipo='K',
                   produtoPai={'id':10},grade=[{'chave':'Quantidade','valor':'2'}],
                   kit=[{'produto':{'id':1},'quantidade':1}])
        parent=dict(copy.deepcopy(self.api.products['SKU1']),id=10,sku='KITPAI',tipo='V',
                    variacoes=[{'sku':'KITFILHO','id':11,'grade':child['grade']}])
        self.api.products.update(KITPAI=parent,KITFILHO=child)
        plan=self.approved(self.body(sku='KITPAI',product_type='kit_variations',variation_axis='Quantidade',
            variations=[{'sku':'KITFILHO','value':'2','ean':child['gtin'],
                         'components':[{'sku':'SKU1','quantity':2}]}]))
        self.assertTrue(self.run_plan(plan)['erp_write'])
        after=self.api.products['KITFILHO']
        self.assertEqual((after['id'],after['produtoPai']['id'],after['kit'][0]['quantidade']),(11,10,2))
    def test_late_reviewer_cannot_replace_new_plan(self):
        p=self.approved();started=threading.Event();finish=threading.Event()
        def runner(p):started.set();finish.wait(10);return {'approved':True,'findings':[]}
        t=threading.Thread(target=lambda:audit(self.st,{'plan_id':p['id']},runner=runner));t.start();started.wait(5)
        new=self.prepared(self.body(final_price=400));finish.set();t.join(10)
        self.assertEqual(self.item(self.it['id'])['olist_plan']['id'],new['id'])
        self.assertEqual(read_plan(self.st,new['id'])['audit']['status'],'pending')
    def test_kit_cycle_blocked(self):
        self.api.products['SKU1']['tipo']='K';self.api.products['SKU1']['kit']=[{'produto':{'id':1},'quantidade':1}]
        with self.assertRaises(PanelError):self.approved(self.body(sku='NEWKIT',product_type='kit',components=[{'sku':'SKU1','quantity':1}]))
        self.assertEqual(self.api.writes,[])
    def test_id_swap_after_preflight_does_not_write_list(self):
        p=self.approved();original=self.api.find;calls=0
        def changed(sku):
            nonlocal calls
            calls+=1
            result=original(sku)
            if calls>=2 and result:result['id']=2
            return result
        self.api.find=changed
        with self.assertRaises(PanelError):self.run_plan(p)
        self.assertEqual(self.api.writes,[])
    def test_strategy_approval_is_a_separate_gate_and_bound_to_selection(self):
        body=self.body()
        with self.assertRaises(PanelError):prepare(self.st,body,self.api)
        with self.assertRaises(PanelError):approve_strategy(self.st,{'id':body['id'],'expected_revision':body['expected_revision'],'selection':body})
        approval=approve_strategy(self.st,{'id':body['id'],'expected_revision':body['expected_revision'],'approver':'Gestor de teste','selection':body})['approval']
        with self.assertRaises(PanelError):prepare(self.st,{**body,'strategy_approval_id':approval['id'],'final_price':999},self.api)
        result=prepare(self.st,{**body,'strategy_approval_id':approval['id']},self.api)
        self.assertEqual(result['plan']['status'],'prepared')
        self.assertEqual(self.api.writes,[])
    def test_ean_and_logistics_require_explicit_confirmation_before_review(self):
        missing_ean=self.prepared(self.body(ean_confirmed=False))
        self.assertTrue(any('EAN/GTIN' in message for message in missing_ean['pending']))
        missing_logistics=self.prepared(self.body(logistics_confirmed=False))
        self.assertTrue(any('peso e medidas' in message for message in missing_logistics['pending']))
    def test_new_variations_created_and_links_verified(self):
        p=self.approved(self.body(sku='NOVOPAI',product_type='variations',variation_axis='Cor',variations=[{'sku':'NOVOFILHO','value':'Azul','ean':'7894900011524'}]))
        self.assertTrue(self.run_plan(p)['erp_write'])
        self.assertEqual(self.api.products['NOVOFILHO']['produtoPai']['id'],100)
        self.assertEqual(self.api.products['NOVOFILHO']['grade'],[{'chave':'Cor','valor':'Azul'}])

    def test_reference_link_is_bound_to_exact_child_sku(self):
        body=self.body(sku='NOVOPAI',product_type='variations',variation_axis='Cor',
                       variations=[{'sku':'NOVOFILHO','value':'Azul','ean':'7894900011524','reference_url':'https://example.com/azul'}])
        approval=approve_strategy(self.st,{'id':body['id'],'expected_revision':body['expected_revision'],'approver':'Gestor de teste','selection':body})['approval']
        plan=prepare(self.st,{**body,'strategy_approval_id':approval['id']},self.api)['plan']
        self.assertEqual(read_plan(self.st,plan['id'])['references']['NOVOFILHO']['url'],'https://example.com/azul')
    def test_stock_balance_uses_reviewed_unit_value(self):
        p=self.approved(self.body(stock={'enabled':True,'quantity':4,'deposit_id':50}))
        self.assertTrue(self.run_plan(p)['erp_write'])
        stockcall=next(x for x in self.api.writes if x[1].startswith('/estoque/'))
        self.assertEqual(stockcall[2]['tipo'],'B');self.assertEqual(stockcall[2]['precoUnitario'],5)
        self.assertEqual(self.api.balances[1],4)
    def test_lost_last_response_can_be_reconciled_without_repeating(self):
        p=self.approved();original=self.api.request
        def response_lost(method,path,body):
            result=original(method,path,body)
            if path.endswith('/tags'):raise PanelError(502,'Resposta perdida após aplicar')
            return result
        self.api.request=response_lost
        with self.assertRaises(PanelError):self.run_plan(p)
        count=len(self.api.writes)
        result=reconcile(self.st,{'plan_id':p['id']},self.api)
        self.assertEqual(result['differences'],[]);self.assertEqual(result['status'],'completed')
        self.assertEqual(len(self.api.writes),count)
