"""Initial defaults, exact ERP identity and calculation; never writes ERP."""
import copy,json,os,subprocess,sys,threading,shutil
from pathlib import Path
from store import PanelError
import calculate

ROOT=Path(__file__).resolve().parents[3]

def lookup(sku):
    code=(ROOT/'scripts/olist_lookup.ps1').read_text(encoding='utf-8')
    code=code.replace('$PSScriptRoot','$env:SEGSUN_LOOKUP_DIR').replace('$toolArgs = @($args)','$toolArgs = @($env:SEGSUN_LOOKUP_SKU)')
    env=dict(os.environ,SEGSUN_LOOKUP_DIR=str(ROOT/'scripts'),SEGSUN_LOOKUP_SKU=sku)
    env.pop('PSModulePath',None)  # Do not load PowerShell 7 modules into Windows PowerShell 5.
    shell=shutil.which('pwsh')
    if not shell:
        runtimes=sorted(Path('C:/Program Files/WindowsApps').glob('OpenAI.CodexPrimaryRuntime*/dependencies/native/powershell/pwsh.exe'))
        shell=str(runtimes[-1]) if runtimes else 'powershell.exe'
    run=subprocess.run([shell,'-NoProfile','-Command',code],env=env,capture_output=True,
                       text=True,encoding='utf-8',errors='replace',timeout=90,
                       creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if run.returncode:
        try:return json.loads(run.stdout.strip())
        except (ValueError,TypeError):raise ValueError('API Olist indisponível: conexão ou credencial protegida não acessível')
    return json.loads(run.stdout.strip())

def prepare(store,iid,lookup_fn=lookup,enqueue=False):
    def status(stage,message):
        def change(state):
            item=store._find_item(state,iid)
            if not item:return None,False
            item['initial_analysis']={'stage':stage,'message':message,'at':store.now_iso()}
            return None,True
        store._mutate(change)
    try:
        status('identifying','Consultando SKU exato na Olist…')
        item=store._find_item(store.read_state(),iid)
        inp={k:copy.deepcopy(item['input'].get(k)) for k in ('sku','title','cost','units_per_pack','weight_kg','weight_source','specifications','study','pricing')}
        if inp.get('sku') and (not inp.get('title') or inp['title'].strip()==inp['sku']):
            result=lookup_fn(inp['sku'])
            if not result.get('verified') or not result.get('found'):
                status('needs_identity',result.get('message','SKU não identificado na Olist'))
                return
            inp['title']=result['title']
            specifications=(inp.get('specifications') or '').strip()
            for label,key in [('Marca','brand'),('GTIN','gtin')]:
                value=result.get(key)
                labels={line.partition(':')[0].strip().casefold() for line in specifications.splitlines()}
                if value and isinstance(value,(str,int)) and label.casefold() not in labels and not (key=='gtin' and 'ean' in labels):
                    specifications='\n'.join(filter(None,(specifications,f'{label}: {value}')))
            inp['specifications']=specifications
            try:weight=float(result.get('weight_kg') or 0)
            except (ValueError,TypeError):weight=0
            if inp.get('weight_kg') is None and weight>0:
                inp.update(weight_kg=weight,weight_source='Peso bruto cadastrado na Olist; conferir embalagem real')
        if not inp.get('pricing'):
            inp['pricing']=calculate.pricing_engine.commercial_default_pricing(item['channel'])
            inp['pricing']['adjustment_pct']=abs(inp['pricing']['adjustment_pct'])
            inp['pricing']['parameter_source']='Padrão inicial da planilha; parâmetros editáveis de simulação'
        if inp.get('weight_kg') is None:
            inp.update(weight_kg=0.3,weight_source='Padrão autorizado pelo gestor: pacote com embalagem estimado em 300 g; confirmar peso real antes da execução Olist')
        status('calculating','Produto identificado. Calculando com os parâmetros padrão ou os valores já salvos…')
        updated=store.update_item(iid,{'expected_revision':item['revision'],'input':inp,'channel':item['channel'],'tracking':item['tracking']})['item']
        store.recalculate({'items':[{'id':iid,'expected_revision':updated['revision']}]})
        def reconcile(state):
            changed=False
            for req in state['requests']:
                if req['status']=='queued' and iid in req['item_revisions'] and req['item_revisions'][iid]!=updated['revision']:
                    req.update(status='stale',last_error='Identidade ou cálculo inicial atualizado; nova versão será pesquisada.');changed=True
            return None,changed
        store._mutate(reconcile)
        if enqueue:
            store.create_request({'scope':'selected','items':[{'id':iid,'expected_revision':updated['revision']}]})
        status('ready','Cálculo inicial pronto. Solicite a pesquisa de mercado quando desejar.')
    except Exception as error:
        status('error',error.message if isinstance(error,PanelError) else 'Identificação/cálculo inicial não concluído; confira conexão e SKU. Dados anteriores preservados.')

def start(store,iid):
    threading.Thread(target=prepare,args=(store,iid),daemon=True,name='segsun-initial-analysis').start()
