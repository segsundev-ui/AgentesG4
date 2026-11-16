"""Loopback-only dashboard. Reads local state; never accesses Olist credentials."""
from __future__ import annotations
import argparse,contextlib,datetime as dt,hmac,json,mimetypes,os,re,secrets,sqlite3,threading,time,uuid,subprocess,sys
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs,urlsplit

_MANUAL_LOCK=threading.RLock()

@contextlib.contextmanager
def manual_requests_lock(state_root,timeout=10):
    """Shared with CLI: OS lock releases automatically if either process exits."""
    root=Path(state_root);root.mkdir(parents=True,exist_ok=True)
    with _MANUAL_LOCK:
        with (root/'manual_requests.lock').open('a+b') as stream:
            stream.seek(0,2)
            if stream.tell()==0:stream.write(b'\0');stream.flush()
            deadline=time.monotonic()+timeout
            while True:
                try:
                    stream.seek(0)
                    if os.name=='nt':
                        import msvcrt
                        msvcrt.locking(stream.fileno(),msvcrt.LK_NBLCK,1)
                    else:
                        import fcntl
                        fcntl.flock(stream,fcntl.LOCK_EX|fcntl.LOCK_NB)
                    break
                except (OSError,BlockingIOError):
                    if time.monotonic()>=deadline:raise TimeoutError('A fila está sendo atualizada. Tente novamente.')
                    time.sleep(.05)
            try:yield
            finally:
                stream.seek(0)
                if os.name=='nt':
                    import msvcrt
                    msvcrt.locking(stream.fileno(),msvcrt.LK_UNLCK,1)
                else:
                    import fcntl
                    fcntl.flock(stream,fcntl.LOCK_UN)

