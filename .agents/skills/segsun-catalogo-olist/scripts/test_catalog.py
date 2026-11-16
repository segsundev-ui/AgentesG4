import copy,hashlib,io,json,tempfile,unittest
from unittest.mock import patch
from pathlib import Path
from catalog import *

def product(id='1',sku='SKU1',kind='N',parent='0'):
 return dict(id=id,codigo=sku,nome='Conector frontal JNG',tipoVariacao=kind,idProdutoPai=parent,situacao='A',unidade='UN',tipo='P',classe_produto='V' if kind=='P' else 'S',gtin='7895004551947',gtin_embalagem='',ncm='8536.90.90',origem='2',preco=10.0,preco_promocional=0,peso_liquido=0.1,peso_bruto=0.15,descricao_complementar='Descrição técnica correta',categoria='ELÉTRICA >> Conectores',marca='JNG',obs='',tipoEmbalagem='2',alturaEmbalagem='5.0',larguraEmbalagem='10.0',comprimentoEmbalagem='10.0',diametroEmbalagem='0.0',variacoes=[],grade={'Corrente':'10 A'} if kind=='V' else {},imagens_externas=[],anexos=[{'anexo':f'https://images.test/{id}/{i}'} for i in range(8)])

def image_bytes():
 out=io.BytesIO();Image.new('RGB',(2,2),'white').save(out,format='PNG');return out.getvalue()
RAW=image_bytes();HASH=hashlib.sha256(RAW).hexdigest()

def record(p):
 goal=copy.deepcopy(p);goal['descricao_complementar']='Descrição técnica revisada'
 row=dict(before=copy.deepcopy(p),wanted=goal,before_tags=['old'],tags=['ready'],before_hashes=[HASH]*8,images=[dict(url=x['anexo'],sha256=HASH,approved=True,provenance='existing_approved_ai') for x in p['anexos']],qa=dict(approved=True,metadata=True,images=True,reviewer='revisor-auditor'))
 row['qa']['reviewed_fingerprint']=review_fingerprint(row);return row

def preserved(p):
 row=record(p);row.update(wanted=copy.deepcopy(p),tags=['old'],preserve_only=True,before_hashes=[HASH]*len(p['anexos']))
 row['images']=[dict(url=x['anexo'],sha256=HASH,approved=True,provenance='existing_original_preserved') for x in p['anexos']]
 row['qa']['reviewed_fingerprint']=review_fingerprint(row);return row


class Fake:
 def __init__(self,products):self.products={p['id']:copy.deepcopy(p) for p in products};self.tags={p['id']:['old'] for p in products};self.writes=0;self.uncertain=False;self.propagate=False
 def __call__(self,endpoint,fields):
  if endpoint=='info.php':return dict(status='OK',conta={'cnpj_cpf':'00000000000160'})
  if endpoint=='produto.obter.php':return dict(status='OK',produto=copy.deepcopy(self.products[fields['id']]))
  if endpoint=='produto.obter.tags.php':return dict(status='OK',produto={'tags':[{'tag':{'id_tag':tag}} for tag in self.tags[fields['id']]]})
  if endpoint==WRITE_ENDPOINT:
   self.writes+=1;data=json.loads(fields['produto'])['produtos'][0]['produto'];id=str(data['id']);current=self.products[id]
   inverse={'tipo_embalagem':'tipoEmbalagem','altura_embalagem':'alturaEmbalagem','largura_embalagem':'larguraEmbalagem','comprimento_embalagem':'comprimentoEmbalagem','diametro_embalagem':'diametroEmbalagem'}
   for key,value in data.items():
    if key in ['sequencia','seo','tags']:continue
    current[inverse.get(key,key)]=copy.deepcopy(value)
   self.tags[id]=data['tags']
   # The real API ignores omitted optional empty scalar fields; retain old shape.
   for key in list(current):
    if key not in product() and key in FIELDS and current[key]=='':current.pop(key)
   for key in ['estoque_minimo','estoque_maximo','preco_custo','garantia','cest','dias_preparacao','codigo_pelo_fornecedor','unidade_por_caixa','id_fornecedor','codigo_fornecedor','classe_ipi','valor_ipi_fixo','cod_lista_servicos','sob_encomenda','localizacao']:
    if key not in product():current.pop(key,None)
   if self.propagate and current['tipoVariacao']=='P':
    for child in self.products.values():
     if child['idProdutoPai']==id:
      child['descricao_complementar']=current['descricao_complementar'];child['obs']=current['obs'];child['anexos']=copy.deepcopy(current['anexos']);self.tags[child['id']]=list(self.tags[id])
   if self.uncertain:self.uncertain=False;raise OSError('Network lost after server committed')
   return dict(status='OK')
  raise AssertionError(endpoint)

