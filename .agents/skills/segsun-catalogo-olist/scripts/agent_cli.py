"""Codex runner: local queue/control; only reviewed gestor apply writes Olist."""
from __future__ import annotations
import argparse,hashlib,json,os,sys,time,uuid
from pathlib import Path
from datetime import datetime,timezone,timedelta
from zoneinfo import ZoneInfo
from contextlib import contextmanager
from catalog import OlistClient,Publisher,CatalogError,atomic_save,canonical_fingerprint,plan_records
from queue_store import QueueStore,QueueConflict

SKILL=Path(__file__).resolve().parents[1]
CONFIG=json.loads(Path(os.environ.get('SEGSUN_CATALOG_CONFIG',SKILL/'config.json')).read_text(encoding='utf-8-sig'))
STATE=Path(CONFIG['state_root']);STATE.mkdir(parents=True,exist_ok=True)
ROLES=['gestor','demanda-controle','produtor','revisor-auditor']
def stamp():return int(time.time())
def read(path):return json.loads(Path(path).read_text(encoding='utf-8-sig'))
def emit(value):print(json.dumps(value,ensure_ascii=False,default=str),flush=True)
def queue():return QueueStore(STATE/'queue.db')
def dashboard_scope():
 raw=os.environ.get('SEGSUN_CATALOG_PREVIEW_IDS')
 return set(raw.split(',')) if raw is not None else None
def client(directory):return OlistClient(os.environ.get('OLIST_SESSION_TOKEN',''),directory)
@contextmanager
def file_lock(path,timeout=1800):
 import msvcrt
 path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
 with path.open('a+b') as stream:
  stream.seek(0,2)
  if stream.tell()==0:stream.write(b'0');stream.flush()
  deadline=time.monotonic()+timeout
  while True:
   stream.seek(0)
   try:msvcrt.locking(stream.fileno(),msvcrt.LK_NBLCK,1);break
   except OSError:
    if time.monotonic()>=deadline:raise QueueConflict('Outro agente mantém a transação em andamento; retomar sem duplicar')
    time.sleep(.2)
  try:yield
  finally:stream.seek(0);msvcrt.locking(stream.fileno(),msvcrt.LK_UNLCK,1)
def event(role,kind,message,sku=None,job_id=None,metrics=None):
 row=dict(at=stamp(),role=role,kind=kind,message=message)
 if sku:row['sku']=sku
 if job_id is not None:row['job_id']=job_id
 if metrics:row['metrics']=metrics
 with file_lock(STATE/'agent-events.lock'):
  with (STATE/'agent-events.jsonl').open('a',encoding='utf-8') as stream:stream.write(json.dumps(row,ensure_ascii=False)+'\n')
 return row
def job_dir(job):return STATE/'jobs'/f"{job['job_id']:06}-{job['product_id']}"
def active_job(job_id,owner):
 job=queue().get(job_id)
 if not job or job['status']!='processing' or job['lease_owner']!=owner or int(job['lease_until'] or 0)<stamp():raise QueueConflict('Lease não pertence ao gestor ou expirou')
 return job
def family_key(product):return str(product['idProdutoPai']) if product.get('tipoVariacao')=='V' else str(product['id'])
def process_manual_requests(c):
 from dashboard_server import manual_requests_lock
 path=STATE/'manual_requests.json'
 if not path.exists():return []
 with manual_requests_lock(STATE):requests=read(path)
 outcomes=[]
 for request in requests:
  if request.get('status','pending') not in ['pending','resolving']:continue
  resolver=uuid.uuid4().hex
  with manual_requests_lock(STATE):
   current=read(path);reserved=False
   for item in current:
    if item['request_id']!=request['request_id']:continue
    if item.get('status')=='resolving' and int(item.get('resolution_expires_at',0))>stamp():break
    if item.get('status','pending') not in ['pending','resolving']:break
    item.update(status='resolving',resolver=resolver,resolution_expires_at=stamp()+900);reserved=True
   if reserved:atomic_save(path,current)
  if not reserved:continue
  sku=request['sku'];exact=[];page=1
  while True:
   try:r=c.call('produtos.pesquisa.php',pesquisa=sku,situacao='A',pagina=page)
   except CatalogError as error:
    response=getattr(error,'response',{})
    if str(response.get('codigo_erro'))=='20':break
    raise
   exact.extend(x['produto'] for x in r.get('produtos',[]) if x['produto'].get('codigo')==sku)
   if page>=int(r.get('numero_paginas') or 1):break
   page+=1
  if len(exact)!=1:
   outcome=dict(status='needs_information',reason='SKU exato ativo não localizado de forma única')
  else:
   snapshot=c.snapshot(exact[0]['id']);p=snapshot['product']
   item=dict(id=p['id'],sku=sku,fingerprint=snapshot['fingerprint'],family_id=family_key(p),request_id=request['request_id'],instructions=request.get('instructions',''))
   job=queue().observe_manual(item,now=stamp(),priority=100 if request.get('priority')=='urgent' else 0,skip_wait=request.get('skip_wait') is True,note=request.get('instructions',''))
   atomic_save(job_dir(job)/'manual-request.json',request);outcome=dict(status='queued',job_id=job['job_id'])
   event('demanda-controle','manual_task_queued',request.get('instructions') or 'Tarefa manual adicionada',sku,job['job_id'])
  with manual_requests_lock(STATE):
   current=read(path)
   for row in current:
    if row['request_id']==request['request_id'] and row.get('resolver')==resolver:row.update(outcome,updated_at=stamp())
   atomic_save(path,current)
  outcomes.append(dict(request_id=request['request_id'],**outcome))
 return outcomes
