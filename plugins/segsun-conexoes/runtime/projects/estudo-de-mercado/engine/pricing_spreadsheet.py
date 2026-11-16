# -*- coding: utf-8 -*-
"""Simulação comercial SegSun. Origem e limites em docs/CALCULOS.md."""
from decimal import Decimal, localcontext, ROUND_DOWN, ROUND_HALF_UP
import math
import re
import unicodedata

VERSION = 'spreadsheet-finalizada/v2-commercial'
PROFILE = 'spreadsheet-d12/v1'
SOURCE_SHA256 = 'd07be6507d5dd2e92899f81e5395db253122045e6ebe747c441223fca6e8e363'
EXTRACTION_SHA256 = '3c0767295931ad7725b562ed9571f309ef3cfba7628ee85042f673d4228b5a5b'
TABLE_SOURCE = 'Tabela de simulação versionada neste motor; veja docs/CALCULOS.md'
RATE_KEYS = ('commission', 'taxes', 'profit', 'ads', 'affiliates', 'packaging')
CHANNELS = ('ML_CLASSICO', 'ML_PREMIUM')
# First column identifies weight bands in kg (legacy lower-limit encoding).
SHIPPING_TABLE = tuple(tuple(Decimal(s) for s in row.split()) for row in (
    '0 5.65 6.85 8.15 12.95 14.95 16.95 19.05 21.65',
    '0.301 5.95 6.95 8.25 13.85 16.15 18.15 20.45 23.25',
    '0.501 6.05 7.15 8.45 14.45 16.85 19.05 21.35 24.45',
    '1.001 6.15 7.35 8.65 14.75 17.15 19.45 21.75 25.45',
    '1.501 6.25 7.45 8.75 15.05 17.65 19.85 22.25 25.55',
    '2.001 6.35 8.65 9.15 16.45 19.15 21.65 24.35 27.05',
    '3.001 6.45 8.75 9.75 17.85 20.75 23.35 26.35 29.25',
    '4.001 6.55 8.85 10.25 19.75 22.85 26.05 29.25 32.45',
    '5.001 6.65 8.95 10.35 25.95 29.15 33.35 36.45 40.85',
    '6.001 6.75 9.05 10.45 27.55 31.65 36.75 40.85 45.25',
    '7.001 6.85 9.25 10.55 29.45 34.35 39.25 44.15 49.35',
    '8.001 6.95 9.35 10.65 30.25 35.25 40.35 45.35 50.75',
    '9.001 7.05 9.45 10.85 38.25 45.05 51.95 58.75 65.85',
    '10.001 7.05 9.65 11.05 41.65 48.55 55.45 62.35 69.35',
    '11.001 7.15 10.05 11.45 42.55 49.75 56.85 63.85 70.95',
    '13.001 7.25 10.25 11.65 45.55 52.95 60.55 68.15 75.65',
    '15.001 7.35 10.45 11.85 48.95 56.55 64.05 71.35 79.35',
    '17.001 7.45 10.65 12.05 55.15 64.35 73.55 82.75 91.95',
    '20.001 7.65 11.05 12.25 64.55 75.75 85.45 96.25 106.85',
    '25.001 7.75 11.25 12.45 66.45 76.05 86.25 97.15 107.85',
    '30.001 7.85 11.45 12.65 68.35 79.65 89.75 100.05 107.95',
    '40.001 7.95 11.65 12.85 70.95 81.85 92.85 103.45 111.65',
    '50.001 8.05 11.85 13.05 75.55 87.25 99.05 110.25 119.05',
    '60.001 8.15 12.05 13.25 80.95 93.75 105.95 118.05 127.45',
    '70.001 8.25 12.25 13.45 84.65 97.95 110.75 123.35 133.15',
    '80.001 8.35 12.45 13.65 94.05 108.35 122.95 136.95 147.85',
    '90.001 8.45 12.65 13.85 107.45 124.85 140.45 156.45 168.85',
    '100.001 8.55 12.85 14.05 120.15 138.95 156.95 174.85 188.85',
    '125.001 8.65 12.85 14.25 127.45 147.05 166.55 185.55 200.35',
    '150.001 8.75 12.85 14.45 167.05 193.35 218.45 243.45 262.85',
))
PRICE_STARTS = tuple(Decimal(s) for s in ('0','19','49','79','100','120','150','200'))


