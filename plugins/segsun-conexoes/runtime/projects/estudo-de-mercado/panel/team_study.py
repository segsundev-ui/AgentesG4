"""Propostas dos três agentes, importadas localmente e validadas pelo gestor.

Nenhuma escrita ERP. O snapshot de entrada torna uma proposta obsoleta se o
gestor alterar produto, custo, perfil ou se houver outro resultado.
"""
from __future__ import annotations
import argparse
import copy
import hashlib
import json
import secrets
from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP
import math
from pathlib import Path

from store import PanelError, PanelStore, _parse_iso, strict_dumps
from engine.pricing_strategy import evaluate_strategy
import calculate
from strategic_assessment import equivalent, validate_assessment

VERSION = 'team-study/v3'
DECISIONS = ('validar_estrategia', 'pedir_revisao', 'nao_avancar')


def fingerprint(item):
    value={'input':item['input'],'channel':item['channel']}
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,allow_nan=False).encode()).hexdigest()


def public_alignment(item, now):
    report=item.get('team_study')
    if not report:
        return None
    when=_parse_iso(report.get('observed_at'))
    version_current=report.get('schema')==VERSION
    current=(version_current and report.get('item_revision')==item['revision']
             and report.get('result_generation')==item.get('result_generation',0)
             and report.get('input_sha256')==fingerprint(item))
    fresh=bool(when and now-timedelta(hours=48)<=when<=now+timedelta(minutes=5))
    return {'current':current,'fresh':fresh,'stale':not current or not fresh,
            'calculation_version_mismatch':not version_current,'erp_write':False}


def _text(value,name,limit=4000):
    if not isinstance(value,str) or not value.strip() or len(value)>limit:
        raise PanelError(422,f'{name}: texto obrigatório de até {limit} caracteres')
    return value.strip()


def _current_price(payload, item, now):
    """Preço comercial declarado com fonte; nunca usa preço-base ERP provisório."""
    raw=payload.get('current_commercial_price')
    if raw is None:
        return None
    if not isinstance(raw,dict):
        raise PanelError(422,'Preço comercial atual exige preço, fonte, data, canal e confirmação')
    price=raw.get('price')
    when=_parse_iso(raw.get('observed_at'))
    if (type(price) not in (int,float) or not math.isfinite(price) or not .01<price<=1000000000
            or raw.get('confirmed') is not True or raw.get('channel')!=item['channel']
            or not when or not now-timedelta(hours=48)<=when<=now+timedelta(minutes=5)):
        raise PanelError(422,'Preço comercial atual não confirmado, vencido ou provisório; R$ 0,01 não é preço de venda')
    source=_text(raw.get('source'),'Fonte do preço comercial atual',500)
    return {'price':price,'source':source,'observed_at':raw['observed_at'],
            'channel':item['channel'],'confirmed':True}