def discovery_due(local, hours, last_at):
 """A delayed heartbeat must not mistake an old empty queue for a fresh scan."""
 slots=[]
 for delta in (0,1):
  day=(local-timedelta(days=delta)).date()
  for hour in hours:
   if type(hour) is int and 0<=hour<24:
    slot=datetime.combine(day,datetime.min.time(),local.tzinfo).replace(hour=hour)
    if slot<=local:slots.append(slot.timestamp())
 latest=max(slots,default=None)
 return latest is not None and (not isinstance(last_at,(int,float)) or isinstance(last_at,bool) or last_at<latest or last_at>local.timestamp()+60)

def doctor(_):
 c=client(STATE/'diagnostics');identity=c.identity(CONFIG['account_suffix']);defs=c.tag_definitions()
 ids={str(t['id']):t for t in defs}
 for id,name in [(CONFIG['pending_tag_id'],CONFIG['pending_tag_name']),(CONFIG['ready_tag_id'],CONFIG['ready_tag_name'])]:
  if id not in ids or ids[id]['nome']!=name:raise CatalogError('Taxonomia Olist diferente da configuração')
 emit(dict(connected=True,**identity,queue=queue().summary(stamp()),timezone=CONFIG['timezone'],discovery=CONFIG['discovery_hours'],production=CONFIG['production_hours'],credential='Windows DPAPI; não exibida'))
def scan(args):
 started=stamp();folder=STATE/'scans'/str(started);c=client(folder);c.identity(CONFIG['account_suffix']);rows=[]
 scope=dashboard_scope()
 for basic in c.list_pending(CONFIG['pending_tag_id']):
  if scope is not None and str(basic['id']) not in scope:continue
  s=c.snapshot(basic['id']);p=s['product']
  if p.get('situacao')=='A' and CONFIG['pending_tag_id'] in s['tags']:rows.append(dict(id=p['id'],sku=p['codigo'],fingerprint=s['fingerprint'],family_id=family_key(p)))
 observed_at=stamp()
 with file_lock(STATE/'control.lock'):result=queue().observe(rows,now=observed_at,full_scan=scope is None,scan_started_at=started,manual_start=getattr(args,'manual_start',False),authorized_ids=scope)
 manual=process_manual_requests(c) if scope is None else []
 atomic_save(folder/'scan.json',dict(started_at=started,completed_at=stamp(),items=rows,result=result,manual=manual,scoped=scope is not None))
 if scope is None:atomic_save(STATE/'last_scan.json',dict(at=stamp(),tag_count=len(rows),folder=str(folder)))
 event('demanda-controle','scan_complete' if scope is None else 'selection_checked',f'{len(rows)} produtos marcados encontrados',metrics={'pending_discovered':len(rows)})
 emit(dict(scanned=len(rows),manual=manual,queue=queue().summary(stamp())))
def claim(args):
 owner=args.owner or 'gestor-'+uuid.uuid4().hex
 # Only manual requests are resolved here. Do not discover new tags at production times.
 if (STATE/'manual_requests.json').exists():
  pending=[r for r in read(STATE/'manual_requests.json') if r.get('status','pending')=='pending' or (r.get('status')=='resolving' and int(r.get('resolution_expires_at',0))<=stamp())]
  if pending:
   c=client(STATE/'manual-resolution'/str(stamp()));c.identity(CONFIG['account_suffix']);process_manual_requests(c)
 job=queue().claim(owner,now=stamp(),allowed_ids=dashboard_scope())
 if job:event('gestor','job_claimed','Tarefa madura reservada para produção',job['sku'],job['job_id'])
 emit(dict(owner=owner,job=job,queue=queue().summary(stamp())))
