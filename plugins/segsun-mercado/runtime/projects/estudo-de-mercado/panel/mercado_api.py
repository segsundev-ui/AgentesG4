"""Read-only discovery with the installation's OAuth; seller identity requires verification."""
import json
from pathlib import Path
import sys
import re
import unicodedata
import math
import time
from decimal import Decimal
from datetime import datetime, timezone
import urllib.request
import urllib.parse
import urllib.error
try:
    from rapidfuzz.fuzz import token_sort_ratio
except ImportError:
    token_sort_ratio=None

ROOT=Path(__file__).resolve().parents[3]
_rate_limit_until=0.0
_RATE_LIMIT_COOLDOWN_SECONDS=60
MARKET_REFERENCE_LIMIT=7
_TX_MODEL=r'\bTX\s*(?:LIGHT\s+MAX|NEW|MAX|CAR)\b'

def access_token(vault):
    from store import InterProcessLock
    with InterProcessLock(vault.HOME/'refresh.lock',timeout=30).hold():
        token=vault.load('tokens')
        if token.get('access_token') and time.time()<token.get('received_at',0)+token.get('expires_in',0)-120:
            return token['access_token']
        if not token.get('refresh_token'):
            raise ValueError('Autorização do Mercado Livre precisa ser refeita')
        marker=vault.HOME/'refresh-uncertain'
        if marker.exists():raise ValueError('Renovação anterior incerta; refaça a autorização do Mercado Livre')
        app=vault.load('app')
        data=urllib.parse.urlencode({'grant_type':'refresh_token','client_id':app['client_id'],
            'client_secret':app['client_secret'],'refresh_token':token['refresh_token']}).encode()
        request=urllib.request.Request('https://api.mercadolibre.com/oauth/token',data=data,
            headers={'Content-Type':'application/x-www-form-urlencoded'})
        marker.parent.mkdir(parents=True,exist_ok=True)
        marker.touch()
        with urllib.request.urlopen(request,timeout=25) as response:renewed=json.load(response)
        if not renewed.get('access_token') or not renewed.get('refresh_token'):
            raise ValueError('Renovação sem credenciais completas')
        if renewed.get('user_id') and str(renewed['user_id'])!=str(token.get('user_id')):
            raise ValueError('Conta renovada não corresponde à conta autorizada')
        renewed.setdefault('user_id',token.get('user_id'))
        renewed['received_at']=time.time()
        vault.save('tokens',renewed)
        marker.unlink()
        return renewed['access_token']


def _normal(value):
    text=unicodedata.normalize('NFKD',str(value or '').casefold())
    return re.sub(r'[^a-z0-9]+',' ',''.join(c for c in text if not unicodedata.combining(c))).strip()

def _model_key(value):
    return _normal(value).replace(' ', '')

def _storage_values(value):
    text=re.sub(r'\b\d+(?:[.,]\d+)?\s*(?:GB|TB)\s*(?:de\s+)?RAM\b','',str(value or ''),flags=re.I)
    text=re.sub(r'\bRAM\s*(?::|de)?\s*\d+(?:[.,]\d+)?\s*(?:GB|TB)\b','',text,flags=re.I)
    text=re.sub(r'\b(\d+)\s*(/|ou| e )\s*(\d+)\s*(GB|TB)\b',r'\1 \4 / \3 \4',text,flags=re.I)
    return {f"{Decimal(number.replace(',', '.')).normalize():f} {unit.upper()}"
            for number,unit in re.findall(r'(?<!\w)(\d+(?:[.,]\d+)?)\s*(GB|TB)\b',text,re.I)}


def _title_model(title):
    phone=re.search(r'\biPhone\s*(?:SE|\d{1,2})(?:\s*(?:Pro\s*Max|Pro|Plus|Mini|Air|e)\b)?',title,re.I)
    if phone:return phone.group()
    tx=re.search(_TX_MODEL,title,re.I)
    if tx:return tx.group()
    codes=re.findall(r'\b[A-Za-z]{2,}(?:-(?=\d))?\d+[A-Za-z0-9-]*\b', title)
    codes=[code for code in codes if _model_key(code) not in {'wifi6','wifi7'}]
    return codes[0] if len(codes)==1 else None