def _finance(item, rates, desired, shipping, cfg, candidates):
    """Frete de tabela é apurado para CADA preço; unknown mantém limites.

    O retorno conserva o schema financeiro anterior e acrescenta shipping_mode,
    frete/basis por cenário e baseline_price. Piso e alvo de tabela são resolvidos
    novamente em sua própria faixa pelo motor D12, sem assumir frete fixo.
    """
    cost=item['input']['cost']+cfg.get('fixed_fee',0)
    finance=evaluate_strategy(cost,rates,shipping,candidates,desired)
    table=cfg['shipping_mode']=='table'
    weight=item['input'].get('weight_kg')
    source=item['input'].get('weight_source')
    confirmed_weight=(type(weight) in (int,float) and math.isfinite(weight) and weight>0
                      and isinstance(source,str) and bool(source.strip()))
    finance['baseline_price']=candidates[0]['price']
    finance['shipping_mode']='table_per_price' if table and confirmed_weight else 'unknown' if table else 'fixed_declared'
    if not table or not confirmed_weight:
        for row in finance['scenarios']:
            row['shipping']=shipping
            row['shipping_basis']='unknown' if shipping is None else 'fixed_declared'
        return finance
    row=calculate.pricing_engine._shipping_row(Decimal(str(weight)))
    scenarios=[]
    for candidate, previous in zip(candidates,finance['scenarios']):
        freight=float(calculate.pricing_engine.shipping_for_price(row,Decimal(str(candidate['price'])),cfg.get('free_shipping',True)))
        current=evaluate_strategy(cost,rates,freight,[candidate],desired)['scenarios'][0]
        current.update(price_change_vs_first=previous['price_change_vs_first'],
                       price_change_vs_first_pct=previous['price_change_vs_first_pct'],
                       shipping=freight,shipping_basis='table_per_price')
        scenarios.append(current)
    base=scenarios[0]['contribution_amount']
    for scenario in scenarios:
        gain=scenario['contribution_amount']
        scenario['contribution_change_vs_first']=(float((Decimal(str(gain))-Decimal(str(base))).quantize(Decimal('.01'),rounding=ROUND_HALF_UP))
                                                 if gain is not None and base is not None else None)
    finance['scenarios']=scenarios
    finance['shipping']=None  # Nenhum frete único representa todos os preços.
    finance['status']='ready' if all(r['shipping'] is not None for r in scenarios) else 'pending'
    finance['warnings']=[w for w in finance['warnings'] if 'Frete do vendedor desconhecido' not in w]
    finance['warnings'].append('Frete da planilha por faixa do próprio preço em cada cenário; vigência não autenticada.')
    for key,profit in [('break_even_price',0),('target_margin_price',desired)]:
        finance[key]=None
        if profit is not None:
            setting=copy.deepcopy(cfg);setting['rates_pct']=copy.deepcopy(rates)
            setting['rates_pct']['profit']=profit
            setting['adjustment_pct']=0
            # As taxas já são efetivas, inclusive despesas desativadas.
            setting['disabled_rates']=[]
            result=calculate.pricing_engine.evaluate_pricing(dict(item['input'],pricing=setting),item['channel'])
            finance[key]=result['calculated_price']
    # O piso da tabela também muda de faixa; não reutilizar o piso de um frete
    # fixo retirado do preço atual para anunciar espaço de desconto.
    def money(value):
        return float(value.quantize(Decimal('.01'),rounding=ROUND_HALF_UP))
    for scenario in scenarios:
        price=Decimal(str(scenario['price']))
        floor=finance['break_even_price']
        target=finance['target_margin_price']
        if floor is None:
            scenario.update(discount_room_to_break_even=None,discount_room_to_break_even_pct=None,
                            price_increase_to_break_even=None)
        else:
            gap=price-Decimal(str(floor))
            scenario.update(discount_room_to_break_even=money(max(gap,Decimal(0))),
                            discount_room_to_break_even_pct=money(max(gap,Decimal(0))/price*100),
                            price_increase_to_break_even=money(max(-gap,Decimal(0))))
        scenario['discount_room_to_desired_margin']=None if target is None else money(max(price-Decimal(str(target)),Decimal(0)))
        scenario['price_increase_to_desired_margin']=None if target is None else money(max(Decimal(str(target))-price,Decimal(0)))
    if finance['status']=='pending':
        finance['warnings'].append('Há preço fora da tabela; o frete e a contribuição desse cenário continuam pendentes.')
    return finance