def snapshot(args):
 from catalog import v2_missing_required
 job=active_job(args.job_id,args.owner);directory=job_dir(job);c=client(directory);c.identity(CONFIG['account_suffix']);primary=c.product(job['product_id']);tags=c.tags(primary['id'])
 if (dashboard_scope() is not None or job.get('origin','tag')!='manual') and CONFIG['pending_tag_id'] not in tags:
  done=queue().finish(job['job_id'],args.owner,'cancelled',stamp(),note='Tag removida antes da produção; conferência atual somente leitura')
  event('gestor','job_cancelled','Tag removida pelo time; produção cancelada',job['sku'],job['job_id']);emit(dict(cancelled=True,job=done));return
 ids=[str(primary['id'])]
 if primary.get('tipoVariacao')=='V':ids=[str(primary['idProdutoPai'])]
 root=c.product(ids[0]) if ids[0]!=str(primary['id']) else primary
 if root.get('tipoVariacao')=='P':ids=[str(root['id'])]+[str(x['variacao']['id']) for x in root['variacoes']]
 rows={};components={}
 for id in ids:
  row=c.snapshot(id,download_images=True);rows[id]=row
  for part in row['product'].get('kit',[]) or []:
   component=str(part['item']['id_produto'])
   if component not in components:components[component]=c.snapshot(component,download_images=True)
 queue().heartbeat(job['job_id'],args.owner,stamp())
 preflight=[dict(sku=row['product']['codigo'],missing_v2=v2_missing_required(row['product']),images=len(row.get('images',[]))) for row in rows.values()]
 result=dict(job=job,at=stamp(),records=rows,components=components,preflight=preflight,first_observation_fingerprint=job['fingerprint'],current_fingerprint=canonical_fingerprint(primary,tags))
 atomic_save(directory/'production-snapshot.json',result);event('demanda-controle','snapshot_ready','Estado atual e fotos reais coletados para comparar os ajustes do time',job['sku'],job['job_id'])
 emit(dict(job=job,artifact=str(directory/'production-snapshot.json'),family_members=len(rows),components=len(components),preflight=preflight))
def apply(args):
 with file_lock(STATE/'control.lock'):_apply_locked(args)