def _public_identity(identity):
    values=dict(identity)
    labels={'marca':'brand','modelo':'model','mpn':'mpn','part number':'mpn',
            'ean':'gtin','gtin':'gtin','versao':'version','cor':'color',
            'acessorios':'accessories','tensao':'voltage','corrente':'current',
            'armazenamento':'storage','capacidade de armazenamento':'storage','memoria interna':'storage'}
    for line in str(values.get('specifications') or '').splitlines():
        label,sep,value=line.partition(':')
        field=labels.get(_normal(label))
        if sep and field and value.strip() and not values.get(field):
            values[field]=value.strip()[:100]
    values['model']=values.get('model') or values.get('modelo') or _title_model(str(values.get('title') or ''))
    if _normal(values.get('model')).startswith('iphone') and not (values.get('brand') or values.get('marca')):
        values['brand']='Apple'
    return values


def _valid_gtin(value):
    digits=re.sub(r'[\s-]+','',str(value or ''))
    if not re.fullmatch(r'(?:[0-9]{8}|[0-9]{12,14})',digits) or len(set(digits))==1:
        return None
    checksum=sum(int(digit)*(3 if i%2==0 else 1) for i,digit in enumerate(reversed(digits[:-1])))
    return digits if (checksum+int(digits[-1]))%10==0 else None


def _quantity(title):
    match=re.search(r'\b(?:kit|pack|pacote|conjunto)\s*(?:com|de)?\s*(\d+)\b|\b(\d+)\s*(?:unidades?|pecas?)\b',_normal(title))
    if match:return match.group(1) or match.group(2)
    if re.search(r'\b(?:unitario|unidade|avulso)\b',_normal(title)):return '1'
    return None


def _nominal(title,unit):
    # Preserve decimal magnitude: 1,6 A must not become 16 A.
    match=re.search(r'(?<![\w.,])([0-9]+(?:[.,][0-9]+)?)\s*'+unit+r'\b',str(title or ''),re.I)
    return str(float(match[1].replace(',','.'))).removesuffix('.0') if match else None


def _frequency_mhz(value):
    match=re.search(r'(?<![\w.,])([0-9]+(?:[.,][0-9]+)?)\s*(GHz|MHz|kHz|Hz)\b',str(value or ''),re.I)
    if not match:return None
    scale={'ghz':Decimal(1000),'mhz':Decimal(1),'khz':Decimal('.001'),'hz':Decimal('.000001')}[match[2].casefold()]
    return str(Decimal(match[1].replace(',','.'))*scale)


def _curve(value):
    match=re.search(r'\bcurva\s*([a-z])\b',_normal(value))
    return match[1].upper() if match else None


def _buttons(value):
    match=re.search(r'\b(\d+)\s*(?:botoes|botao|buttons?)\b',_normal(value))
    return match[1] if match else None


def _connections(value):
    text=_normal(value)
    known=[('usb c',r'\busb\s*(?:tipo\s*)?c\b'),('usb a',r'\busb\s*(?:tipo\s*)?a\b'),
           ('micro usb',r'\bmicro usb\b'),('rj45',r'\brj\s*45\b'),
           ('tipo 1',r'\b(?:tipo|type)\s*1\b'),('tipo 2',r'\b(?:tipo|type)\s*2\b'),
           ('ccs1',r'\bccs\s*1\b'),('ccs2',r'\bccs\s*2\b'),('chademo',r'\bchademo\b')]
    values=sorted({name for name,pattern in known if re.search(pattern,text)})
    return ', '.join(values) if values else None


