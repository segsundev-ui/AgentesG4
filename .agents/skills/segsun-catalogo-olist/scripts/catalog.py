"""Olist API2 primitives and reviewed, journaled catalog transactions.

No credentials are persisted. Importing this module never calls the network.
"""
from __future__ import annotations
import copy, hashlib, io, json, os, re, subprocess, tempfile, time
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlencode, urlparse
from concurrent.futures import ThreadPoolExecutor
from PIL import Image

READ_ENDPOINTS={'info.php','produto.obter.php','produto.obter.tags.php','tag.pesquisa.php','produtos.pesquisa.php','produtos.categorias.arvore.php'}
WRITE_ENDPOINT='produto.alterar.php'
FIELDS='id codigo nome unidade preco preco_promocional ncm origem gtin gtin_embalagem localizacao peso_liquido peso_bruto estoque_minimo estoque_maximo preco_custo situacao tipo descricao_complementar obs garantia cest dias_preparacao marca codigo_pelo_fornecedor categoria classe_produto unidade_por_caixa id_fornecedor codigo_fornecedor classe_ipi valor_ipi_fixo cod_lista_servicos sob_encomenda'.split()
PROPAGATED=set('descricao_complementar garantia marca peso_liquido peso_bruto tipoEmbalagem alturaEmbalagem comprimentoEmbalagem larguraEmbalagem diametroEmbalagem estoque_minimo estoque_maximo unidade_por_caixa categoria seo_title seo_keywords seo_description slug link_video cest nome obs'.split())
IDENTITY_FIELDS='id codigo tipoVariacao idProdutoPai classe_produto gtin gtin_embalagem grade kit ncm origem'.split()

def v2_missing_required(product):
 return [key for key in ('unidade','origem') if product.get(key) is None or not str(product[key]).strip()]

class CatalogError(RuntimeError): pass
class ConflictError(CatalogError): pass
class UncertainWrite(CatalogError): pass
class ApiError(CatalogError):
 def __init__(self,endpoint,response):
  super().__init__('Olist recusou '+endpoint);self.endpoint=endpoint;self.response=response

def atomic_save(path,value):
 path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
 fd,temp=tempfile.mkstemp(prefix=path.name+'.',suffix='.tmp',dir=path.parent)
 try:
  with os.fdopen(fd,'w',encoding='utf-8') as stream:
   json.dump(value,stream,ensure_ascii=False,indent=2);stream.flush();os.fsync(stream.fileno())
  os.replace(temp,path)
 finally:
  if os.path.exists(temp):os.unlink(temp)

def normalize(product):
 p=copy.deepcopy(product)
 for key in ['classe_ipi','cod_lista_servicos','codigo_fornecedor','slug','seo_title','seo_keywords','seo_description','link_video','cest','unidade_por_caixa']:
  if p.get(key) is None:p[key]=''
 if p.get('diametroEmbalagem') is None:p['diametroEmbalagem']='0.0'
 p['id_fornecedor']=str(p.get('id_fornecedor',0))
 for key in ['id','idProdutoPai']:
  if key in p:p[key]=str(p[key])
 if isinstance(p.get('variacoes'),list):p['variacoes']=sorted(p['variacoes'],key=lambda v:str(v['variacao']['id']))
 return p

def diff(actual,expected,ignore=()):
 a,b=normalize(actual),normalize(expected)
 for key in ('alturaEmbalagem','comprimentoEmbalagem','larguraEmbalagem','diametroEmbalagem'):
  if a.get(key) not in (None,'') and b.get(key) not in (None,''):
   try:
    a[key],b[key]=float(a[key]),float(b[key])
   except (TypeError,ValueError):pass
 return {key:{'before':b.get(key),'current':a.get(key)} for key in a.keys()|b.keys() if key not in ignore and a.get(key)!=b.get(key)}

