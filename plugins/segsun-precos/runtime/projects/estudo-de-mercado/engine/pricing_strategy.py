"""Contribuição e sensibilidade de preços; nenhum dado, tarifa ou oferta é inferido.

O frete desta API é fixo e declarado para todos os preços. Quem usar tabela por
faixa deve reavaliar cada preço com o frete correspondente antes da comparação.
Lucro desejado é alvo, nunca uma despesa. Resultados são simulações para revisão.
"""
from decimal import Decimal, ROUND_HALF_UP, localcontext
import math

VERSION = 'pricing-strategy/v1'
EXPENSE_KEYS = ('commission', 'taxes', 'ads', 'affiliates', 'packaging')
MAX_AMOUNT = Decimal('1000000000')


def _number(value, name, *, allow_zero=True):
    if type(value) not in (int, float) or (type(value) is float and not math.isfinite(value)):
        raise ValueError(f'{name}: exige número JSON finito')
    number = Decimal(str(value))
    if number < 0 or (not allow_zero and number == 0) or number > MAX_AMOUNT:
        raise ValueError(f'{name}: valor fora dos limites')
    return number


def _pct(value, name):
    number = _number(value, name)
    if number >= 100:
        raise ValueError(f'{name}: exige de 0 a menos de 100 pontos percentuais')
    return number


def _display(number):
    if number is None:
        return None
    value = float(number.quantize(Decimal('.01'), rounding=ROUND_HALF_UP))
    if not math.isfinite(value):
        raise ValueError('Resultado fora do limite JSON finito')
    return 0.0 if value == 0 else value


