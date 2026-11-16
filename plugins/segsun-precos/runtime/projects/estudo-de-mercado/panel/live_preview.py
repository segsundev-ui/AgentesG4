"""Prévia para edição: resultado real ou faixas explícitas de peso, sem salvar."""
from decimal import Decimal
from engine.pricing_spreadsheet import evaluate_pricing, SHIPPING_TABLE, _shipping_row, shipping_for_price
from engine.pricing_strategy import evaluate_strategy


def _range(rows,key):
    values=[r[key] for r in rows if isinstance(r.get(key),(int,float))]
    return {'min':min(values),'max':max(values)} if values else None


def preview_details(inp,channel,target_price=None):
    if target_price is not None and (type(target_price) not in (int,float) or not 0<target_price<=1000000000):
        raise ValueError('Preço de teste deve ser número positivo, até 1 bilhão')
    profile=inp.get('pricing')
    if not profile:
        return {'mode':'not_configured','summary':None,'test_price':None}
    hypothetical=profile['shipping_mode']=='table' and inp.get('weight_kg') is None
    weights=[float(row[0]) or 0.001 for row in SHIPPING_TABLE] if hypothetical else [inp.get('weight_kg')]
    rows=[];test_rows=[]
    for weight in weights:
        candidate=dict(inp)
        if hypothetical:
            candidate.update(weight_kg=weight,weight_source='Hipótese de faixa da tabela; peso real não informado')
        result=evaluate_pricing(candidate,channel)
        rows.append(result)
        if target_price is not None:
            shipping=profile['manual_shipping'] if profile['shipping_mode']=='manual' else None
            if profile['shipping_mode']=='table' and weight is not None:
                shipping=float(shipping_for_price(_shipping_row(Decimal(str(weight))),
                                                 Decimal(str(target_price)), profile.get('free_shipping', True)))
            test=evaluate_strategy(inp['cost']+profile.get('fixed_fee',0),result['parameters']['rates_pct'],shipping,[target_price],result['desired_margin_pct'])
            test_rows.append(test['scenarios'][0])
    valid=[r for r in rows if r['calculated_price'] is not None]
    summary={key:_range(valid,key) for key in ('calculated_price','adjusted_price','contribution_after_adjustment','margin_after_adjustment_pct','break_even_price','adjusted_shipping_used','commercial_list_price','calculated_gain','calculated_margin_pct','calculated_break_even')}
    target=None
    if test_rows:
        target={'price':target_price,'contribution':_range(test_rows,'contribution_amount'),'margin':_range(test_rows,'contribution_margin_pct')}
    return {'mode':'weight_scenarios' if hypothetical else 'declared','scenario_count':len(valid),
            'summary':summary if valid else None,'test_price':target,'saved':False}
