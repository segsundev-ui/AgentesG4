"""Verified market observations and a deterministic price scenario."""
from datetime import datetime, timedelta
import re
from statistics import median
from urllib.parse import parse_qs, urlsplit

import calculate
from store import IDENTITY_KEYS, MAX_COST, PanelError, _composition_identity


def identity(item):
    inp = item['input']
    return [inp.get(key) for key in IDENTITY_KEYS] + [_composition_identity(inp.get('study'))]


def record(store, body):
    if not isinstance(body,dict):
        raise PanelError(422, 'Conferência inválida.')
    try:
        url = urlsplit(str(body.get('url') or ''))
        host = url.hostname or ''
        if (url.scheme != 'https' or url.username or url.password
                or not (host == 'mercadolivre.com.br' or host.endswith('.mercadolivre.com.br'))):
            raise ValueError
        listing = re.search(r'\bMLB-?(\d+)\b', ' '.join(parse_qs(url.query).get('wid', [])), re.I)
        if listing is None and not url.path.startswith('/p/'):
            listing = re.search(r'\bMLB-?(\d+)\b', url.path, re.I)
        if listing is None:
            raise ValueError
    except ValueError:
        raise PanelError(422, 'Informe o link do anúncio específico do Mercado Livre, com seu código MLB.')
    seller = str(body.get('seller') or '').strip()
    price = body.get('price')
    condition = body.get('condition')
    if not seller or len(seller)>100 or not calculate._finite_positive(price) or price>MAX_COST:
        raise PanelError(422, 'Informe vendedor e preço observado.')
    if condition not in ('standard','cash','pix','coupon') or body.get('same_variant') is not True:
        raise PanelError(422, 'Confirme a mesma variante, composição e condição do produto, e selecione a forma de pagamento.')
    listing_id = 'MLB'+listing[1]

    def change(state):
        item = store._find_item(state, body.get('id'))
        if item is None:
            raise PanelError(404, 'Estudo não encontrado.')
        if item['revision'] != body.get('expected_revision'):
            raise PanelError(409, 'O produto mudou. Reabra a conferência.')
        from mercado_api import _public_identity, _storage_values, _normal
        public=_public_identity(item['input'])
        if _normal(public.get('model')).startswith('iphone') and len(_storage_values(public.get('storage') or public['title']))!=1:
            raise PanelError(422, 'Defina uma capacidade de armazenamento no título ou nas especificações do estudo.')
        snapshot = identity(item)
        rows = item.setdefault('confirmed_market_offers', [])
        row = {'listing_id':listing_id, 'seller':seller, 'price':price, 'condition':condition,
               'observed_at':store.now_iso(), 'identity':snapshot}
        rows.append(row)
        item['confirmed_market_offers'] = rows[-100:]
        return {'saved': True, 'listing_id':listing_id}, True
    result, _ = store._mutate(change)
    return result


def decision(item, now):
    from team_study import _finance
    from commercial_plan import preview

    snapshot = identity(item)
    recent = {}
    for row in reversed(item.get('confirmed_market_offers') or []):
        if row['identity']!=snapshot:
            continue
        age=now-datetime.fromisoformat(row['observed_at'])
        if timedelta(0)<=age<timedelta(hours=48):
            recent.setdefault((row['listing_id'],row['condition']),row)
    prices = sorted((row for row in recent.values() if row['condition']=='standard'), key=lambda row:row['price'])
    standard = {}
    for row in prices:
        standard.setdefault(' '.join(row['seller'].casefold().split()),row)
    rows = list(standard.values())[:7]
    result = {'status':'insufficient', 'confirmed':list(recent.values()), 'standard_count':len(rows)}
    if len(rows)<2:
        return result
    market_price=round(median(row['price'] for row in rows),2)
    result.update(min=rows[0]['price'], max=rows[-1]['price'], median=market_price)
    inp=item['input']
    profile=calculate.pricing_engine.validate_pricing(inp.get('pricing'))
    if not profile:
        return dict(result,status='needs_calculation')
    rates={key:0 if key in profile['disabled_rates'] else value for key,value in profile['rates_pct'].items()}
    freight=profile['manual_shipping'] if profile['shipping_mode']=='manual' else None
    finance=_finance(item,rates,rates['profit'],freight,profile,[{'price':market_price,'label':'Mediana das ofertas confirmadas'}])
    scenario=finance['scenarios'][0]
    result.update(gain=scenario['contribution_amount'], margin=scenario['contribution_margin_pct'],
                  break_even=finance['break_even_price'], target_margin=rates['profit'])
    if result['gain'] is None:
        return dict(result,status='needs_shipping')
    if result['gain']<=0 or result['margin']<rates['profit']:
        return dict(result,status='below_target')
    discount=calculate.pricing_engine.promotion_discount(profile)
    if discount>=100:
        return dict(result,status='needs_discount')
    price=preview(market_price,discount,item['channel'])
    return dict(result,status='suggested',final_price=market_price,list_price=price['list_price'])