def attach(st, payload, *, single_analyst=False):
    """Boundary CLI: não existe endpoint HTTP para incorporar achados dos agentes."""
    if not isinstance(payload,dict):
        raise PanelError(422,'Relatório inválido')
    def mutation(state):
        it=st._find_item(state,payload.get('id'))
        if not it:
            raise PanelError(404,'Produto não encontrado')
        if (payload.get('expected_revision')!=it['revision']
                or payload.get('expected_result_generation')!=it.get('result_generation',0)):
            raise PanelError(409,'O produto mudou durante o estudo; proposta não incorporada')
        observed=_parse_iso(payload.get('observed_at'))
        if not observed or not st.now()-timedelta(hours=48)<=observed<=st.now()+timedelta(minutes=5):
            raise PanelError(422,'Consulta precisa ser recente e ter fuso horário')
        assumptions=payload.get('assumptions')
        if not isinstance(assumptions,dict):
            raise PanelError(422,'Premissas obrigatórias')
        source=_text(assumptions.get('source'),'Fonte das premissas',500)
        profile=it['input'].get('pricing')
        rates=assumptions.get('rates_pct')
        desired=assumptions.get('desired_margin_pct')
        shipping=assumptions.get('shipping')
        cfg=copy.deepcopy(profile or calculate.pricing_engine.commercial_default_pricing(it['channel']))
        if profile:
            effective=calculate.pricing_engine.validate_pricing(profile)
            if rates!=effective['rates_pct'] or desired!=effective['rates_pct']['profit']:
                raise PanelError(422,'A proposta deve respeitar as taxas e lucro escolhidos pelo gestor')
            if effective['shipping_mode']=='manual' and shipping!=effective['manual_shipping']:
                raise PanelError(422,'Frete da proposta difere do frete informado pelo gestor')
        elif shipping is not None:
            cfg.update(shipping_mode='manual',manual_shipping=shipping,manual_shipping_source=source)
        cfg['rates_pct']=copy.deepcopy(rates)
        if cfg['shipping_mode']=='table' and shipping is not None:
            raise PanelError(422,'Perfil de tabela exige shipping=null; o frete será calculado na faixa de cada preço')
        offers=payload.get('offers',[])
        assessment=validate_assessment(payload.get('strategic_assessment'))
        if not isinstance(offers,list) or len(offers)>60:
            raise PanelError(422,'Lista de ofertas inválida')
        comparable=[]
        for offer in offers:
            if not isinstance(offer,dict):
                raise PanelError(422,'Oferta deve ser objeto')
            identity_ok=equivalent(offer,it['input'])
            valid,_=calculate.validate_offer(offer)
            when=_parse_iso(offer.get('observed_at'))
            if identity_ok and valid and calculate.is_strong_offer(offer) and when and st.now()-timedelta(hours=48)<=when<=st.now()+timedelta(minutes=5):
                if calculate._market_group(offer)=='mercado_livre':
                    comparable.append(offer)
        # Um voto por vendedor, usando a mediana de seus anúncios.
        stats=calculate._price_stats(comparable)
        verified_sellers=stats.get('distinct_sellers',0)
        # Reproduza D12 por faixas possíveis sem inventar um peso real.
        # Esta faixa é apenas aritmética; o estrategista pode recomendar não vender.
        calculation=None
        try:
            if cfg['shipping_mode']=='table' and it['input'].get('weight_kg') is None:
                values=[]
                for row in calculate.pricing_engine.SHIPPING_TABLE:
                    weight=float(row[0]) or 0.001
                    sim=calculate.pricing_engine.evaluate_pricing({'cost':it['input']['cost'],
                        'units_per_pack':it['input']['units_per_pack'],'weight_kg':weight,
                        'weight_source':'Hipótese de faixa da planilha; não é peso real','pricing':cfg},it['channel'])
                    if sim['calculated_price'] is not None:
                        values.append(sim['calculated_price'])
                if values:
                    calculation={'mode':'weight_scenarios','min':min(values),'max':max(values),
                                 'count':len(values),'note':'Hipóteses de peso da tabela original; peso real desconhecido'}
            else:
                sim=calculate.pricing_engine.evaluate_pricing(dict(it['input'],pricing=cfg),it['channel'])
                if sim['calculated_price'] is not None:
                    calculation={'mode':'configured','min':sim['calculated_price'],'max':sim['calculated_price'],
                                 'count':1,'note':'Cálculo D12 com parâmetros declarados'}
        except ValueError:
            calculation=None
        recommendation=payload.get('recommendation')
        if not isinstance(recommendation,dict):
            raise PanelError(422,'Proposta estratégica obrigatória')
        for field in ('action','headline','explanation'):
            _text(recommendation.get(field),field)
        commercial=_current_price(payload,it,st.now())
        suggested=recommendation.get('suggested_price')
        if suggested is not None and (type(suggested) not in (int,float) or not math.isfinite(suggested) or not 0<suggested<=1000000000):
            raise PanelError(422,'Preço sugerido exige número positivo finito ou null')
        action=recommendation['action'].strip().lower()
        increase={'increase','increase_price','aumentar','aumentar_preco'}
        decrease={'decrease','decrease_price','reduce','reduce_price','reduzir','reduzir_preco'}
        keep={'keep','keep_price','maintain','maintain_price','manter','manter_preco'}
        if action in increase|decrease|keep:
            if commercial is None or suggested is None:
                raise PanelError(422,'Aumentar, manter ou reduzir exige preço comercial atual confirmado e preço proposto; sem isso use preço de teste')
            difference=Decimal(str(suggested))-Decimal(str(commercial['price']))
            if (action in increase and difference<=0) or (action in decrease and difference>=0) or (action in keep and abs(difference)>=Decimal('.01')):
                raise PanelError(422,'Ação estratégica contradiz o preço comercial atual e o preço sugerido')
        # Todas as ofertas entram no mercado. A sensibilidade financeira é limitada
        # a 50 cenários incluindo preços internos, sem falhar com 60 ofertas.
        candidate_prices=[]
        if commercial:
            candidate_prices.append({'price':commercial['price'],'label':'Preço comercial atual confirmado'})
        market_candidates=sorted([{'price':o['price'],'label':str(o['seller'])[:150]} for o in comparable],key=lambda c:c['price'])
        if len(market_candidates)>46:
            market_candidates=[market_candidates[round(i*(len(market_candidates)-1)/45)] for i in range(46)]
        candidate_prices.extend(market_candidates)
        try:
            configured=calculate.pricing_engine.evaluate_pricing(dict(it['input'],pricing=cfg),it['channel'])
        except ValueError:
            configured={}
        for key,label in [('calculated_price','Cálculo D12, não proposta automática'),('adjusted_price','Ajuste do gestor, não proposta automática')]:
            if configured.get(key) is not None:
                candidate_prices.append({'price':configured[key],'label':label})
        if suggested is not None:
            candidate_prices.append({'price':suggested,'label':'Proposta do estrategista para validação'})
        if not candidate_prices:
            candidate_prices=[{'price':it['input']['cost'],'label':'Custo de compra como referência aritmética'}]
        try:
            finance=_finance(it,rates,desired,shipping,cfg,candidate_prices)
        except ValueError as exc:
            raise PanelError(422,str(exc))
        finance.update(baseline_basis='confirmed_commercial_price' if commercial else 'first_scenario_not_current_selling_price',
                       market_offers_analyzed=len(comparable),scenarios_limited=len(comparable)>46)
        team=payload.get('team')
        expected_count=1 if single_analyst else 3
        if not isinstance(team,list) or len(team)!=expected_count or len({r.get('role') for r in team if isinstance(r,dict)})!=expected_count:
            raise PanelError(422,'Pareceres obrigatórios para o modo de análise')
        if single_analyst and (team[0]['role']!='precificacao_estrategista' or payload.get('debate')):
            raise PanelError(422,'A análise individual exige somente o parecer de estratégia')
        for role in team:
            _text(role.get('role'),'Papel do agente',100)
            _text(role.get('finding'),'Conclusão do agente')
        debate=payload.get('debate',[])
        limitations=payload.get('limitations',[])
        if not isinstance(limitations,list) or len(limitations)>30:
            raise PanelError(422,'Limitações da pesquisa inválidas')
        for limitation in limitations:
            _text(limitation,'Limitação da pesquisa')
        if not isinstance(debate,list) or len(debate)>20:
            raise PanelError(422,'Debate inválido')
        for turn in debate:
            if not isinstance(turn,dict):
                raise PanelError(422,'Mensagem de debate inválida')
            for key in ('from','to','message'):
                _text(turn.get(key),key)
        prev=it.get('team_study')
        if prev:
            it['history'].append({'type':'team_study_replaced','at':st.now_iso(),'previous':prev})
        report={'schema':VERSION,'id':'team-'+secrets.token_hex(8),'item_revision':it['revision'],
                'result_generation':it.get('result_generation',0),'input_sha256':fingerprint(it),
                'observed_at':payload['observed_at'],'created_at':st.now_iso(),
                'assumptions':{'rates_pct':rates,'desired_margin_pct':desired,'shipping':shipping,'source':source,
                               'saved_manager_profile':bool(profile)},
                'market':{'corroborated':verified_sellers>=2,'distinct_sellers':verified_sellers,
                          'min':stats.get('min_price') if verified_sellers>=2 else None,
                          'max':stats.get('max_price') if verified_sellers>=2 else None,
                          'median':stats.get('median_price') if verified_sellers>=2 else None},
                'offers':copy.deepcopy(offers),'finance':finance,'spreadsheet_calculation':calculation,'recommendation':copy.deepcopy(recommendation),
                'current_commercial_price':commercial,
                'strategic_assessment':assessment,
                'limitations':copy.deepcopy(limitations),
                'team':copy.deepcopy(team),'debate':copy.deepcopy(debate),'erp':copy.deepcopy(payload.get('erp')),
                'manager_review':None,'status':'awaiting_manager','write_enabled':False,'approval_ready':False}
        it['team_study']=report
        it['history'].append({'type':'team_study','at':st.now_iso(),'team_study_id':report['id']})
        return {'id':it['id'],'team_study_id':report['id'],'status':report['status'],'erp_write':False},True
    value,rev=st._mutate(mutation)
    value['revision']=rev
    return value