def classify_identity(identity, candidate):
    """Conservative catalog identity, independent of price/quality inference.

    Exact catalog identity does NOT verify a seller's payment/stock/accessories.
    Only public input and API attributes/title are inspected; missing data never
    becomes equality. Different brands remain context, never an exact baseline.
    """
    identity=_public_identity(identity)
    title=str(identity.get('title') or '')
    actual_title=str(candidate.get('name') or '')
    attrs={a.get('id'):a.get('value_name') for a in candidate.get('attributes') or []
           if isinstance(a,dict) and a.get('value_name') not in (None,'')}
    def attribute(*keys):
        return next((attrs[k] for k in keys if attrs.get(k) not in (None,'')),None)
    def explicit(*keys):
        return next((identity[k] for k in keys if identity.get(k) not in (None,'')),None)
    def contained(value,text):
        return bool(value and re.search(r'(?<!\w)'+re.escape(_normal(value))+r'(?!\w)',_normal(text)))
    actual_brand=attribute('BRAND')
    brand=explicit('brand','marca')
    if brand is None and contained(actual_brand,title):brand=actual_brand
    catalog_model=attribute('ALPHANUMERIC_MODEL','MODEL')
    title_model=_title_model(actual_title)
    catalog_variant=_title_model(str(catalog_model or ''))
    title_variant=title_model and _normal(title_model).startswith('tx')
    actual_model=(catalog_variant or title_model) if title_variant else catalog_model or title_model
    if _normal(title_model).startswith('iphone'):
        actual_model=catalog_variant if _normal(catalog_variant).startswith('iphone') else title_model
    model=explicit('model','modelo')
    if model is None and contained(actual_model,title):model=actual_model
    if actual_model is None and contained(model,actual_title):actual_model=model
    expected_quantity=explicit('units_per_pack','quantity') or _quantity(title)
    actual_quantity=attribute('UNITS_PER_PACK','ITEMS_PER_PACK','UNITS_PER_PACKAGE') or _quantity(actual_title)
    if actual_quantity is None and _normal(attribute('SALE_FORMAT')) in {'unidade','unitario','unit','unidade individual'}:
        actual_quantity='1'
    quantity_sources=[('input',explicit('units_per_pack','quantity'),_quantity(title)),
                      ('catalog',attribute('UNITS_PER_PACK','ITEMS_PER_PACK','UNITS_PER_PACKAGE'),_quantity(actual_title))]
    expected={
        'brand':brand,'model':model,'quantity':expected_quantity,
        'current':explicit('current','amperage') or _nominal(title,'A'),
        'voltage':explicit('voltage') or _nominal(title,'V'),
        'poles':explicit('poles'), 'version':explicit('version'),
        'color':explicit('color'), 'accessories':explicit('accessories'),
        'quality_class':explicit('quality_class'),
        'gtin':_valid_gtin(explicit('gtin','ean')), 'mpn':explicit('mpn'),
        'curve':explicit('curve','trip_curve') or _curve(title),
        'buttons':explicit('buttons','button_count') or _buttons(title),
        'frequency_mhz':explicit('frequency_mhz') or _frequency_mhz(explicit('frequency') or title),
        'connections':explicit('connections','connector') or _connections(title)}
    actual={
        'brand':actual_brand,'model':actual_model,'quantity':actual_quantity,
        'current':attribute('AMPERAGE','NOMINAL_CURRENT') or _nominal(actual_title,'A'),
        'voltage':attribute('VOLTAGE') or _nominal(actual_title,'V'),
        'poles':attribute('NUMBER_OF_POLES'), 'version':attribute('VERSION'),
        'color':attribute('COLOR'), 'accessories':attribute('ACCESSORIES'),
        'quality_class':attribute('QUALITY_CLASS'),
        'gtin':None, 'mpn':attribute('PART_NUMBER','MPN'),
        'curve':attribute('TRIPPING_CURVE','TRIP_CURVE') or _curve(actual_title),
        'buttons':attribute('NUMBER_OF_BUTTONS','BUTTONS_NUMBER') or _buttons(actual_title),
        'frequency_mhz':_frequency_mhz(attribute('FREQUENCY','OPERATING_FREQUENCY') or actual_title),
        'connections':attribute('CONNECTOR_TYPE','CONNECTORS') or _connections(actual_title)}
    catalog_gtins=[gtin for value in re.split(r'[,;|]',str(attribute('GTIN','EAN') or ''))
                   if (gtin:=_valid_gtin(value))]
    if catalog_gtins:
        actual['gtin']=next((gtin for gtin in catalog_gtins
                             if gtin.lstrip('0')==str(expected['gtin']).lstrip('0')),catalog_gtins[0])
    for text,target in [(title,expected),(actual_title,actual)]:
        if target['version'] is None:
            version=re.search(r'\b(?:vers[aã]o\s*|rev\.?\s*|v)([0-9]+(?:\.[0-9]+)*)\b',text,re.I)
            if version:target['version']=version[1]
    for text,target in [(title,expected),(actual_title,actual)]:
        if target['poles'] is None:
            for word,number in [('monopolar',1),('bipolar',2),('tripolar',3),('tetrapolar',4)]:
                if contained(word,text):target['poles']=number;break
    evidence=[];differences=[];missing=[]
    labels={'brand':'marca','model':'modelo','quantity':'quantidade','current':'corrente',
            'voltage':'tensão','poles':'polos','version':'versão','color':'cor',
            'accessories':'acessórios','quality_class':'classe de qualidade',
            'gtin':'GTIN','mpn':'código do fabricante',
            'curve':'curva','buttons':'botões','frequency_mhz':'frequência (MHz)','connections':'conexões'}
    numeric={'quantity','current','voltage','poles','buttons','frequency_mhz'}
    def comparable(field,value):
        if field in {'model','mpn'}:return _model_key(value)
        if field=='gtin':return str(value).lstrip('0')
        if field=='curve':return (_curve(value) or _normal(value)).casefold()
        if field=='connections':return _connections(value) or _normal(value)
        if field in numeric:
            found=re.search(r'[0-9]+(?:[.,][0-9]+)?',str(value))
            return float(found[0].replace(',','.')) if found else _normal(value)
        return _normal(value)
    for field,wanted in expected.items():
        # Core identity always needs proof; other characteristics need proof
        # when requested and must not be filled from the competitor.
        got=actual[field]
        if field in ('gtin','mpn') and (wanted is None or got is None):continue
        if wanted is None and field in ('current','voltage','poles','curve','buttons','frequency_mhz','connections','quality_class'):
            continue
        if field not in ('brand','model','quantity') and wanted is None and got is None:continue
        if wanted is None or got is None:
            status='missing';missing.append(field)
        elif comparable(field,wanted)==comparable(field,got):status='match'
        else:
            status='different'
            differences.append(labels[field]+': procurado '+str(wanted)+'; referência '+str(got))
        evidence.append({'field':field,'expected':wanted,'actual':got,'status':status,
                         'source':'Identificação informada e atributos/título do catálogo API'})
    for origin,field_quantity,title_quantity in quantity_sources:
        if (field_quantity is not None and title_quantity is not None
                and comparable('quantity',field_quantity)!=comparable('quantity',title_quantity)):
            if 'quantity' not in missing:missing.append('quantity')
            evidence.append({'field':'quantity','expected':field_quantity,'actual':title_quantity,
                             'status':'conflict','source':origin+': campo de quantidade contradiz título'})
    if title_model and catalog_variant and _model_key(title_model)!=_model_key(catalog_variant):
        differences.append('Modelo em conflito entre o título e os atributos do catálogo')
    title_target_storage=_storage_values(title)
    wanted_storage=_storage_values(explicit('storage')) or title_target_storage
    title_storage=_storage_values(actual_title)
    field_storage=_storage_values(attribute('INTERNAL_MEMORY','STORAGE_CAPACITY','SSD_CAPACITY','HARD_DRIVE_CAPACITY'))
    got_storage=field_storage or title_storage
    if wanted_storage or got_storage:
        ambiguous=(len(wanted_storage)!=1 or len(got_storage)!=1
                   or bool(field_storage and title_storage and field_storage!=title_storage)
                   or bool(title_target_storage and title_target_storage!=wanted_storage))
        status='missing' if ambiguous else 'match' if wanted_storage==got_storage else 'different'
        labels['storage']='armazenamento da variante'
        if ambiguous:missing.append('storage')
        if status=='different':
            differences.append('Armazenamento: procurado '+next(iter(wanted_storage))+'; referência '+next(iter(got_storage)))
        evidence.append({'field':'storage','expected':', '.join(sorted(wanted_storage)),
                         'actual':', '.join(sorted(got_storage)),'status':status,'source':'Capacidade na ficha e no título'})
    wanted_tx={_model_key(code) for code in re.findall(_TX_MODEL,title,re.I)}
    found_tx={_model_key(code) for code in re.findall(_TX_MODEL,actual_title,re.I)}
    if wanted_tx and found_tx-wanted_tx and len(found_tx)>1:
        differences.append('Kit inclui outro modelo de controle: '+', '.join(sorted(found_tx-wanted_tx)).upper())
    if re.search(r'\b(?:compativel|similar|paralelo|reposicao)\s+(?:com|para|ao?)\b',_normal(actual_title)):
        differences.append('O anúncio se apresenta como compatível ou de reposição')
    for pattern in (r'\bplaca de comando\b',r'\b(?:fonte|suporte|cabo|estojo) inclus[oa]\b',
                    r'\b(?:sem|com) (?:fonte|injetor|suporte|receptor)\b'):
        wanted=set(re.findall(pattern,_normal(title)))
        got=set(re.findall(pattern,_normal(actual_title)))
        if got-wanted and not explicit('accessories'):
            differences.append('Composição do anúncio: '+', '.join(sorted(got-wanted)))
    classification='similar' if differences else 'unverified' if missing else 'exact'
    matches={item['field'] for item in evidence if item['status']=='match'}
    # Useful commercial context without claiming equivalence or offer terms.
    # Both brand and model must be supported by the public identity and catalog.
    comparison_group=('exact' if classification=='exact' else
                      'similar' if classification=='similar' else
                      'same_model' if {'brand','model'}.issubset(matches) else 'incomplete')
    label={'exact':'Identidade de catálogo compatível; oferta comercial ainda precisa de validação',
           'similar':'SEMELHANTE, não é o mesmo item: '+'; '.join(differences),
           'unverified':'Equivalência não comprovada: confirmar dados ausentes ou contraditórios de '+', '.join(labels[x] for x in missing)}[classification]
    return {'identity_match':classification,'comparison_group':comparison_group,'evidence':evidence,'differences':differences,
            'missing_fields':missing,'comparison':label,'baseline_eligible':False,
            'quality_note':'Marca e preço não comprovam qualidade; classe somente quando documentada.'}