def _number(value, name):
    if type(value) not in (int, float):
        raise ValueError(f'{name}: exige número JSON finito, sem booleanos ou unidade textual')
    if type(value) is float and not math.isfinite(value):
        raise ValueError(f'{name}: exige número finito')
    try:
        return Decimal(str(value))
    except (ValueError, ArithmeticError):
        raise ValueError(f'{name}: número inválido') from None


def _text(value, name, required=False):
    if type(value) is not str or len(value) > 300:
        raise ValueError(f'{name}: exige texto de até 300 caracteres')
    if any(unicodedata.category(c).startswith('C') for c in value):
        raise ValueError(f'{name}: caracteres de controle não permitidos')
    # Evita devolver credenciais em proveniência pública; nunca ecoa o conteúdo.
    if re.search(r'(?i)(?:password|senha|secret|segredo|token|authorization|api[_ -]?key|chave[_ -]?api)\s*[:=]|\bbearer\s+\S+|https?://[^\s/]+@|\b(?:sk-[A-Za-z0-9_-]{12,}|AKIA[A-Z0-9]{16})\b', value):
        raise ValueError(f'{name}: credenciais/segredos não permitidos')
    value = value.strip()
    if required and not value:
        raise ValueError(f'{name}: fonte não vazia obrigatória')
    return value


def validate_pricing(raw):
    """Valida JSON nativo e devolve cópia normalizada; None não importa defaults.

    Taxa desativada ainda deve ser explícita e válida no input; na cópia passa
    a zero explícito. Nenhum argumento ou global é modificado.
    """
    if raw is None:
        return None
    allowed = {'profile','rates_pct','disabled_rates','adjustment_pct','shipping_mode',
               'manual_shipping','manual_shipping_source','parameter_source','free_shipping','fixed_fee','promotion_discount_pct'}
    if type(raw) is not dict or any(type(k) is not str or k not in allowed for k in raw):
        raise ValueError('pricing: objeto JSON com campos do perfil D12 obrigatório')
    if type(raw.get('profile')) is not str or raw.get('profile') != PROFILE:
        raise ValueError('pricing.profile inválido: exige spreadsheet-d12/v1')
    rates = raw.get('rates_pct')
    if type(rates) is not dict or any(type(k) is not str for k in rates) or set(rates) != set(RATE_KEYS):
        raise ValueError('pricing.rates_pct: todas as seis taxas explícitas são obrigatórias')
    disabled = raw.get('disabled_rates', [])
    if (type(disabled) is not list or any(type(k) is not str or k not in RATE_KEYS for k in disabled)
            or len(set(disabled)) != len(disabled)):
        raise ValueError('pricing.disabled_rates: lista única de chaves de taxas permitidas')
    normalized = {}
    for key in RATE_KEYS:
        value = _number(rates[key], f'pricing.rates_pct.{key}')
        if not 0 <= value < 100:
            raise ValueError(f'pricing.rates_pct.{key}: exige 0 <= taxa < 100 pontos percentuais')
        normalized[key] = 0 if key in disabled else rates[key]
    with localcontext() as ctx:
        ctx.prec = 60
        if sum((_number(v, 'taxa') for v in normalized.values()), Decimal(0)) >= 100:
            raise ValueError('pricing: soma das taxas ativas deve ser menor que 100%')
    adjustment = _number(raw.get('adjustment_pct'), 'pricing.adjustment_pct')
    if not -100 < adjustment <= 1000:
        raise ValueError('pricing.adjustment_pct: exige > -100 e <= 1000')
    if 'promotion_discount_pct' in raw:
        discount = _number(raw['promotion_discount_pct'], 'pricing.promotion_discount_pct')
        if not 0 <= discount < 100 or adjustment != 0:
            raise ValueError('Desconto comercial exige 0 <= percentual < 100 e adjustment_pct = 0')
    mode = raw.get('shipping_mode')
    if mode not in ('table','manual') or type(mode) is not str:
        raise ValueError('pricing.shipping_mode: exige table ou manual')
    shipping = raw.get('manual_shipping')
    if shipping is not None and not 0 <= _number(shipping, 'pricing.manual_shipping') <= 1000000:
        raise ValueError('pricing.manual_shipping: exige 0 <= valor <= 1000000')
    if mode == 'manual' and shipping is None:
        raise ValueError('pricing.manual_shipping obrigatório no modo manual')
    manual_source = _text(raw.get('manual_shipping_source', ''), 'pricing.manual_shipping_source', mode == 'manual')
    parameter_source = _text(raw.get('parameter_source', ''), 'pricing.parameter_source')
    free_shipping = raw.get('free_shipping', True)
    fixed_fee = raw.get('fixed_fee', 0)
    if type(free_shipping) is not bool or _number(fixed_fee, 'taxa fixa') < 0:
        raise ValueError('Frete grátis deve ser sim ou não e a taxa fixa deve ser não negativa.')
    result = {'profile': PROFILE, 'rates_pct': normalized, 'disabled_rates': list(disabled),
            'adjustment_pct': raw['adjustment_pct'], 'shipping_mode': mode,
            'manual_shipping': shipping, 'manual_shipping_source': manual_source,
            'parameter_source': parameter_source}
    # Keep the normalized representation of older saved profiles stable.
    for key, value in (('free_shipping', free_shipping), ('fixed_fee', fixed_fee)):
        if key in raw:
            result[key] = value
    if 'promotion_discount_pct' in raw:
        result['promotion_discount_pct'] = raw['promotion_discount_pct']
    return result


