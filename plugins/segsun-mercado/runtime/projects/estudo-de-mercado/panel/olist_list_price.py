"""Update one Olist price-list entry after an explicit, durable preview."""
from datetime import datetime, timedelta
from decimal import Decimal
import json
import re
import secrets

from commercial_plan import LISTS
from olist_api import OlistAPI
from olist_execution import atomic, digest, sku_text
from store import InterProcessLock, PanelError


def _directory(store):
    return store.data_dir / 'olist-list-prices'


def pending_price_write(store):
    for path in _directory(store).glob('*.json'):
        plan = json.loads(path.read_text(encoding='utf-8'))
        if plan['status'] == 'pending':
            return plan
    return None


def _entries(listing):
    rows = listing.get('excecoes')
    if not isinstance(rows, list):
        raise PanelError(502, 'A Olist não retornou a lista completa de preços.')
    entries = {}
    for row in rows:
        product_id = row.get('idProduto')
        if type(product_id) is not int or product_id <= 0 or product_id in entries or 'preco' not in row:
            raise PanelError(502, 'A lista retornou um registro sem preço ou sem identificação única.')
        promotion = row.get('precoPromocional')
        entries[product_id] = {'idProduto': product_id, 'preco': float(row['preco']),
                               'precoPromocional': float(promotion) if promotion is not None else None}
    return entries


def _payload(listing, entries):
    return {'descricao': listing['descricao'], 'acrescimoDesconto': listing['acrescimoDesconto'],
            'itens': [entries[key] for key in sorted(entries)]}


def _resolve_product(api, listing, sku):
    ids = [row['idProduto'] for row in listing['excecoes'] if row.get('codigo') == sku]
    if len(ids) > 1:
        raise PanelError(409, 'O SKU aparece mais de uma vez na lista. Confira na Olist.')
    product = api.get(f'/produtos/{ids[0]}') if ids else api.find(sku)
    if (ids and not product) or (product and (product.get('sku') != sku or (ids and product.get('id') != ids[0]))):
        raise PanelError(409, 'O vínculo do SKU diverge do cadastro retornado pela Olist.')
    return product


def prepare(store, body, api=None):
    if not isinstance(body, dict):
        raise PanelError(422, 'Informe o SKU, a lista e o novo preço.')
    sku = sku_text(body.get('sku'))
    list_name = body.get('list_name')
    value = str(body.get('price', '')).strip().replace(',', '.')
    if list_name not in LISTS.values() or not re.fullmatch(r'\d{1,9}(?:\.\d{1,2})?', value) or Decimal(value) <= 0:
        raise PanelError(422, 'Escolha a lista MELI e informe um preço maior que zero com até duas casas decimais.')
    price = float(Decimal(value))
    api = api or OlistAPI()
    with InterProcessLock(store.data_dir / 'olist-writer.lock', timeout=.5).hold():
        pending = pending_price_write(store)
        if pending:
            return pending
        api.verify()
        matches = [row for row in api.pages('/listas-precos') if row.get('descricao') == list_name]
        if len(matches) != 1:
            raise PanelError(409, 'A lista escolhida precisa existir uma única vez na Olist.')
        list_id = matches[0]['id']
        listing = api.get(f'/listas-precos/{list_id}')
        if listing.get('descricao') != list_name or listing.get('id') != list_id:
            raise PanelError(409, 'A lista mudou durante a consulta. Consulte novamente.')
        entries = _entries(listing)
        product = _resolve_product(api, listing, sku)
        if not product:
            return {'status': 'missing_sku', 'sku': sku, 'list_name': list_name, 'price': price}
        plan = {'id': secrets.token_hex(16), 'sku': sku, 'list_id': list_id, 'list_name': list_name,
                'price': price, 'created_at': store.now_iso()}
        product_id = product['id']
        current = entries.get(product_id)
        promotion = current['precoPromocional'] if current else 0.0
        if promotion and Decimal(str(promotion)) > Decimal(value):
            raise PanelError(422, 'O novo preço está abaixo do preço promocional registrado nesta lista.')
        before = digest(_payload(listing, entries))
        entries[product_id] = {'idProduto': product_id, 'preco': price, 'precoPromocional': promotion}
        plan.update(product_id=product_id, title=product.get('descricao'), product_status=product.get('situacao'),
                    before_price=current['preco'] if current else None, promotion=promotion, status='prepared',
                    before=before, after=digest(_payload(listing, entries)))
        atomic(_directory(store) / (plan['id'] + '.json'), plan)
        return plan


def execute(store, body, api=None):
    if not isinstance(body, dict):
        raise PanelError(422, 'Confirmação inválida.')
    plan_id = body.get('id')
    if not isinstance(plan_id, str) or not re.fullmatch(r'[a-f0-9]{32}', plan_id) or body.get('confirmed') is not True:
        raise PanelError(422, 'Confira e confirme a alteração exata antes de continuar.')
    with InterProcessLock(store.data_dir / 'olist-writer.lock', timeout=.5).hold():
        path = _directory(store) / (plan_id + '.json')
        if not path.is_file():
            raise PanelError(404, 'Prévia não encontrada. Consulte novamente.')
        plan = json.loads(path.read_text(encoding='utf-8'))
        if plan['status'] == 'verified':
            return plan
        if plan['status'] not in ('prepared', 'pending'):
            raise PanelError(409, 'Esta prévia não permite gravar um preço. Consulte o SKU novamente.')
        if plan['status'] == 'prepared':
            if store.now() - datetime.fromisoformat(plan['created_at']) >= timedelta(minutes=15):
                raise PanelError(409, 'A prévia expirou. Consulte o SKU novamente.')
            if pending_price_write(store):
                raise PanelError(409, 'Confira a alteração pendente antes de gravar outra.')
            for item in store.read_state()['items']:
                full_plan = item.get('olist_plan') or {}
                if (full_plan.get('status') in ('executing', 'needs_reconciliation')
                        and (full_plan.get('pricing') or {}).get('price_list_name') == plan['list_name']):
                    raise PanelError(409, 'Confira o plano de cadastro pendente que usa esta lista antes de gravar.')
        api = api or OlistAPI()
        api.verify()
        endpoint = f"/listas-precos/{plan['list_id']}"
        listing = api.get(endpoint)
        entries = _entries(listing)
        product = _resolve_product(api, listing, plan['sku'])
        if not product or product.get('id') != plan['product_id']:
            raise PanelError(409, 'O SKU passou a apontar para outro cadastro. Confira na Olist.')
        observed = digest(_payload(listing, entries))
        if plan['status'] == 'prepared':
            if product.get('situacao') != plan['product_status']:
                raise PanelError(409, 'A situação do produto mudou desde a prévia. Consulte novamente.')
            if observed != plan['before']:
                raise PanelError(409, 'A lista mudou desde a prévia. Consulte novamente antes de gravar.')
            entries[plan['product_id']] = {'idProduto': plan['product_id'], 'preco': plan['price'],
                                           'precoPromocional': plan['promotion']}
            payload = _payload(listing, entries)
            if observed != plan['after']:
                plan.update(status='pending', attempted_at=store.now_iso())
                atomic(path, plan)
                try:
                    api.request('PUT', endpoint, payload)
                except PanelError:
                    # A lost response can still mean the Olist applied the write.
                    pass
                listing = api.get(endpoint)
                observed = digest(_payload(listing, _entries(listing)))
        if observed == plan['after']:
            plan.update(status='verified', verified_at=store.now_iso())
            atomic(path, plan)
        return plan