def _apply_locked(args):
 if args.role!='gestor':raise CatalogError('Somente o gestor grava na Olist')
 config=dict(CONFIG)
 solo=getattr(args,'manual_solo_review',False)
 reviewer='gestor-manual' if solo else 'revisor-auditor'
 config['manual_solo_review']=solo
 job=active_job(args.job_id,args.owner);plan=read(args.plan);approval=read(args.review)
 expected=hashlib.sha256(Path(args.plan).read_bytes()).hexdigest()
 if approval.get('approved') is not True or approval.get('reviewer')!=reviewer or approval.get('plan_sha256')!=expected or (solo and approval.get('review_mode')!='solo'):raise CatalogError('Aprovação ausente ou plano alterado depois da revisão')
 c=client(job_dir(job));c.identity(CONFIG['account_suffix'])
 if getattr(args,'destination_tag',None):
  requested=str(args.destination_tag)
  if approval.get('destination_tag')!=requested or requested==str(CONFIG['pending_tag_id']):raise CatalogError('Tag de destino não está vinculada ao parecer')
  tags={str(tag['id']):tag for tag in c.tag_definitions()}
  target=tags.get(requested,{});pending=tags.get(str(CONFIG['pending_tag_id']),{})
  if not target or not pending or target.get('id_grupo')!=pending.get('id_grupo'):raise CatalogError('Tag de destino não pertence ao grupo de situação')
  config.update(ready_tag_id=requested,ready_tag_name=target['nome'],status_group_tag_ids=[id for id,tag in tags.items() if tag.get('id_grupo')==pending.get('id_grupo')])
 persisted=job_dir(job)/'reviewed-plan.json'
 if persisted.exists() and hashlib.sha256(persisted.read_bytes()).hexdigest()!=expected:raise CatalogError('Plano do job já possui journal; reavaliar sem substituir o plano auditado')
 rows=plan_records(plan)
 if str(job['product_id']) not in {str(r['before']['id']) for r in rows}:raise CatalogError('Plano não corresponde à tarefa reservada')
 for row in rows:
  current=c.product(row['before']['id']);tags=c.tags(current['id'])
  if family_key(current)!=str(job['family_id']) or family_key(row['before'])!=str(job['family_id']):raise CatalogError('Plano contém produto de outra família fora da tarefa autorizada')
  if row.get('preserve_only'):continue
  if dashboard_scope() is not None and str(current['id']) not in dashboard_scope():raise CatalogError('Produto fora da lista autorizada no painel')
  status_tags=set(map(str,row['tags']))&set(config['status_group_tag_ids'])
  if status_tags!={config['ready_tag_id']}:raise CatalogError('Plano ativo precisa terminar com a tag '+config['ready_tag_name'])
  if str(current['id'])==str(job['product_id']):
   own_attempt=(job_dir(job)/'transactions'/str(current['id'])/'attempt.json').exists()
   if (dashboard_scope() is not None or job.get('origin','tag')!='manual') and CONFIG['pending_tag_id'] not in tags and not own_attempt:raise CatalogError('Tag removida pelo time: reavaliar sem sobrescrever')
  else:
   related=[r for r in queue().due(stamp()) if str(r['product_id'])==str(current['id'])]
   if not related:raise CatalogError('Familiar sem autorização madura deve usar preserve_only')
   if not any(r.get('origin','tag')=='manual' for r in related) and CONFIG['pending_tag_id'] not in tags:raise CatalogError('Tag do familiar foi removida pelo time; preservar em vez de produzir')
 persisted.parent.mkdir(parents=True,exist_ok=True);persisted.write_bytes(Path(args.plan).read_bytes());atomic_save(job_dir(job)/'review.json',approval)
 event('gestor','write_started','Plano auditado em gravação; preservação integral da família',job['sku'],job['job_id'])
 publication_returned=False
 try:
  verified=Publisher(c,config).publish(plan,role='gestor')
  publication_returned=True
  completed=[str(row['wanted']['id']) for row in rows if not row.get('preserve_only')]
  for id in completed:
   if config['pending_tag_id'] in verified[id]['tags'] or config['ready_tag_id'] not in verified[id]['tags']:raise CatalogError('Transição de tag final ainda não comprovada')
  queue().complete_related(completed,args.owner,stamp(),note='Publisher confirmou produtos, fotos e remoção da tag pendente')
  done=queue().finish(job['job_id'],args.owner,'done',stamp(),note='Plano salvo e conferido: '+str(c.audit_dir/'transactions'/'verified-plan.json'))
  if done['status']!='done':raise QueueConflict('A fila detectou alteração durante a execução; conciliar antes de declarar conclusão')
 except Exception as error:
  latest=queue().get(job['job_id'])
  attempted=publication_returned or any((job_dir(job)/'transactions').glob('*/attempt.json'))
  outcome='needs_reconciliation' if attempted else 'blocked'
  note='Gravação ou validação interrompida; auditar snapshots e journals antes de qualquer repetição' if attempted else 'Envio do cadastro não iniciado: '+str(error)
  if not attempted:
   persisted.unlink(missing_ok=True)
  if latest['status']=='processing' and latest['lease_owner']==args.owner:queue().finish(job['job_id'],args.owner,outcome,stamp(),note=note)
  event('gestor',outcome,note,job['sku'],job['job_id']);raise
 event('gestor','job_done','Cadastro salvo e conferido na Olist',job['sku'],job['job_id'],metrics={'skus_completed':len(completed),'images_verified':sum(len(verified[id]['hashes']) for id in completed)})
 emit(dict(verified=True,job=done,completed_ids=completed,artifact=str(c.audit_dir/'transactions'/'verified-plan.json')))