def default_pricing(channel):
    if channel not in CHANNELS:
        raise ValueError('Canal inválido para perfil D12')
    return {'profile': PROFILE, 'rates_pct': dict(zip(RATE_KEYS, (17 if channel == 'ML_PREMIUM' else 12, 8, 5, 5, 3, 2))),
            'disabled_rates': [], 'adjustment_pct': -11, 'shipping_mode': 'table',
            'manual_shipping': None, 'manual_shipping_source': '',
            'parameter_source': 'Planilha anexada — parâmetros de simulação, vigência não autenticada'}


def commercial_default_pricing(channel):
    config = default_pricing(channel)
    config.update(adjustment_pct=0, promotion_discount_pct=40,
                  parameter_source='Perfil comercial SegSun: desconto previsto 40%, editável; tarifas de simulação')
    return config


def promotion_discount(config):
    # Legado mantido para leitura histórica; novos cálculos usam campo próprio.
    return config.get('promotion_discount_pct', abs(config['adjustment_pct']))


def _shipping_row(weight):
    return next(row[1:] for row in reversed(SHIPPING_TABLE) if not row[0] or weight > row[0] - Decimal('.001'))


def shipping_for_price(row, price, free_shipping=True):
    if price < 19:
        return min(price / 2, row[0])
    if free_shipping and price < 79:
        return row[3]
    return next(freight for lower, freight in reversed(tuple(zip(PRICE_STARTS, row))) if price >= lower)


def _display(value):
    # Excel display treats negligible binary residue around half cents as noise.
    displayed = float(round(value, 10).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP))
    if not math.isfinite(displayed):
        raise ValueError('Resultado numérico fora dos limites de exibição JSON finita')
    return displayed