def canonical_fingerprint(product,tags):
 data={'product':normalize(product),'tags':sorted(set(map(str,tags)))}
 return hashlib.sha256(json.dumps(data,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()

def full_payload(product,urls,tags):
 p=copy.deepcopy(product);q={key:p.get(key,'') for key in FIELDS};q['sequencia']='1'
 for dest,source in [('tipo_embalagem','tipoEmbalagem'),('altura_embalagem','alturaEmbalagem'),('largura_embalagem','larguraEmbalagem'),('comprimento_embalagem','comprimentoEmbalagem'),('diametro_embalagem','diametroEmbalagem')]:q[dest]=p[source]
 q['seo']={key:p.get(key,'') for key in 'seo_title seo_keywords seo_description slug link_video'.split()}
 q['tags']=sorted(set(map(str,tags)));q['anexos']=[{'anexo':url} for url in urls];q['imagens_externas']=p.get('imagens_externas',[])
 if p['tipoVariacao']=='P':q['variacoes']=p['variacoes']
 elif p['tipoVariacao']=='V':q['grade']=p['grade']
 if p.get('classe_produto')=='K':q['kit']=p['kit']
 return json.dumps({'produtos':[{'produto':q}]},ensure_ascii=False,separators=(',',':'))

class OlistClient:
 def __init__(self,token,audit_dir,transport=None,fetcher=None,uploader=None,request_interval=2):
  if not token:raise CatalogError('Credencial Olist indisponível')
  self._token=token;self.audit_dir=Path(audit_dir);self.transport=transport;self.fetcher=fetcher;self.uploader=uploader;self.request_interval=request_interval;self.identity_verified=False
 def _redact(self,value):
  return json.loads(json.dumps(value,ensure_ascii=False).replace(self._token,'[REDACTED]'))
 def _request(self,endpoint,fields):
  if self.transport:return self.transport(endpoint,fields)
  body=urlencode(dict(token=self._token,formato='JSON',**fields)).encode()
  run=subprocess.run(['curl.exe','-sS','--connect-timeout','15','--max-time','120','--data-binary','@-','https://api.tiny.com.br/api2/'+endpoint],input=body,capture_output=True)
  if run.returncode:raise OSError('Falha de transporte Olist')
  return json.loads(run.stdout)
 def call(self,endpoint,**fields):
  if endpoint not in READ_ENDPOINTS|{WRITE_ENDPOINT}:raise CatalogError('Endpoint não autorizado')
  if endpoint==WRITE_ENDPOINT and not self.identity_verified:raise CatalogError('Identidade da conta ainda não validada')
  attempts=1 if endpoint==WRITE_ENDPOINT else 3
  for attempt in range(attempts):
   if self.request_interval:time.sleep(self.request_interval)
   try:
    response=self._request(endpoint,fields);response=response.get('retorno',response)
    break
   except Exception:
    if endpoint==WRITE_ENDPOINT:raise UncertainWrite('Resposta de escrita incerta; reler e conciliar antes de qualquer nova tentativa') from None
    if attempt==attempts-1:raise CatalogError('Leitura Olist indisponível após três tentativas') from None
    time.sleep(min(2**attempt,5))
  if endpoint=='produtos.categorias.arvore.php' and isinstance(response,list):return {'status':'OK','categorias':self._redact(response)}
  if response.get('status')!='OK':
   response=self._redact(response);atomic_save(self.audit_dir/'last-api-error.json',{'endpoint':endpoint,'response':response});raise ApiError(endpoint,response)
  return response
 def identity(self,expected_suffix='0160'):
  info=self.call('info.php');number=''.join(c for c in str(info['conta']['cnpj_cpf']) if c.isdigit())
  if not number.endswith(str(expected_suffix)):raise CatalogError('Conta Olist diferente da configurada')
  self.identity_verified=True;return {'verified':True,'account_suffix':expected_suffix}
 def product(self,id):return self.call('produto.obter.php',id=str(id))['produto']
 def tags(self,id):return sorted(set(str(t['tag']['id_tag']) for t in self.call('produto.obter.tags.php',id=str(id))['produto'].get('tags',[])))
 def _paged(self,endpoint,key,wrapper,**params):
  rows=[];page=1
  while True:
   try:result=self.call(endpoint,pagina=page,**params)
   except ApiError as error:
    if str(error.response.get('codigo_erro'))=='20':return rows
    raise
   rows.extend(item[wrapper] for item in result.get(key,[]))
   if page>=int(result.get('numero_paginas') or 1):return rows
   page+=1
 def tag_definitions(self):return self._paged('tag.pesquisa.php','registros','registro',pesquisa='')
 def list_pending(self,tag_id='361177566'):return self._paged('produtos.pesquisa.php','produtos','produto',pesquisa='',idTag=str(tag_id),situacao='A')
 def fetch(self,url):
  if urlparse(url).scheme!='https':raise CatalogError('Imagem deve usar HTTPS')
  if self.fetcher:return self.fetcher(url)
  for attempt in range(3):
   result=subprocess.run(['curl.exe','-4','-f','-sS','--connect-timeout','15','--max-time','60',url],capture_output=True)
   if result.returncode==0:return result.stdout
   if attempt<2:time.sleep(2)
  raise CatalogError('Não foi possível baixar uma imagem para conferência')
 def gallery_hashes(self,product):
  with ThreadPoolExecutor(3) as pool:return [hashlib.sha256(raw).hexdigest() for raw in pool.map(self.fetch,[x['anexo'] for x in product.get('anexos',[])])]
 def snapshot(self,id,download_images=False):
  product=self.product(id);tags=self.tags(id);row={'product':product,'tags':tags,'fingerprint':canonical_fingerprint(product,tags)}
  if download_images:
   images=[]
   attachments=product.get('anexos',[])
   with ThreadPoolExecutor(3) as pool:
    downloads=list(pool.map(self.fetch,[item['anexo'] for item in attachments]))
   for index,(item,raw) in enumerate(zip(attachments,downloads),1):
    with Image.open(io.BytesIO(raw)) as image:ext={'JPEG':'.jpg','PNG':'.png','WEBP':'.webp'}[image.format]
    file=self.audit_dir/'snapshots'/str(id)/f'{index:02}{ext}';file.parent.mkdir(parents=True,exist_ok=True);file.write_bytes(raw);images.append({'file':str(file),'url':item['anexo'],'sha256':hashlib.sha256(raw).hexdigest()})
   row['images']=images;row['hashes']=[i['sha256'] for i in images]
  atomic_save(self.audit_dir/'snapshots'/f'{id}.json',row);return row
 def upload(self,file):
  file=Path(file)
  if self.uploader:return self.uploader(file)
  result=subprocess.run(['curl.exe','-sS','--connect-timeout','15','--max-time','90','-F','files[]=@'+str(file),'https://uguu.se/upload.php'],capture_output=True)
  try:
   data=json.loads(result.stdout);url=data['files'][0]['url']
   if result.returncode or not data['success'] or urlparse(url).scheme!='https':raise ValueError()
  except Exception:raise CatalogError('Hospedagem temporária da imagem falhou') from None
  return url

def plan_records(plan):
 rows=plan.get('records',[])
 return list(rows.values()) if isinstance(rows,dict) else list(rows)

def review_fingerprint(row):
 data={'before':normalize(row['before']),'before_tags':sorted(set(map(str,row['before_tags']))),'before_hashes':row['before_hashes'],'wanted':normalize(row['wanted']),'tags':sorted(set(map(str,row['tags']))),'images':[i['sha256'] for i in row['images']],'preserve_only':bool(row.get('preserve_only'))}
 if row.get('fiscal_reference'):data['fiscal_reference']=row['fiscal_reference']
 return hashlib.sha256(json.dumps(data,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()

def approved_fiscal_fill(row,key):
 """Fill only a blank fiscal field from a reviewed, hashed ERP equivalent."""
 if key not in ('ncm','origem') or row['before'].get(key) not in ('',None):return False
 ref=row.get('fiscal_reference') or {}
 if ref.get('source')!='olist' or ref.get('authorized') is not True or len(str(ref.get('equivalence_reason','')).strip())<10:return False
 try:
  raw=Path(ref['snapshot_file']).read_bytes()
  if hashlib.sha256(raw).hexdigest()!=ref.get('sha256'):return False
  snapshot=json.loads(raw);p=snapshot.get('product',snapshot)
  if str(p.get('id'))!=str(ref.get('product_id')) or str(p.get('codigo'))!=str(ref.get('sku')) or str(p.get('id'))==str(row['before']['id']):return False
  actual=str(p.get(key,'')).strip();wanted=str(row['wanted'].get(key,'')).strip()
  if key=='ncm':return bool(re.fullmatch(r'\d{8}',re.sub(r'\D','',actual))) and re.sub(r'\D','',actual)==re.sub(r'\D','',wanted)
  return bool(re.fullmatch('[0-8]',actual)) and wanted==actual
 except (OSError,KeyError,ValueError,TypeError):return False

def same_amp_grade(before,wanted):
 if not isinstance(before,dict) or not isinstance(wanted,dict) or set(before)!=set(wanted):return False
 for key,old in before.items():
  new=wanted[key]
  if old==new:continue
  if key.casefold() not in ['amperagem','corrente','corrente nominal','corrente_nominal']:return False
  def amperes(value):
   match=re.fullmatch(r'\s*(\d+(?:[.,]\d+)?)\s*[aA]?\s*',str(value))
   return Decimal(match[1].replace(',','.')) if match else None
  if amperes(old) is None or amperes(old)!=amperes(new):return False
 return True

def same_family_references(before,wanted,allow_amp=False):
 if not isinstance(before,list) or not isinstance(wanted,list) or len(before)!=len(wanted):return False
 old={str(x['variacao']['id']):x['variacao'] for x in before};new={str(x['variacao']['id']):x['variacao'] for x in wanted}
 if set(old)!=set(new):return False
 for id,entry in old.items():
  goal=new[id]
  if {k:v for k,v in entry.items() if k!='grade'}!={k:v for k,v in goal.items() if k!='grade'}:return False
  if entry.get('grade')!=goal.get('grade') and not(allow_amp and same_amp_grade(entry.get('grade'),goal.get('grade'))):return False
 return True

def validate_plan(plan,config=None):
 config=config or {};records=plan_records(plan)
 if not records:raise CatalogError('Plano vazio')
 byid={str(r['before']['id']):r for r in records}
 if len(byid)!=len(records):raise CatalogError('IDs duplicados no plano')
 if len({r['before']['codigo'] for r in records})!=len(records):raise CatalogError('SKUs duplicados no plano')
 for row in records:
  before,goal=row['before'],row['wanted'];sku=before['codigo'];qa=row.get('qa',{});preserve=bool(row.get('preserve_only'))
  independent=qa.get('reviewer') in ['revisor-auditor','revisor_auditor'] and qa.get('reviewer')!=qa.get('producer')
  solo=config.get('manual_solo_review') is True and qa.get('reviewer')=='gestor-manual' and qa.get('review_mode')=='solo'
  description_only=solo and config.get('platform_description_only') is True
  metadata_only=solo and config.get('preserve_gallery_metadata_only') is True
  gallery_only=solo and config.get('preserve_catalog_gallery_only') is True
  tag_only=solo and config.get('status_tags_only') is True
  if tag_only and diff(before,goal):raise CatalogError(sku+': alteração de tag deve preservar os campos')
  if gallery_only and (diff(before,goal,('anexos',)) or sorted(map(str,row['before_tags']))!=sorted(map(str,row['tags']))):raise CatalogError(sku+': fase de fotos excede os campos autorizados')
  if not all(qa.get(k) is True for k in ['approved','metadata','images']) or not (independent or solo):raise CatalogError(sku+': aprovação de revisão incompleta')
  if qa.get('reviewed_fingerprint')!=review_fingerprint(row):raise CatalogError(sku+': plano mudou após revisão ou falta vínculo da aprovação')
  if before.get('situacao')!='A' or goal.get('situacao')!='A':raise CatalogError(sku+': produto inativo/excluído não pode ser reativado')
  for key in IDENTITY_FIELDS:
   if normalize(before).get(key)!=normalize(goal).get(key):
    if solo and approved_fiscal_fill(row,key):continue
    if key=='origem' and solo and before.get(key) in ('',None) and goal.get(key)=='0' and row.get('origin_reference') in ('100562','100483'):continue
    if key=='origem' and solo and sku=='100469' and before.get(key) in ('',None) and goal.get(key)=='0' and row.get('origin_reference')=='101687':continue
    if key=='ncm' and solo and before.get(key) in ('',None) and goal.get(key)=='3925.90.90' and row.get('ncm_reference') in {'4x2PTCOMPOSE+SUPORTE','4X4CEGACOMP+SUP','4x22PPTCOMPOSE+SUPORTE','4x23PPTCOMPOSE+SUPORTE','4X46PCOMPPT+SUP'}:continue
    if key=='ncm' and solo and before.get(key) in ('',None) and (sku,goal.get(key),row.get('ncm_reference')) in {('100485','8536.69.10','101513'),('102801','8536.50.90','101511'),('100469','8536.90.90','101687')}:continue
    if key=='grade' and config.get('allow_amp_unit_normalization') and same_amp_grade(before.get(key),goal.get(key)):continue
    raise CatalogError(sku+': campo de identidade/fiscal deve ser preservado: '+key)
  if preserve and (diff(before,goal) or sorted(map(str,row['before_tags']))!=sorted(map(str,row['tags']))):raise CatalogError(sku+': preservação deve manter todos os campos e tags')
  allowed_description_fields=('descricao_complementar',)
  if description_only and sku=='103500' and config.get('review_alarm_title') and goal.get('nome')=='Kit Alarme Wi-Fi EKAZA EKJM-T3231 com Sensores e Controles':allowed_description_fields+=('nome',)
  if description_only and (diff(before,goal,allowed_description_fields) or sorted(map(str,row['before_tags']))!=sorted(map(str,row['tags']))):raise CatalogError(sku+': revisão excede os campos autorizados')
  if metadata_only and (diff(before,goal,('nome','descricao_complementar','obs','peso_liquido','peso_bruto','larguraEmbalagem','alturaEmbalagem','comprimentoEmbalagem','categoria')) or sorted(map(str,row['before_tags']))!=sorted(map(str,row['tags']))):raise CatalogError(sku+': fase de cadastro excede os campos autorizados')
  if not preserve and not description_only and not gallery_only and not tag_only and (not goal.get('nome') or len(goal['nome'])>60):raise CatalogError(sku+': título deve ter até 60 caracteres')
  if not preserve and not gallery_only and not tag_only and (not goal.get('descricao_complementar') or (not description_only and not goal.get('categoria'))):raise CatalogError(sku+': descrição e categoria obrigatórias')
  before_hashes=row.get('before_hashes')
  if not isinstance(before_hashes,list) or len(before_hashes)!=len(before.get('anexos',[])) or any(not re.fullmatch('[a-f0-9]{64}',h) for h in before_hashes):raise CatalogError(sku+': faltam hashes ordenados da galeria anterior')
  expected=config.get('image_count_overrides',{}).get(sku,config.get('images_per_sku',8))
  images=row.get('images',[])
  if preserve or description_only or metadata_only or tag_only:
   if [i['sha256'] for i in images]!=before_hashes:raise CatalogError(sku+': preservação deve manter a galeria original exatamente')
  elif len(images)!=expected:raise CatalogError(sku+': quantidade de imagens incorreta')
  for item in images:
   allowed_provenance=['ai_generated','existing_approved_ai']+(['existing_original_preserved'] if preserve or description_only or metadata_only or tag_only else [])
   if not item.get('approved') or item.get('provenance') not in allowed_provenance:raise CatalogError(sku+': imagem sem aprovação/proveniência IA')
   if not re.fullmatch('[a-f0-9]{64}',item.get('sha256','')) or not (item.get('url') or item.get('file')):raise CatalogError(sku+': referência de imagem incompleta')
   if item.get('file') and hashlib.sha256(Path(item['file']).read_bytes()).hexdigest()!=item['sha256']:raise CatalogError(sku+': bytes da imagem mudaram após aprovação')
   if item['provenance']=='ai_generated':
    if not item.get('file') or item.get('generation_tool')!='image_gen' or not item.get('reference_files'):raise CatalogError(sku+': imagem IA sem origem real e ferramenta registradas')
    if any(not Path(reference).is_file() for reference in item['reference_files']):raise CatalogError(sku+': referência real da imagem não está disponível para auditoria')
    with Image.open(item['file']) as generated:
     if generated.format!='JPEG' or generated.mode!='RGB' or generated.size!=(1200,1200) or generated.getexif():raise CatalogError(sku+': exportar imagem nova JPEG RGB 1200x1200 sem EXIF')
  price=float(goal.get('preco') or 0)
  if price<=0 and not preserve:raise CatalogError(sku+': preço zerado exige decisão de preço antes da API')
  if float(before.get('preco') or 0)>0 and price!=float(before['preco']):raise CatalogError(sku+': preço positivo existente deve ser preservado')
  if price!=float(before.get('preco') or 0) and not(config.get('allow_placeholder_price') and price==float(config.get('placeholder_price',0.01))):raise CatalogError(sku+': preço provisório não autorizado pela política')
  allowed_tags=set(map(str,config.get('status_group_tag_ids',[])))
  if set(map(str,row.get('before_tags',[])))-allowed_tags!=set(map(str,row.get('tags',[])))-allowed_tags:raise CatalogError(sku+': tags de outros grupos foram alteradas')
  if before.get('tipoVariacao')=='V':
   parent=byid.get(str(before.get('idProdutoPai')))
   if not parent or parent['before'].get('tipoVariacao')!='P':raise CatalogError(sku+': incluir o pai e todos os irmãos no plano')
  if before.get('tipoVariacao')=='P':
   children={str(x['variacao']['id']) for x in before.get('variacoes',[])}
   if not children.issubset(byid):raise CatalogError(sku+': plano de família incompleto')
   if not same_family_references(before.get('variacoes'),goal.get('variacoes'),config.get('allow_amp_unit_normalization',False)):raise CatalogError(sku+': IDs, grades semânticas e preços das variações devem ser preservados')
   for child in children:
    if str(byid[child]['before'].get('idProdutoPai'))!=str(before['id']):raise CatalogError('Vínculo familiar inconsistente')
    ref=next(v['variacao'] for v in goal['variacoes'] if str(v['variacao']['id'])==child)
    if ref['grade']!=byid[child]['wanted']['grade']:raise CatalogError('Grade do filho não corresponde à referência do pai')
   parent_changes=bool(diff(before,goal,('anexos',)) or row['before_tags']!=row['tags'] or [i['sha256'] for i in row['images']]!=before_hashes)
   if parent_changes:
    for child in children:
     sibling=byid[child]
     if sibling.get('preserve_only') and float(sibling['wanted'].get('preco') or 0)<=0:raise CatalogError('Pai não pode ser gravado: irmão preservado com preço zero não pode ser restaurado pela API sem mudar seu preço')
 return records

class Publisher:
 def __init__(self,client,config=None):self.client=client;self.config=config or {};self.root=client.audit_dir/'transactions'
 def _hashes(self,product):return self.client.gallery_hashes(product)
 def _verify(self,product,tags,row):
  if diff(product,row['wanted'],('anexos',)) or sorted(map(str,tags))!=sorted(map(str,row['tags'])):raise ConflictError('Campos ou tags divergentes após escrita')
  hashes=self._hashes(product)
  if hashes!=[i['sha256'] for i in row['images']]:raise ConflictError('Galeria divergente após escrita')
  return {'verified':True,'product':product,'tags':tags,'hashes':hashes,'images':len(hashes)}
 def _urls(self,row):
  urls=[]
  for item in row['images']:
   url=item.get('url')
   if url:
    try:
     if hashlib.sha256(self.client.fetch(url)).hexdigest()!=item['sha256']:url=None
    except CatalogError:url=None
   if not url:
    if not item.get('file'):raise CatalogError('Imagem aprovada não tem URL válida nem cópia local')
    url=self.client.upload(item['file'])
    if hashlib.sha256(self.client.fetch(url)).hexdigest()!=item['sha256']:raise CatalogError('Bytes divergentes após hospedagem')
   urls.append(url)
  return urls
 def publish(self,plan,role='gestor'):
  if role!='gestor':raise CatalogError('Somente o gestor pode gravar na Olist')
  rows=validate_plan(plan,self.config)
  for row in rows:
   missing=v2_missing_required(row['wanted'])
   if missing:raise CatalogError(f"{row['wanted']['codigo']}: preencher antes do envio V2: {', '.join(missing)}")
  self.client.identity(self.config.get('expected_account_suffix','0160'))
  byid={str(row['before']['id']):row for row in rows};order=sorted(byid,key=lambda id:(byid[id]['before'].get('tipoVariacao')!='P',id));states={}
  # Validate *every* member before touching the parent. No partial-family optimistic plan.
  resuming=any((self.root/id/'attempt.json').exists() for id in order)
  for id in ([] if resuming else order):
   row=byid[id];folder=self.root/id;attempt=folder/'attempt.json'
   if attempt.exists():continue
   current=self.client.product(id);tags=self.client.tags(id)
   if diff(current,row['before']) or tags!=sorted(map(str,row['before_tags'])):raise ConflictError('Cadastro mudou desde o planejamento: '+id)
   if 'before_hashes' in row and self._hashes(current)!=row['before_hashes']:raise ConflictError('Fotos mudaram desde o planejamento: '+id)
  for id in order:
   row=byid[id];folder=self.root/id;folder.mkdir(parents=True,exist_ok=True);attempt=folder/'attempt.json'
   current=self.client.product(id);tags=self.client.tags(id)
   if attempt.exists():
    prior=json.loads(attempt.read_text(encoding='utf-8'))
    if prior['wanted']!=row['wanted'] or prior['hashes']!=[i['sha256'] for i in row['images']]:raise UncertainWrite('Plano mudou depois de uma tentativa; exige reconciliação independente')
    try:result=self._verify(current,tags,row)
    except CatalogError:raise UncertainWrite('Tentativa anterior não conciliada; não reenviar automaticamente') from None
    mutated=True
   else:
    changes=diff(current,row['before'],('anexos',));parent=states.get(str(row['before'].get('idProdutoPai','0')))
    if parent and not parent.get('mutation_applied'):parent=None
    if parent:
     changes={key:value for key,value in changes.items() if not ((key in PROPAGATED and normalize(current).get(key)==normalize(parent['product']).get(key)) or (key in ['nome','grade'] and normalize(current).get(key)==normalize(row['wanted']).get(key)))}
     grade=current.get('grade')
     if 'nome' in changes and isinstance(grade,dict) and grade and grade==row['before'].get('grade'):
      generated_name=parent['product']['nome']+' - '+' - '.join(map(str,grade.values()))
      if current['nome']==generated_name:changes.pop('nome')
    if changes:raise ConflictError('Mudança concorrente não explicada: '+id)
    allowed_tags=[sorted(map(str,row['before_tags'])),sorted(map(str,row['tags']))]
    if parent:allowed_tags.append(parent['tags'])
    if tags not in allowed_tags:raise ConflictError('Tags mudaram durante a transação: '+id)
    actual=self._hashes(current);before_hashes=row.get('before_hashes')
    if before_hashes is not None and actual!=before_hashes and not(parent and actual==parent['hashes']):raise ConflictError('Fotos alteradas sem explicação: '+id)
    mutated=False
    try:result=self._verify(current,tags,row)
    except ConflictError:
     urls=self._urls(row);fresh=self.client.product(id);fresh_tags=self.client.tags(id)
     if diff(fresh,current) or fresh_tags!=tags:raise ConflictError('Cadastro mudou durante preparo das fotos: '+id)
     atomic_save(attempt,{'before':current,'before_tags':tags,'wanted':row['wanted'],'tags':row['tags'],'hashes':[i['sha256'] for i in row['images']],'urls':urls})
     response=self.client.call(WRITE_ENDPOINT,produto=full_payload(row['wanted'],urls,row['tags']));atomic_save(folder/'response.json',response)
     result=self._verify(self.client.product(id),self.client.tags(id),row)
     mutated=True
   result['mutation_applied']=mutated;states[id]=result;atomic_save(folder/'verified.json',result)
  # Children may update the parent's references; verify the entire family once more.
  for id,row in byid.items():states[id]=self._verify(self.client.product(id),self.client.tags(id),row)
  atomic_save(self.root/'verified-plan.json',{'verified':True,'records':states});return states