def reconcile(args):
 from catalog import diff,PROPAGATED
 with file_lock(STATE/'control.lock'):
  job=queue().get(args.job_id);evidence=read(args.evidence)
  solo=getattr(args,'manual_solo_review',False)
  reviewer='gestor-manual' if solo else 'revisor-auditor'
  if evidence.get('reviewer')!=reviewer or (solo and evidence.get('review_mode')!='solo') or evidence.get('job_id')!=job['job_id'] or str(evidence.get('product_id'))!=str(job['product_id']) or evidence.get('outcome')!=args.outcome:raise CatalogError('Conciliação exige parecer estruturado do revisor para esta tarefa e decisão')
  c=client(job_dir(job));c.identity(CONFIG['account_suffix']);saved=job_dir(job)/'reviewed-plan.json'
  attempts=list((job_dir(job)/'transactions').glob('*/attempt.json'))
  if solo and getattr(args,'confirmed_validation_rejection',False):
   folder=job_dir(job)
   error=read(folder/'last-api-error.json')
   rows=error.get('response',{}).get('registros',[])
   failure=rows[0].get('registro',{}) if len(rows)==1 else {}
   messages={item.get('erro') for item in failure.get('erros',[])}
   expected_errors={'A unidade do produto deve ser informada','A origem do produto deve ser informada'}
   if args.outcome!='retry' or job['status']!='needs_reconciliation' or len(attempts)!=1 or error.get('endpoint')!='produto.alterar.php' or str(failure.get('codigo_erro'))!='31' or messages!=expected_errors:raise CatalogError('Recusa de validação não confirmada')
   attempt=read(attempts[0]);actual=c.snapshot(job['product_id'],download_images=True)
   previous=read(saved)
   expected_rows=plan_records(previous)
   if len(expected_rows)!=1 or str(expected_rows[0]['before']['id'])!=str(job['product_id']) or evidence.get('plan_sha256')!=hashlib.sha256(saved.read_bytes()).hexdigest():raise CatalogError('Parecer não corresponde ao plano recusado')
   changes=diff(actual['product'],attempt['before'])
   accepted=evidence.get('observed_logistics',{})
   logistics={'peso_liquido','peso_bruto','alturaEmbalagem','comprimentoEmbalagem','larguraEmbalagem'}
   if set(changes)!=set(accepted) or not set(accepted)<=logistics or any(actual['product'].get(key)!=value for key,value in accepted.items()) or actual['tags']!=attempt['before_tags'] or actual['hashes']!=expected_rows[0]['before_hashes']:raise CatalogError('Cadastro mudou após a recusa; manter conciliação')
   archive=folder/'rejected-validation'/str(stamp());archive.mkdir(parents=True,exist_ok=False)
   for item in [attempts[0],saved,folder/'review.json',folder/'last-api-error.json']:
    item.replace(archive/item.name)
   result=queue().reconcile(args.job_id,args.owner,stamp(),'retry','Recusa de validação conferida. Preservar logística atual na próxima leitura. Arquivo: '+str(archive))
   emit(result);return
  solo_done=solo and args.outcome=='done' and len(attempts)==1 and evidence.get('destination_tag')=='361177656'
  if solo and not solo_done and (attempts or args.outcome!='retry' or job['status'] not in {'needs_reference','waiting_images'}):raise CatalogError('Retomada manual só pode resolver dependência sem escrita anterior')
  if attempts:
   if not saved.exists() or evidence.get('plan_sha256')!=hashlib.sha256(saved.read_bytes()).hexdigest():raise CatalogError('Parecer não está vinculado ao plano exato da escrita')
   plan=read(saved);rows=sorted(plan_records(plan),key=lambda r:r['before'].get('tipoVariacao')!='P');states={}
   for row in rows:
    id=str(row['before']['id']);s=c.snapshot(id,download_images=True);actual=s['product'];tags=s['tags'];hashes=s['hashes'];attempt=job_dir(job)/'transactions'/id/'attempt.json'
    if args.outcome=='done' or attempt.exists():
     if diff(actual,row['wanted'],('anexos',)) or tags!=sorted(map(str,row['tags'])) or hashes!=[i['sha256'] for i in row['images']]:raise CatalogError('Escrita ainda não comprovada; manter bloqueio, sem reenviar')
     if solo_done:
      if len(rows)!=1 or '361177656' not in tags or CONFIG['pending_tag_id'] in tags:raise CatalogError('Destino manual não comprovado')
      atomic_save(job_dir(job)/'transactions'/id/'verified.json',dict(verified=True,product=actual,tags=tags,hashes=hashes,images=len(hashes)))
    elif args.outcome=='retry':
     changes=diff(actual,row['before'],('anexos',));parent=states.get(str(row['before'].get('idProdutoPai','0')))
     if parent:changes={k:v for k,v in changes.items() if not ((k in PROPAGATED and actual.get(k)==parent['product'].get(k)) or (k in ['nome','grade'] and actual.get(k)==row['wanted'].get(k)))}
     if changes or (hashes!=row['before_hashes'] and not(parent and hashes==parent['hashes'])):raise CatalogError('Membro sem escrita mudou além da propagação conhecida; reavaliar o plano')
     allowed=[sorted(map(str,row['before_tags'])),sorted(map(str,row['tags']))]+([parent['tags']] if parent else [])
     if tags not in allowed:raise CatalogError('Tags concorrentes desconhecidas durante conciliação')
    else:raise CatalogError('Não cancelar transação de família parcialmente gravada')
    states[id]=s
  else:
   s=c.snapshot(job['product_id'],download_images=True)
   if evidence.get('current_fingerprint')!=s['fingerprint']:raise CatalogError('Parecer não corresponde à leitura atual do cadastro')
   if args.outcome=='done' and (CONFIG['ready_tag_id'] not in s['tags'] or CONFIG['pending_tag_id'] in s['tags']):raise CatalogError('Conclusão não comprovada na Olist')
   if args.outcome=='cancelled' and job.get('origin','tag')!='manual' and CONFIG['pending_tag_id'] in s['tags']:raise CatalogError('Tag pendente ainda está presente')
  result=queue().reconcile(args.job_id,args.owner,stamp(),args.outcome,args.note+' Parecer: '+str(Path(args.evidence).resolve()))
  event('gestor' if solo else 'revisor-auditor','reconciliation_verified','Leitura atual comprovou a decisão de conciliação',job['sku'],job['job_id']);emit(result)