def _rank(row):
    if row['identity_match']=='exact':
        return 0
    if row['comparison_group']=='same_model':
        return 1
    matches={field['field'] for field in row['evidence'] if field['status']=='match'}
    return 2 if {'brand','model'} & matches else 3


def _searches(identity):
    title=str(identity.get('title') or '').strip()[:200]
    gtin=_valid_gtin(identity.get('gtin') or identity.get('ean'))
    if gtin:
        yield {'product_identifier':gtin}
    brand=identity.get('brand') or identity.get('marca')
    model=identity.get('mpn') or identity.get('model')
    focused=' '.join(str(value) for value in (brand,model) if value)
    if focused and _normal(focused)!=_normal(title):
        yield {'q':focused[:120]}
    if title:
        yield {'q':title}


def discover(identity, get=None):
    global _rate_limit_until
    observed=datetime.now(timezone.utc).isoformat()
    result={'source':'Mercado Livre API','credential_owner':'Conta OAuth autorizada nesta instalação; identidade vendedora não inferida',
            'observed_at':observed,'write_enabled':False,'candidates':[],'offers':[],'limitations':[]}
    deadline=time.monotonic()+40
    if time.monotonic()<_rate_limit_until:
        result['api_error']=True
        result['limitations'].append('Mercado Livre limitou temporariamente consultas (HTTP 429). O sistema aguarda 60 segundos antes de tentar de novo; o limite pode durar mais. Referências anteriores mantêm a data original.')
        return result
    if get is None:
        sys.path.insert(0,str(ROOT/'scripts'))
        import ml_oauth_local
        if not (ml_oauth_local.HOME/'app.dpapi').is_file() or not (ml_oauth_local.HOME/'tokens.dpapi').is_file():
            result['api_error']=True
            result['limitations'].append('Configuração ou autorização local do Mercado Livre ausente neste computador. É necessário configurar o aplicativo e autorizar a conta antes de pesquisar.')
            return result
        try:
            token=access_token(ml_oauth_local)
        except Exception:
            result['api_error']=True
            result['limitations'].append('Autorização OAuth indisponível ou renovação não concluída. Reautorize o Mercado Livre se persistir.')
            return result
        def get(path):
            remaining=deadline-time.monotonic()
            if remaining<=0:raise TimeoutError('Tempo limite da pesquisa atingido')
            req=urllib.request.Request('https://api.mercadolibre.com'+path,
                headers={'Authorization':'Bearer '+token})
            with urllib.request.urlopen(req,timeout=min(10,remaining)) as response:
                return json.load(response)
    identity=_public_identity(identity)
    searches=list(_searches(identity))
    if not searches:
        result['limitations'].append('Nome técnico necessário; SKU interno não é identificação pública.')
        return result
    try:
        candidates={}
        for search in searches:
            try:
                found=get('/products/search?'+urllib.parse.urlencode({'site_id':'MLB','status':'active','limit':12,**search}))
            except urllib.error.HTTPError as error:
                if error.code not in (400,404) or len(searches)==1:raise
                result['limitations'].append('Uma estratégia de identificação não retornou catálogo (HTTP '+str(error.code)+').')
                continue
            for candidate in found.get('results',[])[:12]:
                cid=candidate.get('id')
                if re.fullmatch(r'MLB[0-9]+',str(cid)) and cid not in candidates:
                    candidates[cid]=candidate
        query_title=_normal(identity.get('title'))
        ranked=sorted(((classify_identity(identity,c),c) for c in candidates.values()),
                      key=lambda pair:(_rank(pair[0]),len(pair[0]['differences']),len(pair[0]['missing_fields']),
                                       -token_sort_ratio(query_title,_normal(pair[1].get('name'))) if token_sort_ratio else 0))
        sellers=set()
        best_offer_rank=4
        for comparison,candidate in ranked[:5]:
            rank=_rank(comparison)
            if rank==3 or (len(sellers)>=MARKET_REFERENCE_LIMIT and rank>best_offer_rank):
                break
            if time.monotonic()>=deadline:
                result['api_error']=True
                result['limitations'].append('Tempo limite da pesquisa atingido; referências obtidas foram preservadas.')
                break
            row={k:candidate.get(k) for k in ('id','name','status','domain_id','permalink')}
            row['attributes']=[{k:a.get(k) for k in ('id','name','value_name')} for a in candidate.get('attributes') or [] if isinstance(a,dict)][:35]
            row.update(comparison,price_is_offer=False,reference_rank=rank)
            result['candidates'].append(row)
            if not re.fullmatch(r'MLB[0-9]+',str(row.get('id',''))):
                continue
            try:
                listings=get('/products/'+row['id']+'/items?limit=10')
                for listing in listings.get('results',[])[:10]:
                    if listing.get('currency_id')!='BRL' or listing.get('condition')!='new' or type(listing.get('price')) not in (int,float) or not math.isfinite(listing['price']) or listing['price']<=0:
                        continue
                    item_id=listing.get('item_id')
                    if not re.fullmatch(r'MLB[0-9]+',str(item_id)) or not listing.get('seller_id'):
                        continue
                    minimum=listing.get('min_purchase_unit')
                    if type(minimum) in (int,float) and minimum>1:
                        continue
                    sellers.add(str(listing['seller_id']))
                    best_offer_rank=min(best_offer_rank,rank)
                    original=listing.get('original_price')
                    original=original if type(original) in (int,float) and math.isfinite(original) and original>listing['price'] else None
                    result['offers'].append({'item_id':listing.get('item_id'),'catalog_product_id':row['id'],
                        'reference_rank':rank,
                        'title':row['name'],'seller_id':listing.get('seller_id'),'price':listing['price'],
                        'observed_at':observed,'source':'API /products/{id}/items',
                        'offer_price_context':'Preço anunciado no catálogo; estoque e condições de pagamento não verificados.',
                        'original_price':original,'promotion_reported':bool(listing.get('deal_ids') or original),
                        'url':'https://www.mercadolivre.com.br/p/'+row['id']+'?wid='+str(listing.get('item_id')),
                        **comparison,
                        'shipping_note':'Frete do vendedor não confirmado; frete grátis ao comprador não significa custo zero.'})
            except urllib.error.HTTPError as error:
                result['api_error']=True
                if error.code==429:
                    _rate_limit_until=time.monotonic()+_RATE_LIMIT_COOLDOWN_SECONDS
                    result['limitations'].append('Mercado Livre limitou temporariamente esta consulta (HTTP 429). Outras ofertas desta pesquisa não serão solicitadas agora.')
                    break
                result['limitations'].append('API Mercado Livre: ofertas do catálogo '+row['id']+' recusadas, HTTP '+str(error.code))
            except Exception:
                result['limitations'].append('Não foi possível consultar ofertas do catálogo '+row['id'])
                result['api_error']=True
        result['connected']=True
        result['partial']=bool(result.get('api_error') and result['offers'])
        result['limitations'].append('Preços vêm das ofertas do catálogo. Preço final no checkout, estoque e condições de pagamento precisam de confirmação.')
    except urllib.error.HTTPError as error:
        result['connected']=False
        result['api_error']=True
        if error.code==429:
            _rate_limit_until=time.monotonic()+_RATE_LIMIT_COOLDOWN_SECONDS
            result['limitations'].append('Mercado Livre limitou temporariamente esta consulta (HTTP 429). Aguarde antes de pesquisar novamente; referências anteriores mantêm a data original.')
        else:
            result['limitations'].append('Busca de catálogo recusada pela API: HTTP '+str(error.code)+'. Não inferir permissão de pesquisa a partir do login válido.')
    except Exception:
        result['connected']=False
        result['api_error']=True
        result['limitations'].append('Consulta API não concluída; token pode precisar de renovação ou rede indisponível.')
    return result
