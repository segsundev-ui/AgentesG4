"""CSV SKU/GTIN -> preview, approved write, or read-only reconciliation.

Uses existing protected Olist V3 transport. No random identifiers or ad publication.
"""
import argparse
import csv
import hashlib
import json
import os
import sys
import time
from pathlib import Path

PANEL = Path(__file__).resolve().parents[1] / 'projects/estudo-de-mercado/panel'
sys.path.insert(0, str(PANEL))
PROTECTED = ('id', 'sku', 'descricao', 'descricaoComplementar', 'tipo', 'produtoPai',
             'situacao', 'kit', 'variacoes', 'anexos', 'precos', 'estoque', 'dimensoes',
             'garantia', 'ncm', 'origem', 'marca', 'categoria', 'observacoes')


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + '.tmp')
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf8')
    os.replace(temp, path)


def read_csv(path):
    text = path.read_text(encoding='utf-8-sig')
    reader = csv.DictReader(text.splitlines(), delimiter=';' if ';' in text.splitlines()[0] else ',')
    if not {'sku', 'gtin'} <= set(reader.fieldnames or []):
        raise ValueError('CSV exige colunas sku e gtin, mantidas como texto.')
    rows = []
    for row in reader:
        sku, code = row['sku'].strip(), row['gtin'].strip()
        if not sku or len(sku) > 64 or len(code) not in (8, 12, 13, 14) or not code.isascii() or not code.isdigit() or set(code) == {'0'}:
            raise ValueError('SKU ou GTIN inválido no CSV.')
        total = sum(int(d) * (3 if i % 2 == 0 else 1) for i, d in enumerate(reversed(code[:-1])))
        if (-total) % 10 != int(code[-1]):
            raise ValueError('Dígito verificador inválido para SKU ' + sku)
        entry={'sku': sku, 'gtin': code}
        if row.get('origin'):
            if row['origin'] not in ('generated_internal_unverified','assigned_verified'):
                raise ValueError('Origem de código não reconhecida')
            entry['origin']=row['origin']
        rows.append(entry)
    if not rows or len({x['sku'] for x in rows}) != len(rows) or len({x['gtin'].zfill(14) for x in rows}) != len(rows):
        raise ValueError('Lote vazio ou SKU/GTIN repetido. Revisar atribuição por item.')
    return rows


def endpoint(product):
    parent = product.get('produtoPai')
    if parent:
        parent_id = parent.get('id') if isinstance(parent, dict) else parent
        if not parent_id:
            raise ValueError('Pai sem ID: não é seguro gravar filho.')
        return f"/produtos/{parent_id}/variacoes/{product['id']}"
    return '/produtos/' + str(product['id'])


def unchanged(before, after):
    for key in PROTECTED:
        if before.get(key) != after.get(key):
            raise ValueError('Campo protegido divergiu: ' + key)


def prepare(api, rows, replace=False):
    api.verify()
    entries = []
    for row in rows:
        product = api.find(row['sku'])  # transport rejects ambiguous active/inactive duplicates
        if not product or product['sku'] != row['sku']:
            raise ValueError('SKU não localizado: ' + row['sku'])
        old = product.get('gtin') or ''
        if old and old != row['gtin'] and not replace:
            raise ValueError('GTIN existente: usar --replace-existing após revisar ' + row['sku'])
        entries.append({'sku': row['sku'], 'before': product, 'path': endpoint(product),
                        'origin': row.get('origin','provided_unverified'),
                        'payload': {'sku': row['sku'], 'descricao': product['descricao'], 'gtin': row['gtin']}})
    return {'version': 1, 'entries': entries, 'scope': 'GTIN somente; não altera tags nem publica anúncios'}


def execute(api, plan, journal, reconcile=False):
    api.verify()
    results = []
    for entry in plan['entries']:
        before, body = entry['before'], entry['payload']
        key = str(before['id'])
        attempt = journal / (key + '-attempt.json')
        current = api.get('/produtos/' + key)
        unchanged(before, current)
        if current.get('gtin', '') == body['gtin']:
            results.append({'sku': entry['sku'], 'gtin': body['gtin'], 'status': 'conferido'})
            save(journal / (key + '-verified.json'), current)
            continue
        if attempt.exists():
            raise ValueError('Tentativa anterior sem resultado desejado: conciliar manualmente ' + entry['sku'])
        if current.get('gtin', '') != before.get('gtin', ''):
            raise ValueError('GTIN mudou depois da prévia: refazer plano ' + entry['sku'])
        if reconcile:
            results.append({'sku': entry['sku'], 'status': 'ainda não aplicado'})
            continue
        save(attempt, {'time': time.time(), 'method': 'PUT', 'path': entry['path'], 'payload': body})
        # No retry of mutations, even when the HTTP response is uncertain.
        response = api.request('PUT', entry['path'], body)
        save(journal / (key + '-response.json'), {'response': response})
        after = api.get('/produtos/' + key)
        save(journal / (key + '-reread.json'), after)
        unchanged(before, after)
        if after.get('gtin') != body['gtin']:
            raise ValueError('GTIN não confirmado por releitura: ' + entry['sku'])
        save(journal / (key + '-verified.json'), after)
        results.append({'sku': entry['sku'], 'gtin': body['gtin'], 'status': 'gravado e conferido'})
    save(journal / 'result.json', results)
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('csv', type=Path)
    parser.add_argument('--journal', type=Path, required=True, help='Diretório privado persistente fora do Git; reutilizar na retomada')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--apply', action='store_true', help='Executar plano previamente revisado')
    mode.add_argument('--reconcile', action='store_true', help='Somente leitura, não repete tentativa')
    parser.add_argument('--replace-existing', action='store_true')
    args = parser.parse_args()
    rows = read_csv(args.csv)
    digest = hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()
    path = args.journal / 'plan.json'
    from olist_api import OlistAPI
    transport = OlistAPI()
    class API:
        def __getattr__(self, name):
            fn = getattr(transport, name)
            def paced(*a, **kw):
                time.sleep(1.7)
                return fn(*a, **kw)
            return paced
    api = API()
    # Cross-process exclusion also covers dry-run preparation and reconciliation.
    from store import InterProcessLock
    args.journal.mkdir(parents=True, exist_ok=True)
    with InterProcessLock(args.journal / 'execution.lock', timeout=1).hold():
        if not path.exists():
            if args.apply or args.reconcile:
                raise ValueError('Execute primeiro a prévia sem --apply/--reconcile e revise plan.json.')
            plan = prepare(api, rows, args.replace_existing)
            plan['input_hash'] = digest
            save(path, plan)
        else:
            plan = json.loads(path.read_text('utf8'))
            if plan.get('input_hash') != digest:
                raise ValueError('CSV diferente do plano. Não reutilize o journal de outro lote.')
        if args.apply or args.reconcile:
            print(json.dumps(execute(api, plan, args.journal, args.reconcile), ensure_ascii=False, indent=2))
        else:
            for entry in plan['entries']:
                print(entry['sku'], entry['before'].get('situacao'), entry['before'].get('gtin') or '(vazio)', '->', entry['payload']['gtin'])
            print('PRÉVIA: nenhuma escrita. Validação matemática não confirma atribuição do código ao produto.')


if __name__ == '__main__':
    main()
