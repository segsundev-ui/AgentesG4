"""OAuth callback only. Credentials/tokens protected by Windows DPAPI, outside Git."""
import argparse
import base64
import ctypes
from ctypes import wintypes
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import secrets
import time
import urllib.parse
import urllib.request
import urllib.error

HOME = Path(os.environ.get('LOCALAPPDATA', str(Path.home()))) / 'SegSun' / 'MercadoLivre'


def crypt(data, decrypt=False):
    class Blob(ctypes.Structure):
        _fields_ = [('length', wintypes.DWORD), ('data', ctypes.POINTER(ctypes.c_char))]
    buffer = ctypes.create_string_buffer(data)
    source = Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))
    target = Blob()
    api = ctypes.windll.crypt32.CryptUnprotectData if decrypt else ctypes.windll.crypt32.CryptProtectData
    if not api(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(target)):
        raise OSError('Proteção local indisponível')
    try:
        return ctypes.string_at(target.data, target.length)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.cast(target.data, ctypes.c_void_p))


def save(name, value):
    HOME.mkdir(parents=True, exist_ok=True)
    file = HOME / (name+'.dpapi')
    tmp = file.with_suffix('.tmp')
    tmp.write_bytes(crypt(json.dumps(value).encode()))
    os.replace(tmp, file)


def load(name):
    return json.loads(crypt((HOME/(name+'.dpapi')).read_bytes(), True))


def configure(public):
    url = urllib.parse.urlsplit(public)
    if url.scheme != 'https' or not url.hostname or not url.hostname.endswith('.trycloudflare.com') or url.path not in ('','/') or url.query or url.username:
        raise ValueError('Use somente a origem HTTPS do túnel criado para este serviço')
    config = load('app')
    callback = public.rstrip('/')+'/oauth/callback'
    verifier = secrets.token_urlsafe(48)
    state = secrets.token_urlsafe(32)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b'=').decode()
    save('session', {'state':state, 'verifier':verifier, 'redirect_uri':callback, 'expires_at':time.time()+1800})
    query = urllib.parse.urlencode({'response_type':'code','client_id':config['client_id'],
                                  'redirect_uri':callback,'state':state,'code_challenge':challenge,'code_challenge_method':'S256'})
    return {'redirect_uri':callback, 'authorization_url':'https://auth.mercadolivre.com.br/authorization?'+query}


def exchange(code, session):
    app = load('app')
    data = urllib.parse.urlencode({'grant_type':'authorization_code','client_id':app['client_id'],
        'client_secret':app['client_secret'],'code':code,'redirect_uri':session['redirect_uri'],
        'code_verifier':session['verifier']}).encode()
    request = urllib.request.Request('https://api.mercadolibre.com/oauth/token', data=data,
                                     headers={'Content-Type':'application/x-www-form-urlencoded'})
    with urllib.request.urlopen(request, timeout=25) as response:
        token = json.load(response)
    if not token.get('access_token'):
        raise ValueError('Token ausente')
    token['received_at'] = time.time()
    save('tokens', token)
    req = urllib.request.Request('https://api.mercadolibre.com/users/me',
        headers={'Authorization':'Bearer '+token['access_token']})
    with urllib.request.urlopen(req, timeout=20) as response:
        user = json.load(response)
    if str(user.get('id')) != str(token.get('user_id')):
        raise ValueError('Identidade não conciliada')
    (HOME/'refresh-uncertain').unlink(missing_ok=True)
    return {'connected':True,'verified':True,'user_id':user['id'],'verified_at':time.time(),'write_enabled':False}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass  # OAuth query contains a one-use code; never log it.

    def reply(self, code, message):
        data = message.encode('utf-8')
        self.send_response(code)
        for key,value in [('Content-Type','text/plain; charset=utf-8'),('Cache-Control','no-store'),
                          ('Referrer-Policy','no-referrer'),('Content-Security-Policy',"default-src 'none'; frame-ancestors 'none'")]:
            self.send_header(key,value)
        self.send_header('Content-Length',str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        parsed = urllib.parse.urlsplit(self.path)
        if parsed.path == '/health':
            return self.reply(200,'Retorno Mercado Livre disponível. Nenhum painel ou dado comercial é exposto aqui.')
        if parsed.path != '/oauth/callback':
            return self.reply(404,'Não encontrado')
        query = urllib.parse.parse_qs(parsed.query)
        try:
            session = load('session')
            if session.get('used') or time.time()>session['expires_at'] or len(query.get('state',[]))!=1 or not secrets.compare_digest(query['state'][0],session['state']):
                return self.reply(400,'Autorização inválida ou expirada. Solicite um novo link.')
            if len(query.get('code',[]))!=1:
                return self.reply(400,'Autorização não concluída.')
            # Consume state before exchange. Uncertain exchanges are never repeated.
            session['used']=True
            save('session',session)
            result = exchange(query['code'][0],session)
            (HOME/'status.json').write_text(json.dumps(result),encoding='utf-8')
            return self.reply(200,'Mercado Livre autorizado e identidade conferida. Pode voltar ao painel. Nenhum anúncio foi alterado.')
        except Exception as error:
            # Never persist exception text or response bodies: they may contain credentials.
            failure={'connected':False,'error':'Autorização ou leitura de identidade não concluída','at':time.time(),
                     'error_type':type(error).__name__}
            if isinstance(error, urllib.error.HTTPError):failure['http_status']=error.code
            (HOME/'status.json').write_text(json.dumps(failure),encoding='utf-8')
            return self.reply(502,'Não foi possível concluir a conferência. Volte ao Codex; não repita este endereço.')


if __name__ == '__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--configure-public')
    args=parser.parse_args()
    if args.configure_public:
        print(json.dumps(configure(args.configure_public)))
    else:
        HTTPServer(('127.0.0.1',50687),Handler).serve_forever()