def review(st,body):
    if not isinstance(body,dict):
        raise PanelError(422,'Decisão deve ser um objeto')
    def mutation(state):
        it=st._find_item(state,body.get('id'))
        if not it:
            raise PanelError(404,'Produto não encontrado')
        report=it.get('team_study')
        if (not report or body.get('team_study_id')!=report.get('id')
                or body.get('expected_revision')!=it['revision']
                or public_alignment(it,st.now())['stale']):
            raise PanelError(409,'O estudo mudou ou venceu; releia os resultados antes de validar')
        if body.get('decision') not in DECISIONS:
            raise PanelError(422,'Decisão inválida')
        comment=body.get('comment','')
        if not isinstance(comment,str) or len(comment)>2000:
            raise PanelError(422,'Comentário inválido')
        record={'decision':body['decision'],'comment':comment.strip(),'at':st.now_iso(),
                'team_study_id':report['id'],'erp_write':False}
        report['manager_review']=record
        report['status']='reviewed'
        it['history'].append({'type':'team_review','at':st.now_iso(),'review':record})
        return {'id':it['id'],'review':record,'erp_write':False},True
    out,rev=st._mutate(mutation)
    out['revision']=rev
    return out


if __name__=='__main__':
    parser=argparse.ArgumentParser(description='Incorporar estudo real dos três agentes, sem ERP')
    parser.add_argument('--data-dir')
    parser.add_argument('--input',required=True)
    args=parser.parse_args()
    data=json.loads(Path(args.input).read_text(encoding='utf-8'))
    print(strict_dumps(attach(PanelStore(data_dir=args.data_dir),data),indent=2))
