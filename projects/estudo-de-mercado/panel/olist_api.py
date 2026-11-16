"""Olist V3 transport. Credentials are DPAPI protected outside the repository."""
import json
import re
import sys
import threading
from html.parser import HTMLParser
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import HTTPServer
from pathlib import Path
from store import PanelError, InterProcessLock

SCRIPTS = Path(__file__).resolve().parents[3] / 'scripts'
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
_token_lock = threading.Lock()
_authorization_lock = threading.Lock()
_callback_server = None


def start_authorization():
    """Serve the registered loopback callback for the lifetime of the panel."""
    import olist_v3_oauth_local as vault

    class Callback(vault.Handler):
        def do_GET(self):
            if urllib.parse.urlsplit(self.path).path == '/callback':
                with _token_lock:
                    return super().do_GET()
            return super().do_GET()

    global _callback_server
    with _authorization_lock:
        if _callback_server is None:
            try:
                _callback_server = HTTPServer(('127.0.0.1', 8787), Callback)
            except OSError:
                raise PanelError(503, 'A porta local 8787 está ocupada. Feche o autorizador anterior e tente de novo.') from None
            threading.Thread(target=_callback_server.serve_forever, daemon=True).start()
        try:
            with _token_lock:
                return {'url': vault.prepare(reuse=True)}
        except (OSError, ValueError, KeyError):
            raise PanelError(503, 'Não foi possível usar as credenciais da Olist salvas neste computador.') from None

def description_text(value):
    if not isinstance(value,str):return ''
    if value.strip().startswith(('{','[')):
        try:
            data=json.loads(value)
            if isinstance(data,dict):value=next((data[k] for k in ('descricao','description','texto','text','descricaoComplementar') if isinstance(data.get(k),str)),'')
            elif isinstance(data,list):return ''
        except ValueError:pass
    class Text(HTMLParser):
        def __init__(self):super().__init__();self.parts=[];self.hidden=0
        def handle_starttag(self,tag,attrs):
            if tag in ('script','style'):self.hidden+=1
            if tag in ('br','p','div','li'):self.parts.append('\n')
        def handle_endtag(self,tag):
            if tag in ('script','style'):self.hidden=max(0,self.hidden-1)
            if tag in ('p','div','li'):self.parts.append('\n')
        def handle_data(self,data):
            if not self.hidden:self.parts.append(data)
    parser=Text();parser.feed(value)
    return re.sub(r'\n{3,}','\n\n',''.join(parser.parts)).strip()

class OlistAPI:
    def request(self, method, path, body=None):
        import olist_v3_oauth_local as vault
        if not path.startswith('/') or '://' in path:
            raise PanelError(422, 'Caminho Olist inválido')
        try:
            vault.HOME.mkdir(parents=True,exist_ok=True)
            with _token_lock, InterProcessLock(vault.HOME/'refresh.lock',timeout=30).hold():
                tokens = vault.load('tokens')
                if time.time() > tokens.get('received_at', 0) + tokens.get('expires_in', 0) - 90:
                    app = vault.load('app')
                    form = urllib.parse.urlencode(dict(grant_type='refresh_token', client_id=app['client_id'],
                        client_secret=app['client_secret'], refresh_token=tokens['refresh_token'])).encode()
                    req = urllib.request.Request(vault.BASE+'token', data=form,
                        headers={'Content-Type':'application/x-www-form-urlencoded'})
                    with urllib.request.urlopen(req, timeout=25) as response:
                        renewed = json.load(response)
                    if not renewed.get('access_token'):
                        raise ValueError('Token ausente')
                    renewed.setdefault('refresh_token', tokens['refresh_token'])
                    renewed['received_at'] = time.time()
                    vault.save('tokens', renewed)
                    tokens = renewed
                token = tokens['access_token']
        except Exception:
            raise PanelError(503, 'Olist V3 desconectada ou autorização expirada. Use Autorizar Olist V3 no painel.')
        req = urllib.request.Request('https://api.tiny.com.br/public-api/v3'+path,
            data=None if body is None else json.dumps(body, allow_nan=False).encode(), method=method,
            headers={'Authorization':'Bearer '+token, 'Content-Type':'application/json'})
        try:
            with urllib.request.urlopen(req, timeout=35) as response:
                raw = response.read()
                return json.loads(raw) if raw else None
        except urllib.error.HTTPError as exc:
            raise PanelError(502, f'Olist V3 respondeu HTTP {exc.code}. '+
                ('A tentativa de gravação precisa ser conciliada antes de repetir.' if method!='GET' else 'Nenhuma gravação foi realizada por esta consulta.'))
        except Exception:
            raise PanelError(502, 'Olist V3 sem resposta confirmada. '+
                ('Não repita a gravação; confira a conciliação.' if method!='GET' else 'Tente consultar novamente.'))

    def get(self, path):
        return self.request('GET',path)

    def verify(self):
        info = self.get('/info')
        if re.sub(r'\D','',info.get('cpfCnpj','')) != '40705828000160':
            raise PanelError(403,'Conta Olist diferente da SegSun esperada. Operação bloqueada.')
        return {'connected':True,'account':'SegSun · final 0160'}

    def pages(self,path):
        rows=[]
        for offset in range(0,100000,100):
            data=self.get(path+('&' if '?' in path else '?')+f'limit=100&offset={offset}')
            page=data.get('itens',[]) if isinstance(data,dict) else data
            rows.extend(page)
            if len(page)<100 or (isinstance(data,dict) and offset+len(page)>=data.get('paginacao',{}).get('total',10**9)):
                return rows
        raise PanelError(422,'Consulta excedeu o limite de paginação; não é seguro continuar com dados incompletos.')

    def find(self,sku):
        matches={}
        for status in ('A','I'):
            for row in self.pages('/produtos?'+urllib.parse.urlencode({'codigo':sku,'situacao':status})):
                if row.get('sku')==sku:
                    matches[row['id']]=row
        if len(matches)>1:
            raise PanelError(409, f'SKU {sku} duplicado na Olist. Resolva a duplicidade antes de continuar.')
        return self.get('/produtos/'+str(next(iter(matches)))) if matches else None

def lookup(body, api=None):
    api=api or OlistAPI()
    api.verify()
    sku=str(body.get('sku','')).strip()
    if not sku or len(sku)>64:
        raise PanelError(422,'Informe um SKU de até 64 caracteres')
    product=api.find(sku)
    children=[]
    if product and product.get('tipo')=='V':
        for child in product.get('variacoes',[]):
            detail=api.get('/produtos/'+str(child['id']))
            if detail.get('sku')!=child.get('sku') or (detail.get('produtoPai') or {}).get('id')!=product['id']:
                raise PanelError(409,'Vínculo de variação divergente; confira a família antes de preencher')
            children.append(detail)
    return {'found':bool(product),'product':product,'suggested_operation':'update' if product else 'create',
        'description_text':description_text((product or {}).get('descricaoComplementar','')),
        'child_details':children,'suggested_type':'kit_variations' if children and all(x.get('tipo')=='K' for x in children) else
            'variations' if (product or {}).get('tipo')=='V' else 'kit' if (product or {}).get('tipo')=='K' else 'simple',
        'deposits':api.get('/depositos'),'account':'SegSun · final 0160','erp_write':False}