def evaluate_pricing(item, channel):
    """Cálculo independente por unidade comercial; erro de configuração = ValueError.

    Falta de evidência de peso/fonte ou inexistência de faixa = pending, sem preço.
    Margem simula o frete da faixa do preço ajustado (não a faixa antiga).
    """
    if type(item) is not dict:
        raise ValueError('item: exige objeto JSON')
    if channel not in CHANNELS:
        raise ValueError('Canal inválido para perfil D12')
    config = validate_pricing(item.get('pricing'))
    cost = _number(item.get('cost'), 'cost')
    if cost <= 0:
        raise ValueError('cost: exige valor positivo por unidade comercial')
    units = item.get('units_per_pack', 1)
    if type(units) is not int or units <= 0:
        raise ValueError('units_per_pack: exige inteiro positivo; custo não é dividido pelo kit')
    result = {'version': VERSION, 'profile': config['profile'] if config else None,
              'status': 'not_configured' if config is None else 'pending', 'channel': channel,
              'cost': item['cost'], 'calculated_price': None, 'adjusted_price': None,
              'base_price': None, 'shipping_used': None, 'margin_after_adjustment_pct': None,
              'adjusted_shipping_used': None, 'contribution_after_adjustment': None,
              'break_even_price': None, 'variable_expenses_amount': None,
              'desired_margin_pct': config['rates_pct']['profit'] if config else None,
              'parameters': config, 'missing': [], 'warnings': [],
              'basis': 'frete_manual' if config and config['shipping_mode'] == 'manual' else
                       ('adaptacao_premium' if channel == 'ML_PREMIUM' else 'planilha_d12'),
              'recommended_price': None, 'economics_validated': False,
              'approval_ready': False, 'write_enabled': False}
    if config is None:
        result['missing'].append('Perfil de cálculo ainda não configurado; importar parâmetros exige ação do usuário.')
        return result
    warnings = result['warnings']
    warnings.append('Parâmetros de simulação da planilha finalizada; vigência de tarifas não autenticada.')
    manual = config['shipping_mode'] == 'manual'
    row = None
    if manual:
        warnings.append('Adaptação com frete manual informado e fonte declarada; dispensa peso.')
    else:
        weight = item.get('weight_kg')
        if weight is None:
            result['missing'].append('Peso do item (weight_kg) ausente; não inferir do estudo.')
        else:
            weight = _number(weight, 'weight_kg')
            if weight <= 0:
                raise ValueError('weight_kg: exige valor positivo')
            row = _shipping_row(weight)
        source = item.get('weight_source')
        if source is None or source == '' or (type(source) is str and not source.strip()):
            result['missing'].append('Fonte do peso do item (weight_source) ausente.')
        else:
            _text(source, 'weight_source', True)
        if result['missing']:
            warnings.append('Cálculo pendente: peso e fonte são necessários para a tabela de frete.')
            return result
    with localcontext() as ctx:
        # Precisão isolada; preserva também contextos Decimal do chamador.
        ctx.prec = max(60, len(cost.as_tuple().digits) + 40)
        rates = {k: _number(v, 'taxa') / 100 for k, v in config['rates_pct'].items()}
        denominator = 1 - sum(rates.values(), Decimal(0))
        total_cost = cost + _number(config.get('fixed_fee', 0), 'taxa fixa')
        free_shipping = config.get('free_shipping', True)
        if manual:
            shipping = _number(config['manual_shipping'], 'frete manual')
            price = (total_cost + shipping) / denominator
        else:
            # XLSX columns V–Z, then P and R: estimate freight three times.
            price = total_cost / denominator
            for _ in range(3):
                shipping = shipping_for_price(row, price, free_shipping)
                price = (total_cost + shipping) / denominator
        adjusted = price * (1 + _number(config['adjustment_pct'], 'ajuste') / 100)
        adjusted_shipping = shipping if manual or adjusted == price else shipping_for_price(row, adjusted, free_shipping)
        if adjusted_shipping != shipping:
            warnings.append('Ajuste do gestor mudou o frete; margem revalidada para o preço ajustado.')
        discount = _number(promotion_discount(config), 'desconto') / 100
        list_price = float((price / (1 - discount)).quantize(Decimal('.01'), rounding=ROUND_DOWN)) if discount < 1 else None
        expenses = sum((v for k, v in rates.items() if k != 'profit'), Decimal(0))
        result.update(calculated_price=_display(price), adjusted_price=_display(adjusted),
                      base_price=_display(price / Decimal('0.6')), commercial_list_price=list_price,
                      calculated_gain=_display(price * rates['profit']), calculated_margin_pct=_display(rates['profit'] * 100),
                      calculated_break_even=_display((total_cost + shipping) / (1 - expenses)),
                      shipping_used=_display(shipping), status='ready')
        if adjusted_shipping is not None:
            expenses = sum((v for k, v in rates.items() if k != 'profit'), Decimal(0))
            margin = (adjusted * (1 - expenses) - total_cost - adjusted_shipping) / adjusted * 100
            result['adjusted_shipping_used'] = _display(adjusted_shipping)
            result['contribution_after_adjustment'] = _display(adjusted * (1 - expenses) - total_cost - adjusted_shipping)
            result['break_even_price'] = _display((total_cost + adjusted_shipping) / (1 - expenses))
            result['variable_expenses_amount'] = _display(adjusted * expenses)
            result['margin_after_adjustment_pct'] = _display(margin)
            if margin < 0:
                warnings.append('Margem após ajuste negativa nesta simulação.')
            if margin < rates['profit'] * 100:
                warnings.append('Margem após ajuste abaixo da margem desejada configurada.')
        if config['adjustment_pct'] != 0:
            warnings.append('Preço ajustado é simulação do gestor, não preço recomendado.')
    return result
