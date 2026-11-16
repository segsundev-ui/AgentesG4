"""Commercial price contract; no ERP writer or reusable approval."""
from decimal import Decimal, ROUND_DOWN, ROUND_HALF_UP

LISTS={'ML_CLASSICO':'MELI CLASSICO','ML_PREMIUM':'MELI PREMIUM'}


def preview(final_price, discount_pct, channel, calculation=None):
    final=Decimal(str(final_price));discount=Decimal(str(discount_pct))
    if not final.is_finite() or not discount.is_finite() or final<=0 or not 0<=discount<100:
        raise ValueError('Preço final positivo e desconto entre 0 e menos de 100% obrigatórios')
    if channel not in LISTS:
        raise ValueError('Canal não possui lista comercial autorizada')
    money=lambda v:float(v.quantize(Decimal('.01'),rounding=ROUND_HALF_UP))
    full = float((final/(1-discount/100)).quantize(Decimal('.01'), rounding=ROUND_DOWN))
    if (calculation and calculation.get('channel') == channel
            and calculation.get('calculated_price') == float(final)
            and calculation['parameters'].get('promotion_discount_pct', abs(calculation['parameters']['adjustment_pct'])) == float(discount)):
        full = calculation['commercial_list_price']
    return {'customer_price':money(final),'revenue_before_fees':money(final),
            'list_price':full,'discount_pct':float(discount),
            'price_list_name':LISTS[channel],'base_price':0.01,
            'approval_scope':'Preço cheio, lista exata, SKU, revisão e demais campos do plano',
            'erp_write':False,'execution_status':'not_implemented',
            'note':'Aprovar estratégia não executa ERP. Exigir plano revisado, aprovação exata, snapshot e auditoria por releitura da lista.'}
