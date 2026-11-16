"""Prepara numeração EAN-13 sintética para campos vazios do ERP.

Não atribui GTIN GS1, não consulta titularidade e não publica anúncios.
Usar somente no fluxo interno explicitamente escolhido pelo gestor.
"""
import argparse,csv,io,json,secrets,sys
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'projects/estudo-de-mercado/panel'))
from store import InterProcessLock
from olist_gtin_lote import save

ORIGIN='generated_internal_unverified'

def digit(base):
    return str((-sum(int(v)*(3 if i%2==0 else 1) for i,v in enumerate(reversed(base))))%10)

def read(path):
    text=path.read_text(encoding='utf-8-sig')
    rows=list(csv.DictReader(io.StringIO(text),delimiter=';' if ';' in text.splitlines()[0] else ','))
    if not rows or not {'sku','gtin'}<=set(rows[0]):raise ValueError('CSV exige sku e gtin como texto')
    if any(not r['sku'].strip() for r in rows) or len({r['sku'].strip() for r in rows})!=len(rows):
        raise ValueError('SKU vazio ou duplicado no CSV')
    return [{'sku':r['sku'].strip(),'gtin':r['gtin'].strip()} for r in rows]

def prepare(rows, inventory, registry, randbelow=secrets.randbelow):
    owners={}
    for row in inventory:
        if row['gtin']:owners.setdefault(row['gtin'].zfill(14),set()).add(row['sku'])
    used=set(owners)|{r['gtin'].zfill(14) for r in registry.values()}
    output=[]
    for row in rows:
        sku=row['sku']
        if row['gtin']:continue  # nunca substituir código existente
        current=next((r for r in inventory if r['sku']==sku),None)
        if current is None:raise ValueError('SKU ausente do inventário ativo/inativo: '+sku)
        if current['gtin']:continue
        if sku in registry:
            value=registry[sku]
            if owners.get(value['gtin'].zfill(14),set())-{sku}:raise ValueError('Colisão no inventário: '+sku)
        else:
            for attempt in range(1000):
                base=str(100000000000+randbelow(900000000000));code=base+digit(base)
                if code.zfill(14) not in used:break
            else:raise ValueError('Não foi possível reservar número sem colisão local')
            value={'gtin':code,'origin':ORIGIN};registry[sku]=value;used.add(code.zfill(14))
        output.append({'sku':sku,**value})
    return output

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('input',type=Path);p.add_argument('--inventory',type=Path,required=True)
    p.add_argument('--registry',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    p.add_argument('--ack-unverified',action='store_true',required=True,
                   help='Reconhece que a numeração é sintética e não comprova atribuição GS1')
    a=p.parse_args();a.registry.parent.mkdir(parents=True,exist_ok=True)
    with InterProcessLock(a.registry.with_suffix('.lock'),timeout=1).hold():
        reg=json.loads(a.registry.read_text(encoding='utf8')) if a.registry.exists() else {}
        out=prepare(read(a.input),read(a.inventory),reg)
        save(a.registry,reg)
        a.output.parent.mkdir(parents=True,exist_ok=True)
        with a.output.open('w',newline='',encoding='utf8') as f:
            w=csv.DictWriter(f,fieldnames=['sku','gtin','origin'],delimiter=';');w.writeheader();w.writerows(out)
    print(f'{len(out)} linhas preparadas. Numeração interna não verificada. Nenhuma escrita ERP ou publicação.')

if __name__=='__main__':main()