def main():
 parser=argparse.ArgumentParser();sub=parser.add_subparsers(dest='command',required=True)
 for name in ['doctor','tags','categories','scan','summary','wake','list','refresh-local-queue']:sub.add_parser(name)
 sub.choices['scan'].add_argument('--manual-start',action='store_true',help='Executar a fila observada agora, sob pedido explícito do gestor')
 lookup=sub.add_parser('lookup-fiscal-reference');lookup.add_argument('query');lookup.add_argument('--limit',type=int,default=8)
 ncm=sub.add_parser('fill-verified-plate-ncm');ncm.add_argument('--job-id',type=int,required=True)
 inspect=sub.add_parser('inspect-write');inspect.add_argument('--job-id',type=int,required=True)
 descriptions=sub.add_parser('snapshot-platform-descriptions')
 sub.add_parser('preview-photo-queue')
 publish_descriptions=sub.add_parser('apply-platform-descriptions');publish_descriptions.add_argument('--snapshot',required=True);publish_descriptions.add_argument('--descriptions',required=True);publish_descriptions.add_argument('--review-alarm-title',action='store_true')
 c=sub.add_parser('claim');c.add_argument('--owner')
 for name in ['snapshot','heartbeat','release','finish','reconcile','apply']:
  p=sub.add_parser(name);p.add_argument('--job-id',type=int,required=True);p.add_argument('--owner',required=True)
  if name in ['release','finish','reconcile']:p.add_argument('--note',default='')
  if name=='finish':p.add_argument('--status',choices=['blocked','needs_reference','waiting_images','needs_reconciliation'],required=True)
  if name=='reconcile':
   p.add_argument('--outcome',choices=['done','retry','cancelled'],required=True);p.add_argument('--evidence',required=True)
   p.add_argument('--manual-solo-review',action='store_true');p.add_argument('--confirmed-validation-rejection',action='store_true')
  if name=='apply':
   p.add_argument('--plan',required=True);p.add_argument('--review',required=True);p.add_argument('--role',choices=ROLES,default='gestor')
   p.add_argument('--manual-solo-review',action='store_true');p.add_argument('--destination-tag')
 e=sub.add_parser('event');e.add_argument('--role',choices=ROLES,required=True);e.add_argument('--kind',required=True);e.add_argument('--message',required=True);e.add_argument('--sku');e.add_argument('--job-id',type=int);e.add_argument('--metrics')
 args=parser.parse_args()
 if args.command=='refresh-local-queue':
  from refresh_queue import refresh_queue
  c=client(STATE/'queue-refresh');c.identity(CONFIG['account_suffix'])
  with file_lock(STATE/'control.lock'):
   emit(refresh_queue(c,queue(),STATE,CONFIG['pending_tag_id']))
 elif args.command=='doctor':doctor(args)
 elif args.command=='preview-photo-queue':
  c=client(STATE/'diagnostics');c.identity(CONFIG['account_suffix'])
  pending=[item for item in c.list_pending(CONFIG['pending_tag_id']) if item.get('situacao')=='A']
  groups={}
  pending_ids={str(item['id']) for item in pending}
  def register_parent(parent):
   children={str(entry['variacao']['id']) for entry in parent.get('variacoes',[])}
   members=children|{str(parent['id'])}
   group={'id':str(parent['id']),'sku':parent['codigo'],'name':parent['nome'],
          'kind':'kit' if parent.get('classe_produto')=='K' or parent['nome'].lower().startswith('kit ') else 'family',
          'outside_tag':len(members-pending_ids)}
   for member in members:groups[member]=group
  for item in pending:
   if item.get('tipoVariacao')=='P':register_parent(c.product(item['id']))
  rows=[]
  for item in pending:
   pid=str(item['id'])
   if pid not in groups and item.get('tipoVariacao')=='V':
    parent_id=c.product(pid).get('idProdutoPai')
    if parent_id:register_parent(c.product(parent_id))
   group=groups.get(pid,{'id':pid,'sku':item['codigo'],'name':item['nome'],
                         'kind':'kit' if item['nome'].lower().startswith('kit ') else 'simple','outside_tag':0})
   rows.append({'id':pid,'sku':item['codigo'],'name':item['nome'],'images':None,'group':group})
  emit({'products':rows,'at':stamp()})
 elif args.command=='apply-platform-descriptions':
  from catalog import review_fingerprint
  from html import unescape
  import re
  scope=Path(args.snapshot).resolve()
  if scope.parent!= (STATE/'description-review').resolve():raise CatalogError('Pasta de leitura fora do fluxo de revisão')
  texts=read(args.descriptions);snapshots=[read(path) for path in (scope/'snapshots').glob('*.json')]
  selected={str(row['product']['id']):row for row in snapshots if '361177656' in row['tags'] and row['product']['codigo'] in texts}
  if not selected or len(selected)!=len(texts) or set(texts)!={row['product']['codigo'] for row in selected.values()}:raise CatalogError('O conjunto não corresponde aos SKUs selecionados na tag')
  for sku,body in texts.items():
   opening=re.match(r'^<p>([^<>]+)</p>',body)
   if not opening or not 100<=len(unescape(opening[1]))<=140:raise CatalogError('Abertura inválida: '+sku)
  groups={}
  for pid,row in selected.items():groups.setdefault(family_key(row['product']),[]).append(pid)
  with file_lock(STATE/'control.lock'):
   for key,ids in sorted(groups.items(),key=lambda pair:len(pair[1])):
    folder=scope/'writes'/key;c=client(folder);c.identity(CONFIG['account_suffix']);rows=[]
    if any((folder/'transactions').glob('*/attempt.json')):raise CatalogError('Tentativa anterior neste lote exige releitura antes de reenvio: '+key)
    for pid in ids:
     actual=c.snapshot(pid,download_images=True);before=actual['product'];sku=before['codigo'];tags=actual['tags'];original=selected[pid]
     if actual['fingerprint']!=original['fingerprint'] or '361177656' not in tags:raise CatalogError('Cadastro mudou desde a preparação: '+sku)
     wanted=dict(before,descricao_complementar=texts[sku]);images=[dict(image,approved=True,provenance='existing_original_preserved') for image in actual['images']]
     if sku=='103500' and args.review_alarm_title:wanted['nome']='Kit Alarme Wi-Fi EKAZA EKJM-T3231 com Sensores e Controles'
     record=dict(before=before,wanted=wanted,before_tags=tags,tags=tags,before_hashes=actual['hashes'],images=images)
     record['qa']=dict(approved=True,metadata=True,images=True,reviewer='gestor-manual',review_mode='solo',reviewed_fingerprint=review_fingerprint(record))
     rows.append(record)
    plan={'records':rows};atomic_save(folder/'description-plan.json',plan)
    verified=Publisher(c,dict(CONFIG,manual_solo_review=True,platform_description_only=True,review_alarm_title=args.review_alarm_title)).publish(plan,role='gestor')
    emit({'verified_skus':[row['product']['codigo'] for row in verified.values()]})
 elif args.command=='snapshot-platform-descriptions':
  folder=STATE/'description-review'/str(stamp());c=client(folder);c.identity(CONFIG['account_suffix'])
  tags={str(tag['id']):tag for tag in c.tag_definitions()}
  if tags.get('361177656',{}).get('nome')!='Subir pra plataforma':raise CatalogError('Tag de plataforma não confirmada')
  rows=[]
  for item in c.list_pending('361177656'):
   platform_snapshot=c.snapshot(str(item['id']))
   if '361177656' in platform_snapshot['tags']:
    product=platform_snapshot['product'];rows.append({'sku':product['codigo'],'id':product['id'],'name':product['nome'],'type':product.get('tipoVariacao'),'class':product.get('classe_produto')})
  emit({'folder':str(folder),'count':len(rows),'products':rows})
 elif args.command=='inspect-write':
  from catalog import diff
  job=queue().get(args.job_id);pid=str(job['product_id']);folder=job_dir(job)
  attempt=read(folder/'transactions'/pid/'attempt.json');c=client(folder);c.identity(CONFIG['account_suffix'])
  actual=c.snapshot(pid,download_images=True)
  emit({'sku':job['sku'],'differences':diff(actual['product'],attempt['wanted'],('anexos',)),'tags_match':actual['tags']==attempt['tags'],'images_match':actual['hashes']==attempt['hashes']})
 elif args.command=='fill-verified-plate-ncm':
  from catalog import review_fingerprint
  references={'100475':'4x2PTCOMPOSE+SUPORTE','100477':'4X4CEGACOMP+SUP','100478':'4x22PPTCOMPOSE+SUPORTE','100479':'4x23PPTCOMPOSE+SUPORTE','100481':'4X46PCOMPPT+SUP'}
  with file_lock(STATE/'control.lock'):
   job=queue().get(args.job_id);sku=job['sku'];pid=str(job['product_id'])
   if job['status']!='done' or sku not in references:raise CatalogError('SKU fora das placas concluídas deste lote')
   root=job_dir(job);current=client(root/'ncm-followup');current.identity(CONFIG['account_suffix'])
   observed=current.snapshot(pid,download_images=True);p=observed['product'];tags=observed['tags']
   if '361177656' not in tags or str(CONFIG['pending_tag_id']) in tags:raise CatalogError('Situação do cadastro mudou')
   if p.get('ncm')=='3925.90.90':emit({'verified':True,'sku':sku,'already_set':True});return
   if p.get('ncm'):raise CatalogError('NCM cadastrado deve ser preservado')
   verified=read(root/'transactions'/pid/'verified.json')
   if observed['hashes']!=verified['hashes'] or len(observed['hashes'])!=8:raise CatalogError('Galeria mudou desde a entrega')
   images=[dict(item,approved=True,provenance='existing_approved_ai') for item in observed['images']]
   wanted=dict(p,ncm='3925.90.90')
   row=dict(before=p,wanted=wanted,before_tags=tags,tags=tags,before_hashes=observed['hashes'],images=images,ncm_reference=references[sku])
   row['qa']=dict(approved=True,metadata=True,images=True,reviewer='gestor-manual',review_mode='solo',reviewed_fingerprint=review_fingerprint(row))
   Publisher(current,dict(CONFIG,manual_solo_review=True)).publish({'records':[row]},role='gestor')
   emit({'verified':True,'sku':sku,'ncm':wanted['ncm']})
 elif args.command=='lookup-fiscal-reference':
  c=client(STATE/'diagnostics');c.identity(CONFIG['account_suffix'])
  rows=c.call('produtos.pesquisa.php',pesquisa=args.query,pagina=1).get('produtos',[])
  values=[]
  for row in rows[:max(1,min(args.limit,12))]:
   product=c.product(row['produto']['id'])
   values.append({key:product.get(key) for key in ('codigo','nome','codigo_pelo_fornecedor','ncm','origem','unidade')})
  emit(values)
 elif args.command=='tags':
  c=client(STATE/'diagnostics');c.identity(CONFIG['account_suffix']);emit(c.tag_definitions())
 elif args.command=='categories':
  c=client(STATE/'diagnostics');c.identity(CONFIG['account_suffix']);tree=c.call('produtos.categorias.arvore.php');atomic_save(STATE/'diagnostics'/'categories.json',tree);emit(tree)
 elif args.command=='scan':
  event('demanda-controle','scan_started','Consulta Olist iniciada')
  try:scan(args)
  except Exception as error:
   event('demanda-controle','scan_failed','Consulta Olist falhou: '+type(error).__name__)
   raise
 elif args.command=='claim':claim(args)
 elif args.command=='snapshot':snapshot(args)
 elif args.command=='apply':apply(args)
 elif args.command=='summary':emit(queue().summary(stamp()))
 elif args.command=='list':emit(queue().list_jobs(limit=1000))
 elif args.command=='wake':
  local=datetime.now(ZoneInfo(CONFIG['timezone']));hours=CONFIG['discovery_hours'];production=CONFIG['production_hours']
  stage='discovery' if local.hour in hours else ('production' if local.hour in production else 'outside_schedule')
  try:last_scan=read(STATE/'last_scan.json')
  except (OSError,ValueError):last_scan={}
  last_at=last_scan.get('at') if isinstance(last_scan,dict) else None
  emit(dict(stage=stage,local_time=local.isoformat(),discovery_due=discovery_due(local,hours,last_at),last_scan_at=last_at,queue=queue().summary(stamp())))
 elif args.command=='event':
  metrics=json.loads(args.metrics) if args.metrics else None
  allowed={'images_generated','images_reused','images_verified','skus_completed','images_rejected','seconds_spent'}
  if metrics is not None and (not isinstance(metrics,dict) or not set(metrics)<=allowed or any(type(v) is not int or v<0 or v>10000 for v in metrics.values())):raise ValueError('Métricas devem ser contagens inteiras não negativas dos campos permitidos')
  emit(event(args.role,args.kind,args.message,args.sku,args.job_id,metrics))
 elif args.command=='heartbeat':emit(queue().heartbeat(args.job_id,args.owner,stamp()))
 elif args.command=='release':emit(queue().release(args.job_id,args.owner,stamp(),args.note))
 elif args.command=='finish':emit(queue().finish(args.job_id,args.owner,args.status,stamp(),args.note))
 elif args.command=='reconcile':
  reconcile(args)
if __name__=='__main__':
 try:main()
 except (CatalogError,QueueConflict,ValueError,KeyError) as error:
  emit(dict(ok=False,error=str(error),error_type=type(error).__name__));sys.exit(2)