def evaluate_strategy(cost, rates_pct, shipping, candidate_prices, desired_margin_pct):
    """Retorna contribuição, equilíbrio e variações, sem efeito colateral.

    ``rates_pct`` exige as cinco despesas em pontos percentuais; ``profit``
    opcional é validado e excluído das despesas. O alvo efetivo é sempre o
    argumento ``desired_margin_pct``, que pode ser None quando desconhecido.
    ``shipping=None`` mantém margem exata pendente; não assume frete grátis.
    Limites antes do frete ainda permitem provar perda quando o melhor caso
    matemático não cobre o custo, assumindo apenas frete não negativo.
    Candidatos: lista de números ou objetos ``{price, label}``; o primeiro é a
    base dos deltas. Os rótulos identificam cenários, não autenticam mercado.
    """
    amount = _number(cost, 'cost', allow_zero=False)
    if type(rates_pct) is not dict or set(rates_pct) not in (set(EXPENSE_KEYS), set(EXPENSE_KEYS) | {'profit'}):
        raise ValueError('rates_pct: informe todas as cinco despesas explícitas; profit é opcional')
    rates = {key: _pct(rates_pct[key], f'rates_pct.{key}') for key in EXPENSE_KEYS}
    if 'profit' in rates_pct:
        _pct(rates_pct['profit'], 'rates_pct.profit')
    freight = None if shipping is None else _number(shipping, 'shipping')
    target = None if desired_margin_pct is None else _pct(desired_margin_pct, 'desired_margin_pct')
    if type(candidate_prices) is not list or not candidate_prices or len(candidate_prices) > 50:
        raise ValueError('candidate_prices: exige lista não vazia de até 50 cenários')
    candidates = []
    for i, raw in enumerate(candidate_prices):
        label = f'Cenário {i + 1}'
        if type(raw) is dict:
            if set(raw) - {'price', 'label'} or 'price' not in raw:
                raise ValueError('Cenário aceita somente price e label')
            label = raw.get('label', label)
            if type(label) is not str or not label.strip() or len(label) > 150 or any(ord(c) < 32 for c in label):
                raise ValueError('label: informe texto simples de 1 a 150 caracteres')
            label = label.strip()
            raw = raw['price']
        candidates.append((_number(raw, f'candidate_prices[{i}].price', allow_zero=False), label))

    with localcontext() as ctx:
        ctx.prec = 60
        expense_pct = sum(rates.values(), Decimal(0))
        if expense_pct >= 100:
            raise ValueError('Soma das despesas deve ser menor que 100%')
        expense_fraction = expense_pct / 100
        remaining = 1 - expense_fraction
        target_fraction = None if target is None else target / 100
        fixed = None if freight is None else amount + freight
        break_even = None if fixed is None else fixed / remaining
        target_possible = target is not None and remaining > target_fraction
        target_price = fixed / (remaining - target_fraction) if fixed is not None and target_possible else None
        baseline = candidates[0][0]
        baseline_contribution = None if fixed is None else baseline * remaining - fixed
        warnings = ['Simulação de contribuição: despesas e frete declarados, sem autenticação de tarifas ou aprovação comercial.']
        if freight is None:
            warnings.append('Frete do vendedor desconhecido; valores exatos permanecem pendentes. Limites antes do frete não significam frete grátis.')
        else:
            warnings.append('Frete fixo para todos os cenários; mudanças de faixa de frete exigem nova avaliação.')
        if target is None:
            warnings.append('Margem desejada não informada; preço alvo e custo máximo para a meta permanecem pendentes.')
        elif not target_possible:
            warnings.append('Despesas e margem desejada somam 100% ou mais; não existe preço positivo que alcance a meta.')
        scenarios = []
        for price, label in candidates:
            expenses = price * expense_fraction
            contribution = None if fixed is None else price - expenses - fixed
            margin = None if contribution is None else contribution / price * 100
            headroom = None if break_even is None else price - break_even
            max_cost = None if freight is None or target is None else price * (remaining - target_fraction) - freight
            contribution_ceiling = price * remaining - amount
            max_shipping_for_target = None if target is None else price * (remaining - target_fraction) - amount
            scenario_status = (('definite_loss_before_shipping' if contribution_ceiling < 0 else 'pending') if contribution is None else 'loss' if contribution < 0 else
                               'break_even' if contribution == 0 else 'positive_contribution')
            scenarios.append({
                'label': label, 'price': _display(price),
                'variable_expenses': _display(expenses),
                'expense_breakdown': {key: _display(price * rate / 100) for key, rate in rates.items()},
                'contribution_amount': _display(contribution), 'contribution_margin_pct': _display(margin),
                'status': scenario_status,
                'meets_desired_margin': None if margin is None or target is None else margin >= target,
                'price_change_vs_first': _display(price - baseline),
                'price_change_vs_first_pct': _display((price / baseline - 1) * 100),
                'contribution_change_vs_first': None if contribution is None else _display(contribution - baseline_contribution),
                'discount_room_to_break_even': None if headroom is None else _display(max(headroom, Decimal(0))),
                'discount_room_to_break_even_pct': None if headroom is None else _display(max(headroom, Decimal(0)) / price * 100),
                'price_increase_to_break_even': None if headroom is None else _display(max(-headroom, Decimal(0))),
                'max_purchase_cost_for_desired_margin': _display(max_cost),
                'nonnegative_purchase_cost_feasible': None if max_cost is None else max_cost >= 0,
                'bounds_before_shipping': {
                    'contribution_upper_bound': _display(contribution_ceiling),
                    'margin_upper_bound_pct': _display(contribution_ceiling / price * 100),
                    'cannot_cover_cost_even_before_shipping': contribution_ceiling < 0,
                    'max_shipping_for_break_even': _display(contribution_ceiling),
                    'max_shipping_for_desired_margin': _display(max_shipping_for_target),
                    'max_purchase_cost_for_desired_margin_upper_bound': None if target is None else _display(price * (remaining - target_fraction)),
                },
            })
        return {
            'version': VERSION, 'status': 'pending' if freight is None else 'ready',
            'cost': _display(amount), 'shipping': _display(freight),
            'expense_total_pct': _display(expense_pct), 'desired_margin_pct': _display(target),
            'break_even_price': _display(break_even), 'target_margin_price': _display(target_price),
            'target_margin_possible': None if target is None else target_possible,
            'bounds_before_shipping': {
                'basis': 'Limites matemáticos para frete não negativo; frete real continua desconhecido quando shipping=null.',
                'break_even_price_lower_bound': _display(amount / remaining),
                'target_margin_price_lower_bound': _display(amount / (remaining - target_fraction)) if target_possible else None,
            },
            'scenarios': scenarios, 'warnings': warnings,
            'recommended_price': None, 'economics_validated': False,
            'approval_ready': False, 'write_enabled': False,
        }