CONFIG={'status_group_tag_ids':['old','ready']}

class CatalogTests(unittest.TestCase):
 def client(self,tmp,fake):return OlistClient('not-a-real-token',tmp,transport=fake,fetcher=lambda url:RAW,request_interval=0)
 def test_identity_required_and_wrong_account(self):
  with tempfile.TemporaryDirectory() as tmp:
   client=self.client(tmp,Fake([product()]))
   with self.assertRaises(CatalogError):client.call(WRITE_ENDPOINT,produto='{}')
   with self.assertRaises(CatalogError):client.identity('9999')
 def test_read_retries_but_does_not_retry_api_rejection(self):
  with tempfile.TemporaryDirectory() as tmp:
   calls=[]
   def transient(endpoint,fields):
    calls.append(endpoint)
    if len(calls)<3:raise OSError('Temporary network failure')
    return dict(status='OK',produto=product())
   client=self.client(tmp,transient)
   with patch('catalog.time.sleep'):self.assertEqual(client.product('1')['codigo'],'SKU1')
   self.assertEqual(len(calls),3)
   rejected=[]
   def refusal(endpoint,fields):rejected.append(endpoint);return dict(status='Erro',codigo_erro='20')
   with self.assertRaises(ApiError):self.client(tmp,refusal).product('1')
   self.assertEqual(len(rejected),1)
 def test_snapshot_is_read_only(self):
  with tempfile.TemporaryDirectory() as tmp:
   fake=Fake([product()]);client=self.client(tmp,fake);row=client.snapshot('1',download_images=True)
   self.assertEqual(fake.writes,0);self.assertEqual(row['hashes'],[HASH]*8);self.assertTrue((Path(tmp)/'snapshots/1.json').exists())
 def test_preflight_identity_images_review_and_family(self):
  base=product();row=record(base)
  validate_plan({'records':[row]},CONFIG)
  altered=copy.deepcopy(row);altered['wanted']['gtin']='9999999999999';altered['qa']['reviewed_fingerprint']=review_fingerprint(altered)
  with self.assertRaises(CatalogError):validate_plan({'records':[altered]},CONFIG)
  altered=copy.deepcopy(row);altered['images'].pop();altered['qa']['reviewed_fingerprint']=review_fingerprint(altered)
  with self.assertRaises(CatalogError):validate_plan({'records':[altered]},CONFIG)
  altered=copy.deepcopy(row);altered['wanted']['nome']='Changed after reviewer approval'
  with self.assertRaises(CatalogError):validate_plan({'records':[altered]},CONFIG)
  parent=product('2','PARENT','P');parent['variacoes']=[{'variacao':{'id':'3','codigo':'CHILD','grade':{'Corrente':'10 A'},'preco':10.0}}]
  with self.assertRaises(CatalogError):validate_plan({'records':[record(parent)]},CONFIG)
  child=product('3','CHILD','V','2');validate_plan({'records':[record(parent),record(child)]},CONFIG)
 def test_concurrent_change_stops_before_write(self):
  with tempfile.TemporaryDirectory() as tmp:
   original=product();fake=Fake([original]);fake.products['1']['nome']='Team edit';publisher=Publisher(self.client(tmp,fake),CONFIG)
   with self.assertRaises(ConflictError):publisher.publish({'records':[record(original)]})
   self.assertEqual(fake.writes,0)
 def test_uncertain_write_is_reconciled_never_resent(self):
  with tempfile.TemporaryDirectory() as tmp:
   original=product();fake=Fake([original]);fake.uncertain=True;publisher=Publisher(self.client(tmp,fake),CONFIG);plan={'records':[record(original)]}
   with self.assertRaises(UncertainWrite):publisher.publish(plan)
   self.assertEqual(fake.writes,1)
   verified=publisher.publish(plan);self.assertTrue(verified['1']['verified']);self.assertEqual(fake.writes,1)
 def test_parent_propagation_restores_all_siblings_and_tags(self):
  with tempfile.TemporaryDirectory() as tmp:
   parent=product('1','PARENT','P');child=product('2','CHILD','V','1');child['descricao_complementar']='Own child description';child['obs']='Own child observation';parent['obs']='Parent observation';parent['variacoes']=[{'variacao':{'id':'2','codigo':'CHILD','preco':10.0,'grade':child['grade']}}]
   rows=[record(parent),record(child)];rows[1]['wanted']['descricao_complementar']='Own revised child description';rows[1]['qa']['reviewed_fingerprint']=review_fingerprint(rows[1]);fake=Fake([parent,child]);fake.propagate=True
   verified=Publisher(self.client(tmp,fake),CONFIG).publish({'records':rows})
   self.assertEqual(fake.writes,2);self.assertEqual(verified['2']['product']['obs'],'Own child observation');self.assertEqual(verified['2']['product']['codigo'],'CHILD');self.assertEqual(verified['2']['tags'],['ready'])
 def test_non_gestor_cannot_publish(self):
  with tempfile.TemporaryDirectory() as tmp:
   fake=Fake([product()])
   with self.assertRaises(CatalogError):Publisher(self.client(tmp,fake),CONFIG).publish({'records':[record(product())]},role='produtor')
   self.assertEqual(fake.writes,0)
 def test_preserve_only_keeps_incomplete_zero_price_without_write(self):
  with tempfile.TemporaryDirectory() as tmp:
   original=product();original.update(preco=0,descricao_complementar='',categoria='',anexos=[])
   fake=Fake([original]);result=Publisher(self.client(tmp,fake),CONFIG).publish({'records':[preserved(original)]})
   self.assertEqual(fake.writes,0);self.assertEqual(result['1']['images'],0);self.assertEqual(result['1']['tags'],['old'])
 def test_preserve_only_five_original_images_are_not_regenerated(self):
  original=product();original['anexos']=original['anexos'][:5];row=preserved(original)
  validate_plan({'records':[row]},CONFIG)
  changed=copy.deepcopy(row);changed['preserve_only']=False;changed['qa']['reviewed_fingerprint']=review_fingerprint(changed)
  with self.assertRaises(CatalogError):validate_plan({'records':[changed]},CONFIG)
 def test_non_status_tags_cannot_be_removed(self):
  row=record(product());row['before_tags']=['old','brand'];row['qa']['reviewed_fingerprint']=review_fingerprint(row)
  with self.assertRaises(CatalogError):validate_plan({'records':[row]},CONFIG)
 def test_review_binds_snapshot_and_source_grade_key_is_not_arbitrary(self):
  row=record(product());row['before']['descricao_complementar']='A team member edited this later'
  with self.assertRaises(CatalogError):validate_plan({'records':[row]},CONFIG)
  self.assertFalse(same_amp_grade({'Tamanho':'10'},{'Tamanho':'10 A'}))
 def test_zero_price_unmarked_sibling_blocks_parent_before_write(self):
  with tempfile.TemporaryDirectory() as tmp:
   parent=product('1','PARENT','P');child=product('2','CHILD','V','1');child['preco']=0;child['anexos']=[]
   parent['variacoes']=[{'variacao':{'id':'2','codigo':'CHILD','preco':0,'grade':child['grade']}}]
   fake=Fake([parent,child]);rows=[record(parent),preserved(child)]
   with self.assertRaises(CatalogError):Publisher(self.client(tmp,fake),CONFIG).publish({'records':rows})
   self.assertEqual(fake.writes,0)
 def test_amp_unit_normalization_preserves_semantic_value_and_references(self):
  parent=product('1','PARENT','P');child=product('2','CHILD','V','1');child['grade']={'Amperagem':'10'};parent['variacoes']=[{'variacao':{'id':'2','codigo':'CHILD','preco':10.0,'grade':child['grade']}}]
  rows=[record(parent),record(child)];rows[0]['wanted']['variacoes'][0]['variacao']['grade']={'Amperagem':'10 A'};rows[1]['wanted']['grade']={'Amperagem':'10 A'}
  for row in rows:row['qa']['reviewed_fingerprint']=review_fingerprint(row)
  cfg=dict(CONFIG,allow_amp_unit_normalization=True);validate_plan({'records':rows},cfg)
  with self.assertRaises(CatalogError):validate_plan({'records':rows},CONFIG)
  rows[1]['wanted']['grade']={'Amperagem':'20 A'};rows[1]['qa']['reviewed_fingerprint']=review_fingerprint(rows[1])
  with self.assertRaises(CatalogError):validate_plan({'records':rows},cfg)
 def test_partial_family_uncertain_parent_resume_restores_child(self):
  with tempfile.TemporaryDirectory() as tmp:
   parent=product('1','PARENT','P');child=product('2','CHILD','V','1');parent['obs']='Parent note';child['obs']='Child note';parent['variacoes']=[{'variacao':{'id':'2','codigo':'CHILD','preco':10.0,'grade':child['grade']}}]
   rows=[record(parent),record(child)];rows[1]['wanted']['descricao_complementar']='Own revised child description';rows[1]['qa']['reviewed_fingerprint']=review_fingerprint(rows[1]);fake=Fake([parent,child]);fake.propagate=True;fake.uncertain=True;publisher=Publisher(self.client(tmp,fake),CONFIG)
   with self.assertRaises(UncertainWrite):publisher.publish({'records':rows})
   self.assertEqual(fake.writes,1)
   result=publisher.publish({'records':rows});self.assertEqual(fake.writes,2);self.assertEqual(result['2']['product']['obs'],'Child note')

if __name__=='__main__':unittest.main()