def save_json_atomic(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_name(path.name+'.'+uuid.uuid4().hex+'.tmp')
    try:
        with temp.open('w',encoding='utf-8') as stream:
            json.dump(value,stream,ensure_ascii=False,indent=2);stream.flush();os.fsync(stream.fileno())
        os.replace(temp,path)
    finally:
        if temp.exists():temp.unlink()

def read_json(path,default):
    try:return json.loads(Path(path).read_text(encoding='utf-8-sig'))
    except (OSError,ValueError):return default

def clean_text(value,limit=4000):
    text=str(value or '')[:limit]
    text=re.sub(r'(?i)(token|api[_ -]?key|authorization)\s*[:=]\s*\S+',r'\1=[protegido]',text)
    text=re.sub(r'(?i)\b[A-Z]:[\\/][^\s<>"\']+','[arquivo local]',text)
    return text

def timezone():
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo('America/Sao_Paulo')
    except Exception:return dt.timezone(dt.timedelta(hours=-3))

class DashboardState:
    def __init__(self,config):
        self.config=config;self.root=Path(config['state_root']);self.workspace=Path(config['workspace'])
        self.token=secrets.token_urlsafe(32);self.history_cache=None;self.history_stamp=None

    def operation_health(self,now,events):
        """Report persisted observations, never equate the HTTP process with an ERP worker."""
        def valid_at(value):
            return isinstance(value,(int,float)) and not isinstance(value,bool) and 0<value<=now+60
        scan=read_json(self.root/'last_scan.json',{})
        if not isinstance(scan,dict):scan={}
        successes=[r for r in events if r.get('kind') in {'scan_complete','scan_completed'} and valid_at(r.get('at'))]
        latest=max(successes,key=lambda r:r['at'],default=None)
        at=scan.get('at') if valid_at(scan.get('at')) else None
        count=scan.get('tag_count') if at and isinstance(scan.get('tag_count'),int) and not isinstance(scan.get('tag_count'),bool) else None
        source='last_scan.json' if at else None
        if latest and (not at or latest['at']>at):
            at=latest['at'];count=latest.get('metrics',{}).get('pending_discovered');source='scan_complete'
        failures=[r for r in events if r.get('role')=='demanda-controle' and r.get('kind') in {'scan_failed','scan_error','phase_failed','failed','error'} and valid_at(r.get('at'))]
        failure=max(failures,key=lambda r:r['at'],default=None)
        manual=self.config.get('manual_catalog_only') is True
        hours=[] if manual else sorted({h for h in self.config.get('discovery_hours',[8,13,17]) if isinstance(h,int) and not isinstance(h,bool) and 0<=h<24})
        connection=read_json(self.root/'olist-panel-connection.json',{}) if manual else {}
        if not isinstance(connection,dict):connection={}
        def next_slot(after):
            if not hours:return None
            local=dt.datetime.fromtimestamp(after,timezone())
            for offset in range(3):
                day=local.date()+dt.timedelta(days=offset)
                for hour in hours:
                    candidate=int(dt.datetime.combine(day,dt.time(hour),timezone()).timestamp())
                    if candidate>after:return candidate
            return None
        expected=next_slot(at) if at else None
        overdue=bool(expected and now>expected+900)
        last_event=max((r['at'] for r in events if valid_at(r.get('at'))),default=None)
        failed_after_success=bool(failure and (not at or failure['at']>at))
        return {'dashboard_process':{'alive':True,'pid':os.getpid()},
                'connection':{'status':connection.get('status','unknown'),'at':connection.get('at')},
                'automation':{'status':'not_monitored','last_event_at':last_event,'age_seconds':max(0,now-last_event) if last_event else None,
                              'note':'Produção iniciada por pedido no Codex.' if manual else 'O processo do painel não comprova execução dos agentes. A agenda depende do Codex local ativo.'},
                'olist_read':{'last_success_at':at,'age_seconds':max(0,now-at) if at else None,'tag_count':count,'source':source,
                              'status':'failed' if failed_after_success else 'stale' if overdue else 'success' if at else 'unknown',
                              'last_failure':{'at':failure['at'],'message':clean_text(failure.get('message'))} if failure else None,
                              'next_scheduled_at':next_slot(now),'expected_after_success_at':expected,'overdue':overdue,
                              'grace_seconds':900,'schedule_note':'Consulta ao iniciar manualmente no Codex.' if manual else 'Horário previsto pela configuração; não é garantia de execução.'}}

    def history(self):
        file=self.workspace/'outputs/finalizacao-cadastros-2026-10-30/CONFERENCIA-FINAL.json'
        try:stamp=(file.stat().st_mtime_ns,file.stat().st_size)
        except OSError:return []
        if stamp==self.history_stamp:return self.history_cache
        data=read_json(file,{});rows=[]
        for sku,r in data.get('records',{}).items():
            product=r.get('product',{});proof=file.parent/'status/execucao'/sku/'verified.json'
            try:at=int(proof.stat().st_mtime)
            except OSError:at=int(file.stat().st_mtime)
            rows.append({'sku':sku,'name':product.get('nome',sku),'status':'historical_done','images':r.get('images',len(r.get('hashes',[]))),
                         'at':at,'time_label':'horário do registro local','price':product.get('preco'),'category':product.get('categoria',''),
                         'weight_net':product.get('peso_liquido'),'weight_gross':product.get('peso_bruto'),
                         'shipping':{'length':product.get('comprimentoEmbalagem'),'width':product.get('larguraEmbalagem'),'height':product.get('alturaEmbalagem')},
                         'source':'historical','description':clean_text(product.get('descricao_complementar',''),15000),
                         'notes':clean_text(product.get('obs','')),'type':product.get('tipoVariacao'),'title_length':len(product.get('nome',''))})
        self.history_stamp=stamp;self.history_cache=rows;return rows

    def queue(self):
        file=self.root/'queue.db'
        if not file.exists():return [],[]
        try:
            db=sqlite3.connect(file.resolve().as_uri()+'?mode=ro',uri=True,timeout=2);db.row_factory=sqlite3.Row
            try:
                jobs=[dict(r) for r in db.execute('SELECT * FROM jobs ORDER BY job_id DESC LIMIT 3000')]
                events=[dict(r) for r in db.execute('SELECT e.*,j.sku FROM events e LEFT JOIN jobs j ON e.job_id=j.job_id ORDER BY e.event_id DESC LIMIT 600')]
            finally:db.close()
            allowed={'job_id','product_id','sku','family_id','first_seen','eligible_at','last_seen','status','tag_present','needs_refresh','lease_owner','lease_until','completed_at','note','priority'}
            jobs=[{k:(clean_text(v) if k in {'note','lease_owner'} else v) for k,v in r.items() if k in allowed} for r in jobs]
            for e in events:e.update(role='fila',message=clean_text(e.get('note')),source='queue')
            return jobs,events
        except sqlite3.Error:return [],[]

    def runtime_events(self):
        file=self.root/'agent-events.jsonl'
        try:
            with file.open(encoding='utf-8') as stream:lines=stream.readlines()[-1000:]
        except OSError:return []
        result=[]
        roles={'demanda-controle','produtor','revisor-auditor','gestor'}
        for line in lines:
            try:r=json.loads(line)
            except ValueError:continue
            if r.get('role') not in roles or not isinstance(r.get('at'),(int,float)):continue
            raw_metrics=r.get('metrics') if isinstance(r.get('metrics'),dict) else {}
            metrics={key:raw_metrics[key] for key in ['images_generated','images_reused','images_verified','skus_completed','pending_discovered','records','completed','queue_size','duration_seconds','issues','discovered','eligible','count'] if isinstance(raw_metrics.get(key),(int,float))}
            result.append({'at':r.get('at',0),'role':r['role'],'kind':clean_text(r.get('kind'),100),'sku':clean_text(r.get('sku'),100),
                           'job_id':r.get('job_id'),'message':clean_text(r.get('message')),'metrics':metrics,'source':'runtime'})
        return result

    def state(self,filters):
        now=int(time.time());jobs,qevents=self.queue();events=self.runtime_events();history=self.history()
        manual=read_json(self.root/'manual_requests.json',[])
        if not isinstance(manual,list):manual=[]
        requests=[{k:(clean_text(v) if k in {'sku','instructions','note','reason'} else v) for k,v in r.items() if k in {'request_id','sku','instructions','priority','skip_wait','created_at','status','job_id','note','reason'}} for r in manual if isinstance(r,dict)]
        by_job={str(r['job_id']):r for r in jobs}
        for r in requests:
            linked=by_job.get(str(r.get('job_id')))
            if linked and r.get('status') in {'queued','resolving'} and linked['status'] in {'done','cancelled'}:r['effective_status']=linked['status']
        urgent={r.get('sku') for r in requests if r.get('priority')=='urgent' and r.get('effective_status',r.get('status')) not in {'done','cancelled','rejected'}}
        latest={}
        for r in jobs:
            if r['sku'] not in latest:latest[r['sku']]=r
        queue=list(latest.values())
        for r in queue:
            r['source']='queue';r['at']=r.get('completed_at') or r.get('first_seen') or 0
            r['priority']='urgent' if r['sku'] in urgent or r.get('priority')=='urgent' else 'normal'
            if r['status']=='processing' and r.get('lease_until') and r['lease_until']<=now:
                r['display_status']='needs_reconciliation';r['note']=(r.get('note','')+' Prazo de posse expirado; é necessário conciliar antes de retomar.').strip()
            elif r['status']=='waiting' and r.get('tag_present') and r['eligible_at']<=now:r['display_status']='eligible'
            else:r['display_status']=r['status']
        done_skus={r['sku'] for r in jobs if r['status']=='done'}
        done_skus|={e['sku'] for e in events if e['sku'] and e['role']=='gestor' and e['kind'] in {'sku_completed','job_completed','job_done'}}
        generated=[]
        for e in events:
            value=e.get('metrics',{}).get('images_generated')
            if isinstance(value,(float,int)) and value>0:generated.append((e.get('job_id'),e.get('sku'),value))
        per_work={}
        for jid,sku,value in generated:per_work[(jid,sku)]=max(value,per_work.get((jid,sku),0))
        counts={'queued':sum(r['status'] not in {'done','cancelled'} for r in queue),'waiting':sum(r['display_status']=='waiting' for r in queue),
                'eligible':sum(r['display_status']=='eligible' for r in queue),'processing':sum(r['display_status']=='processing' for r in queue),
                'blocked':sum(r['display_status'] in {'blocked','needs_reference','waiting_images','needs_reconciliation'} for r in queue),
                'done_unique':len(done_skus),'generated_images':sum(per_work.values()),'urgent':len(urgent),
                'historical_unique':len(history),'historical_images':sum(r.get('images',0) for r in history),
                'historical_price_pending':sum(float(r.get('price') or 0)==.01 for r in history)}
        role_states=[]
        plans={'demanda-controle':'Consultar marcações e organizar os próximos elegíveis.','produtor':'Produzir somente os campos e imagens que faltam.','revisor-auditor':'Conferir produto real, critérios e hashes da proposta.','gestor':'Salvar o cadastro completo e confirmar a tag final.'}
        for role in plans:
            own=sorted([e for e in events if e['role']==role],key=lambda x:x.get('at',0),reverse=True);last=own[0] if own else None
            role_states.append({'role':role,'latest':last,'recent':own[:5],'next_plan':plans[role],
                                'done_unique':len({e['sku'] for e in own if e['sku'] and e['kind'] in {'completed','sku_completed','verified','job_completed','job_done','snapshot_ready','images_ready','production_complete','review_complete','audit_approved','phase_completed'}})})
        query=(filters.get('q',[''])[0] or '').strip().casefold();status=filters.get('status',[''])[0];role=filters.get('role',[''])[0];day=filters.get('date',[''])[0]
        def matches(r):
            if query and query not in (str(r.get('sku',''))+' '+str(r.get('name',''))+' '+str(r.get('message',''))).casefold():return False
            if status and status not in {r.get('display_status'),r.get('status')}:return False
            if role and r.get('role')!=role:return False
            if day:
                try:
                    if dt.datetime.fromtimestamp(float(r.get('at') or 0),timezone()).date().isoformat()!=day:return False
                except (ValueError,OverflowError,TypeError):return False
            return True
        combined=events+qevents;combined.sort(key=lambda x:x.get('at',0),reverse=True)
        resume=read_json(self.root/'manual-resume-status.json',{})
        if not isinstance(resume,dict):resume={}
        resume={k:resume[k] for k in ('status','message','at','exit_code') if k in resume}
        return {'now':now,'timezone':'America/Sao_Paulo','csrf_token':self.token,'counts':counts,'roles':role_states,'manual_resume':resume,'operation_health':self.operation_health(now,events),
                'jobs':[r for r in queue if matches(r)],'history':[r for r in history if matches(r)],'events':[e for e in combined if matches(e)][:250],
                'requests':requests[-100:],'filters':{'q':query,'status':status,'role':role,'date':day},
                'schedule':{'mode':'manual' if self.config.get('manual_catalog_only') else 'scheduled','discovery':self.config.get('discovery_hours',[8,13,17]),'production':self.config.get('production_hours',[9,14,18]),'delay_hours':self.config.get('minimum_pending_seconds',3600)/3600},
                'source_note':'Histórico anterior aos quatro agentes. Horários históricos representam registros locais, não ações atribuídas a estes agentes.'}

class Server(ThreadingHTTPServer):
    daemon_threads=True

class Handler(BaseHTTPRequestHandler):
    def log_message(self,format,*args):pass
    def headers_safe(self):
        self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff');self.send_header('X-Frame-Options','DENY')
        self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
    def json_response(self,status,data):
        raw=json.dumps(data,ensure_ascii=False).encode();self.send_response(status);self.headers_safe();self.send_header('Content-Type','application/json; charset=utf-8');self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw)
    def trusted(self,require_origin=False):
        port=self.server.server_address[1];hosts={f'127.0.0.1:{port}',f'localhost:{port}'}
        if self.headers.get('Host','').lower() not in hosts:return False
        origin=self.headers.get('Origin')
        if require_origin and not origin:return False
        if origin and origin not in {'http://'+h for h in hosts}:return False
        if self.headers.get('Sec-Fetch-Site')=='cross-site':return False
        return True
    def do_GET(self):
        if not self.trusted():return self.json_response(403,{'error':'Origem local inválida.'})
        url=urlsplit(self.path)
        if url.path in {'/api/state','/api/session'}:
            data=self.server.state.state(parse_qs(url.query)) if url.path=='/api/state' else {'csrf_token':self.server.state.token}
            return self.json_response(200,data)
        names={'/':'index.html','/index.html':'index.html','/app.js':'app.js','/style.css':'style.css','/operation.css':'operation.css'}
        if url.path not in names:return self.json_response(404,{'error':'Não encontrado.'})
        file=self.server.dashboard/names[url.path]
        try:raw=file.read_bytes()
        except OSError:return self.json_response(404,{'error':'Arquivo indisponível.'})
        self.send_response(200);self.headers_safe();self.send_header('Content-Type',('text/html' if file.suffix=='.html' else 'text/css' if file.suffix=='.css' else 'text/javascript')+'; charset=utf-8');self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw)
    def do_POST(self):
        if not self.trusted(True):return self.json_response(403,{'error':'Origem local inválida.'})
        path=urlsplit(self.path).path
        if path not in {'/api/tasks','/api/resume','/api/olist-preview','/api/olist-v2','/api/olist-v3','/api/olist-v3-authorize'}:return self.json_response(404,{'error':'Não encontrado.'})
        if not hmac.compare_digest(self.headers.get('X-CSRF-Token',''),self.server.state.token):return self.json_response(403,{'error':'Sessão inválida. Atualize a página.'})
        if self.headers.get('Content-Type','').split(';')[0].strip().lower()!='application/json':return self.json_response(415,{'error':'Envie JSON.'})
        if path in {'/api/olist-v2','/api/olist-v3','/api/olist-v3-authorize'}:
            try:
                length=int(self.headers.get('Content-Length','0'))
                if not 0<length<=4096:raise ValueError()
                body=json.loads(self.rfile.read(length))
                if not isinstance(body,dict):raise ValueError()
                if path=='/api/olist-v2':
                    token=body.get('token','')
                    if not isinstance(token,str) or len(token)>512:raise ValueError()
                    runner=Path(__file__).with_name('connect_olist_v2.ps1' if token else 'run_olist.ps1')
                    command=['powershell.exe','-NoProfile','-ExecutionPolicy','Bypass','-File',str(runner)]
                    if not token:command.append('doctor')
                    env={key:value for key,value in os.environ.items() if key.upper()!='PSMODULEPATH'}
                    stdin={'input':(token+'\n').encode('ascii')} if token else {'stdin':subprocess.DEVNULL}
                    result=subprocess.run(command,**stdin,capture_output=True,timeout=45,env=env,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                    if result.returncode:raise ValueError()
                    save_json_atomic(self.server.state.root/'olist-panel-connection.json',{'status':'verified','at':int(time.time())})
                    return self.json_response(200,{'message':'Olist V2 conectada · SegSun final 0160.'})
                panel=Path.home()/'Desktop'/'IA Mercado Precificação'/'projects'/'estudo-de-mercado'/'panel'
                if not (panel/'olist_api.py').is_file():raise ValueError()
                if str(panel) not in sys.path:sys.path.insert(0,str(panel))
                from olist_api import OlistAPI, start_authorization
                if path=='/api/olist-v3-authorize':return self.json_response(200,start_authorization())
                OlistAPI().verify()
                return self.json_response(200,{'message':'Olist V3 conectada · SegSun final 0160.'})
            except Exception:
                if path=='/api/olist-v2':
                    save_json_atomic(self.server.state.root/'olist-panel-connection.json',{'status':'error','at':int(time.time())})
                    return self.json_response(502,{'error':'Não foi possível validar a V2. Confira o token da conta SegSun e tente reconectar.'})
                return self.json_response(502,{'error':'Não foi possível validar a V3 ou iniciar a autorização. Se a porta 8787 estiver em uso, use Autorizar Olist V3 no painel de precificação.'})
        if path=='/api/olist-preview':
            try:
                runner=Path(__file__).with_name('run_olist.ps1')
                env={key:value for key,value in os.environ.items() if key.upper()!='PSMODULEPATH'}
                result=subprocess.run(['powershell.exe','-NoProfile','-ExecutionPolicy','Bypass','-File',str(runner),'preview-photo-queue'],capture_output=True,timeout=240,env=env,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                if result.returncode:raise ValueError('Consulta à Olist falhou')
                data=json.loads(result.stdout.decode('utf-8-sig'));data['preview_id']=uuid.uuid4().hex
                save_json_atomic(self.server.state.root/'olist-dashboard-preview.json',data)
                save_json_atomic(self.server.state.root/'olist-panel-connection.json',{'status':'verified','at':data['at']})
                return self.json_response(200,data)
            except (OSError,ValueError,subprocess.SubprocessError):return self.json_response(502,{'error':'A consulta à Olist falhou. Tente novamente.'})
        if path=='/api/resume':
            manual=self.server.state.config.get('manual_catalog_only')
            extra=[]
            if manual:
                try:
                    length=int(self.headers.get('Content-Length','0'))
                    if not 0<length<=65536:raise ValueError()
                    body=json.loads(self.rfile.read(length));preview=read_json(self.server.state.root/'olist-dashboard-preview.json',{})
                    if not isinstance(body,dict) or body.get('authorize') is not True or not preview.get('products') or body.get('preview_id')!=preview.get('preview_id') or time.time()-preview['at']>1800:raise ValueError()
                    selected=body.get('selected_ids');available={p['id'] for p in preview['products']}
                    if not isinstance(selected,list) or not selected or not all(isinstance(pid,str) and pid in available for pid in selected):raise ValueError()
                    reuse=body.get('reuse_kit_ids',[])
                    kit_members={}
                    for product in preview['products']:
                        group=product.get('group') or {}
                        if group.get('kind')=='kit':
                            kit_members.setdefault(group['id'],set()).add(product['id'])
                    selected_set=set(selected)
                    if not isinstance(reuse,list) or not all(
                        isinstance(kit_id,str) and kit_id in kit_members and kit_members[kit_id]<=selected_set
                        for kit_id in reuse
                    ):raise ValueError()
                    reuse_ids=sorted({pid for kit_id in reuse for pid in kit_members[kit_id]})
                    request_id=uuid.uuid4().hex
                    save_json_atomic(self.server.state.root/'dashboard-runs'/f'{request_id}.json',{'ids':sorted(selected_set),'reuse_ids':reuse_ids,'at':int(time.time())})
                    extra=['--request-id',request_id]
                except (ValueError,KeyError,TypeError):return self.json_response(409,{'error':'Consulte a Olist e autorize a lista atual antes de iniciar.'})
            try:
                from queue_store import QueueStore
                refresh_runner=Path(__file__).with_name('run_olist.ps1')
                refresh_env={key:value for key,value in os.environ.items() if key.upper()!='PSMODULEPATH'}
                refreshed=subprocess.run(['powershell.exe','-NoProfile','-ExecutionPolicy','Bypass','-File',str(refresh_runner),'refresh-local-queue'],capture_output=True,timeout=240,env=refresh_env,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                if refreshed.returncode:
                    return self.json_response(502,{'error':'Não foi possível reler a fila na Olist. Nenhuma produção nova foi iniciada.'})
                summary=QueueStore(self.server.state.root/'queue.db').summary(int(time.time()))
                if summary.get('active_job') or summary.get('claim_blocked') or summary.get('needs_reconciliation'):
                    return self.json_response(409,{'error':'Já existe trabalho ativo ou conciliação pendente. Confira a fila.'})
                if not manual and not summary.get('eligible_count') and not (summary.get('counts') or {}).get('needs_reference',0):
                    return self.json_response(200,{'message':'Painel atualizado. Não há produtos elegíveis ou pendentes de referência para reavaliar.'})
                subprocess.Popen([sys.executable,'-B',str(Path(__file__).with_name('manual_resume.py')),*extra],
                                 stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                                 creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                return self.json_response(202,{'message':'Retomada solicitada. Acompanhe os eventos; solicitação não garante execução.'})
            except (OSError,sqlite3.Error,subprocess.SubprocessError):return self.json_response(500,{'error':'Não foi possível iniciar a retomada. Confira a fila.'})
        try:length=int(self.headers.get('Content-Length','-1'))
        except ValueError:length=-1
        if length<0 or length>65536:return self.json_response(413,{'error':'Solicitação muito grande ou sem tamanho.'})
        try:
            request=json.loads(self.rfile.read(length));assert isinstance(request,dict)
            sku=request.get('sku','').strip();instructions=request.get('instructions','').strip();priority=request.get('priority','normal');skip=request.get('skip_wait',False)
            if not isinstance(sku,str) or not re.fullmatch(r'[A-Za-z0-9._+ /-]{1,80}',sku):raise ValueError('Informe um SKU válido, com até 80 caracteres.')
            if not isinstance(instructions,str) or not 5<=len(instructions)<=4000:raise ValueError('Descreva o ajuste com 5 a 4000 caracteres.')
            if priority not in {'urgent','normal'} or not isinstance(skip,bool):raise ValueError('Prioridade inválida.')
            row={'request_id':str(uuid.uuid4()),'sku':sku,'instructions':instructions,'priority':priority,'skip_wait':skip,'created_at':int(time.time()),'status':'pending'}
            with manual_requests_lock(self.server.state.root):
                file=self.server.state.root/'manual_requests.json';rows=read_json(file,[])
                if not isinstance(rows,list):raise ValueError('A fila local precisa de revisão antes de receber tarefas.')
                if len(rows)>=5000:raise ValueError('A fila local atingiu o limite de solicitações. Revise o histórico.')
                rows.append(row);save_json_atomic(file,rows)
            return self.json_response(201,{'task':row,'message':'Solicitação salva para a próxima execução. Para iniciar agora, peça ao Codex.'})
        except (ValueError,AssertionError,AttributeError,TypeError) as error:return self.json_response(400,{'error':clean_text(error,300) or 'Solicitação inválida.'})
        except TimeoutError as error:return self.json_response(409,{'error':str(error)})
        except OSError:return self.json_response(500,{'error':'Não foi possível salvar a solicitação local.'})

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--config',default=str(Path(__file__).resolve().parents[1]/'config.json'));parser.add_argument('--port',type=int,default=8766);args=parser.parse_args()
    config=read_json(args.config,None)
    if not config or not all(key in config for key in ['state_root','workspace']):raise SystemExit('Configuração local incompleta.')
    server=Server(('127.0.0.1',args.port),Handler);server.state=DashboardState(config);server.dashboard=Path(__file__).resolve().parents[1]/'dashboard'
    print(f'Painel SegSun: http://127.0.0.1:{server.server_address[1]}',flush=True)
    try:server.serve_forever()
    except KeyboardInterrupt:pass
    finally:server.server_close()
if __name__=='__main__':main()
