"""Exact SKU lookup only. Token inherited temporarily from protected PS loader."""
import json,os,re,sys,urllib.request,urllib.parse,urllib.error

def call(endpoint, **fields):
    if endpoint not in {'info.php','produtos.pesquisa.php','produto.obter.php'}:
        raise ValueError('Somente leitura')
    data=urllib.parse.urlencode(dict(token=os.environ['OLIST_SESSION_TOKEN'],formato='JSON',**fields)).encode()
    with urllib.request.urlopen('https://api.tiny.com.br/api2/'+endpoint,data=data,timeout=25) as response:
        result=json.load(response)['retorno']
    if result.get('status')!='OK':
        if str(result.get('codigo_erro'))=='20':return {'produtos':[]}
        raise ValueError('API Olist recusou a consulta; código '+str(result.get('codigo_erro','não informado')))
    return result

def lookup(sku):
    account=call('info.php')
    number=re.sub(r'\D','',str(account['conta']['cnpj_cpf']))
    if not number.endswith('0160'):raise ValueError('Conta divergente')
    result=call('produtos.pesquisa.php',pesquisa=sku)
    matches=[r['produto'] for r in result.get('produtos',[]) if str(r['produto'].get('codigo'))==sku]
    if len(matches)!=1:return {'verified':True,'found':False,'message':'SKU exato ausente ou ambíguo na consulta Olist.'}
    product=call('produto.obter.php',id=str(matches[0]['id']))['produto']
    return {'verified':True,'found':True,'sku':product.get('codigo'),'title':product.get('nome'),
            'weight_kg':product.get('peso_bruto'),'product_type':product.get('tipoVariacao'),
            'brand':product.get('marca'),'gtin':product.get('gtin'),
            'message':'Identidade encontrada na Olist; custo informado pelo gestor preservado.'}

if __name__=='__main__':
    try:print(json.dumps(lookup(sys.argv[1]),ensure_ascii=True))
    except urllib.error.HTTPError as error:print(json.dumps({'verified':False,'found':False,'message':'API Olist: HTTP '+str(error.code)}));sys.exit(1)
    except ValueError as error:print(json.dumps({'verified':False,'found':False,'message':str(error)}));sys.exit(1)
    except Exception:print(json.dumps({'verified':False,'found':False,'message':'Consulta Olist não concluída; confira conexão e SKU.'}));sys.exit(1)
