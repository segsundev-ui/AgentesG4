"""Bounded strategic findings; evidence and hypotheses remain distinguishable."""
from store import PanelError


def _text(value, field, limit=1200):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise PanelError(422, field + ': informe texto objetivo dentro do limite')
    return value.strip()


def _texts(value, field, count=6):
    if not isinstance(value, list) or len(value) > count:
        raise PanelError(422, field + ': lista inválida ou extensa demais')
    return [_text(x, field) for x in value]


def equivalent(offer, target=None):
    """Only explicitly reviewed identity can compose a new baseline."""
    if target is not None:
        quantity=offer.get('units_per_pack')
        if type(quantity) is not int or quantity != target.get('units_per_pack',1):
            return False
    eq = offer.get('equivalence')
    if eq is None:
        return False
    if not isinstance(eq, dict) or eq.get('classification') not in ('exact', 'similar', 'unverified'):
        raise PanelError(422, 'Classificação de equivalência inválida')
    _text(eq.get('reason'), 'Justificativa de equivalência')
    differences = _texts(eq.get('differences'), 'Diferenças de produto', 12)
    if eq['classification'] == 'exact' and differences:
        raise PanelError(422, 'Produto exato não pode ter diferenças materiais não resolvidas')
    return (eq['classification'] == 'exact' and not differences
            and offer.get('identity_match') not in ('similar', 'unverified')
            and offer.get('baseline_eligible') is not False
            and not offer.get('differences'))


def validate_assessment(raw):
    if raw is None:
        return None  # Historical reports retain their existing format.
    if not isinstance(raw, dict):
        raise PanelError(422, 'Avaliação estratégica deve ser objeto')
    absence = raw.get('absence_interpretation')
    if absence not in ('not_assessed', 'inconclusive', 'possible_gap', 'possible_low_demand'):
        raise PanelError(422, 'Ausência de concorrentes exige interpretação cautelosa')
    opportunities = raw.get('opportunities')
    if not isinstance(opportunities, list) or len(opportunities) > 4:
        raise PanelError(422, 'Apresente até quatro oportunidades prioritárias')
    result = {key: _texts(raw.get(key), key) for key in ('facts', 'inferences', 'missing_data')}
    result.update(summary=_text(raw.get('summary'), 'Síntese estratégica', 600),
                  absence_interpretation=absence, opportunities=[])
    for row in opportunities:
        if not isinstance(row, dict) or row.get('kind') not in ('margin', 'kit', 'positioning', 'cost'):
            raise PanelError(422, 'Tipo de oportunidade inválido')
        evidence = _texts(row.get('evidence'), 'Evidências da oportunidade')
        risks = _texts(row.get('risks'), 'Riscos da oportunidade')
        if not evidence or not risks:
            raise PanelError(422, 'Oportunidade exige evidência e risco explícitos')
        result['opportunities'].append(dict(kind=row['kind'],
            hypothesis=_text(row.get('hypothesis'), 'Hipótese de oportunidade'),
            evidence=evidence, risks=risks,
            next_test=_text(row.get('next_test'), 'Próximo teste da oportunidade')))
    return result
