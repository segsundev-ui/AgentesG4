"""Local Olist OAuth. Secrets live only in Windows DPAPI, outside the project."""
import json
import os
from pathlib import Path
import secrets
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
import urllib.parse
import urllib.request
from ml_oauth_local import crypt

HOME = Path(os.environ['LOCALAPPDATA']) / 'SegSun' / 'OlistV3'
BASE = 'https://accounts.tiny.com.br/realms/tiny/protocol/openid-connect/'
CALLBACK = 'http://127.0.0.1:8787/callback'

def save(name, data):
    HOME.mkdir(parents=True, exist_ok=True)
    dest = HOME / (name + '.dpapi')
    temp = dest.with_suffix('.tmp')
    temp.write_bytes(crypt(json.dumps(data).encode()))
    os.replace(temp, dest)

def load(name):
    return json.loads(crypt((HOME / (name + '.dpapi')).read_bytes(), True))

def prepare(reuse=False):
    app = load('app')
    session = None
    if reuse:
        try:
            candidate = load('session')
            if not candidate['used'] and candidate['expires_at'] > time.time():
                session = candidate
        except (FileNotFoundError, ValueError, KeyError):
            pass
    if session is None:
        session = {'state': secrets.token_urlsafe(32), 'expires_at': time.time() + 1800, 'used': False}
        save('session', session)
    url = BASE + 'auth?' + urllib.parse.urlencode(dict(client_id=app['client_id'], redirect_uri=CALLBACK,
        scope='openid', response_type='code', state=session['state']))
    (HOME / 'authorization-url.txt').write_text(url, encoding='utf-8')
    return url

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def reply(self, status, message):
        data = message.encode('utf-8')
        self.send_response(status)
        for k,v in [('Content-Type','text/plain; charset=utf-8'),('Cache-Control','no-store'),
                    ('Referrer-Policy','no-referrer'),('Content-Security-Policy',"default-src 'none'; frame-ancestors 'none'"),
                    ('Content-Length',str(len(data)))]:
            self.send_header(k,v)
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.headers.get('Host') != '127.0.0.1:8787':
            return self.reply(403,'Origem inválida.')
        parsed = urllib.parse.urlsplit(self.path)
        if parsed.path == '/health':
            return self.reply(200,'Callback Olist V3 ativo. Nenhum produto será alterado por este serviço.')
        if parsed.path != '/callback':
            return self.reply(404,'Não encontrado.')
        try:
            q = urllib.parse.parse_qs(parsed.query)
            session = load('session')
            if session['used'] or time.time()>session['expires_at'] or len(q.get('state',[]))!=1 or not secrets.compare_digest(q['state'][0],session['state']):
                return self.reply(400,'Autorização inválida ou expirada. Solicite novo link.')
            if len(q.get('code',[]))!=1:
                return self.reply(400,'Autorização não concedida.')
            session['used'] = True
            save('session',session)
            app = load('app')
            body = urllib.parse.urlencode(dict(grant_type='authorization_code',client_id=app['client_id'],
                client_secret=app['client_secret'],redirect_uri=CALLBACK,code=q['code'][0])).encode()
            req = urllib.request.Request(BASE+'token',data=body,headers={'Content-Type':'application/x-www-form-urlencoded'})
            with urllib.request.urlopen(req,timeout=30) as response:
                tokens=json.load(response)
            if not tokens.get('access_token'):
                raise ValueError('Token ausente')
            tokens['received_at']=time.time()
            save('tokens',tokens)
            save('status',{'authorized':True,'at':time.time(),'account_verified':False,'erp_write':False})
            return self.reply(200,'Olist V3 autorizada e tokens protegidos neste computador. Volte ao Codex para conferir a conta. Nenhum produto ou preço foi alterado.')
        except Exception:
            save('status',{'authorized':False,'at':time.time(),'error':'Troca OAuth não concluída; solicite novo link.','erp_write':False})
            return self.reply(502,'Não foi possível concluir a autorização. Volte ao Codex; não recarregue este endereço.')

if __name__=='__main__':
    server=HTTPServer(('127.0.0.1',8787),Handler)
    prepare()
    server.serve_forever()
