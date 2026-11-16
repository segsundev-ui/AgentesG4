"""Conservative title suggestions built only from the confirmed item wording."""
from __future__ import annotations

import re
import unicodedata

from store import PanelError

MAX_TITLE=60
LOWER_WORDS={'a','ao','aos','com','da','das','de','do','dos','e','em','na','nas','no','nos','para','por','sem'}
ACRONYMS={'AC','CC','DC','HD','IP','LED','NVR','POE','RF','RJ45','USB','VGA','WIFI'}

def _token_key(value):
    return unicodedata.normalize('NFKD',value).encode('ascii','ignore').decode().casefold()

def _case_token(token,first=False):
    bare=token.strip('.,;:()[]{}')
    suffix=token[len(bare):] if bare else ''
    if not bare:return token
    upper=bare.upper()
    if upper=='WIFI' or upper=='WI-FI':word='Wi-Fi'
    elif upper=='KW':word='kW'
    elif upper in ACRONYMS or (bare.isupper() and len(bare)<=4 and not re.search(r'[AEIOUÁÉÍÓÚÀÂÊÔÃÕ]',upper)) or (any(c.isalpha() for c in bare) and any(c.isdigit() for c in bare)):
        word=upper
    elif not first and bare.casefold() in LOWER_WORDS:word=bare.casefold()
    else:word=bare[:1].upper()+bare[1:].casefold()
    return word+suffix

def _limit(tokens):
    candidate=' '.join(tokens)
    if len(candidate)<=MAX_TITLE:return candidate
    important=[token for token in tokens if any(c.isalpha() for c in token) and any(c.isdigit() for c in token)]
    picked=[]
    for token in tokens:
        next_value=' '.join(picked+[token])
        if len(next_value)<=MAX_TITLE:picked.append(token)
        else:break
    for token in reversed(important):
        if token in picked:continue
        while picked and len(' '.join(picked+[token]))>MAX_TITLE:picked.pop()
        if len(' '.join(picked+[token]))<=MAX_TITLE:
            picked.append(token)
            break
    return ' '.join(picked).strip()

def build(title, product_type='simple', components=None):
    raw=' '.join(str(title or '').split())
    if not raw or len(raw)>240:raise PanelError(422,'Informe um título entre 1 e 240 caracteres para sugerir a versão curta.')
    tokens=[];seen=set()
    for index,token in enumerate(raw.replace('_',' ').split()):
        key=_token_key(token)
        if not key or key in seen:continue
        seen.add(key);tokens.append(_case_token(token,index==0))
    if product_type=='kit' and tokens and _token_key(tokens[0])!='kit':
        quantity=0
        for row in components or []:
            try:quantity+=float(row.get('quantity') or 0)
            except (TypeError,ValueError):pass
        prefix=['Kit']+([str(int(quantity))] if quantity and quantity.is_integer() else [])
        tokens=prefix+tokens
    candidate=_limit(tokens)
    if not candidate:raise PanelError(422,'Não foi possível montar sugestão sem remover a identificação do produto.')
    return {'title':candidate,'characters':len(candidate),'unchanged':candidate==raw,
            'basis':'Organização dos termos já informados e confirmados; não usa pesquisa pública nem garante posição.',
            'warning':'Confira marca, modelo, quantidade e variante antes de aplicar.'}

def suggest(store,body):
    item=store._find_item(store.read_state(),body.get('id'))
    if not item:raise PanelError(404,'Estudo não encontrado')
    if body.get('expected_revision')!=item['revision']:raise PanelError(409,'Estudo alterado. Atualize antes de sugerir o título.')
    kind=body.get('product_type','simple')
    if kind not in ('simple','kit','variations','kit_variations'):raise PanelError(422,'Tipo inválido')
    result=build(body.get('title'),kind,body.get('components'))
    result['erp_write']=False
    return result
