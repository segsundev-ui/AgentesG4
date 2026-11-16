# -*- coding: utf-8 -*-
"""
Motor de Precificação — réplica exata da planilha base (Mercado Livre / Shopee).
Fonte: 'planilha base calculo mercado livre.xlsx' (7 abas, decodificada).

Lógica replicada:
- ML Clássico: preco_promo = (custo + frete_peso) / C9, onde C9 = 1 - soma dos custos variáveis
  válidos na faixa de preço do PRÓPRIO resultado (iterativo, resolvido por faixas).
  A planilha resolve isso com 8 colunas paralelas + validação de faixa + MAX.
- ML Premium: mesmo custo variável com comissão 0.17; preço promocional com desconto 11%.
- Shopee V2: comissão por faixa de preço (20% até 79,99; 14% acima) + taxa fixa +
  subsídio frete (negativo = subsídio) + campanha destaque 3,5%.
- Frete: tabela 'frete verde' por peso x faixa de preço do produto.
"""

# ---- Constantes extraídas da planilha (aba CÁLCULO) ----
PESO_LIMITES = [0, 0.301, 0.501, 1.001, 1.501, 2.001, 3.001, 4.001, 5.001,
                6.001, 7.001, 8.001, 9.001, 10.001, 11.001, 13.001, 15.001]

# frete verde: linhas = faixas de peso, colunas = faixas de preço do produto
FAIXAS_PRECO_FRETE = [18.99, 48.99, 78.99, 99.99, 119.99, 149.99, 199.99, 99999]
FRETE_VERDE = {  # faixa_peso_index -> [8 valores por faixa de preço]
    0:      [5.65, 6.85, 8.15, 12.95, 14.95, 16.95, 19.05, 21.65],
    0.301:  [5.95, 6.95, 8.25, 13.85, 16.15, 18.15, 20.45, 23.25],
    0.501:  [6.05, 7.15, 8.45, 14.45, 16.85, 19.05, 21.35, 24.45],
    1.001:  [6.15, 7.35, 8.65, 14.75, 17.15, 19.45, 21.75, 25.45],
    1.501:  [6.25, 7.45, 8.75, 15.05, 17.65, 19.85, 22.25, 25.55],
    2.001:  [6.35, 8.65, 9.15, 16.45, 19.15, 21.65, 24.35, 27.05],
    3.001:  [6.45, 8.75, 9.75, 17.85, 20.75, 23.35, 26.35, 29.25],
    4.001:  [6.55, 8.85, 10.25, 19.75, 22.85, 26.05, 29.25, 32.45],
    5.001:  [6.65, 8.95, 10.35, 25.95, 29.15, 33.35, 36.45, 40.85],
    6.001:  [6.75, 9.05, 10.45, 27.55, 31.65, 36.75, 40.85, 45.25],
    7.001:  [6.85, 9.25, 10.55, 29.45, 34.35, 39.25, 44.15, 49.35],
    8.001:  [6.95, 9.35, 10.65, 30.25, 35.25, 40.35, 45.35, 50.75],
    9.001:  [7.05, 9.45, 10.85, 38.25, 45.05, 51.95, 58.75, 65.85],
    10.001: [7.05, 9.65, 11.05, 41.65, 48.55, 55.45, 62.35, 69.35],
    11.001: [7.15, 10.05, 11.45, 42.55, 49.75, 56.85, 63.85, 70.95],
    13.001: [7.25, 10.25, 11.65, 45.55, 52.95, 60.55, 68.15, 75.65],
    15.001: [7.35, 10.45, 11.85, 48.95, 56.55, 64.05, 71.35, 79.35],
}
# 'Frete gratis 79,00' não é usado no fluxo clássico (coluna D do frete verde cobre até 78,99)

# Custos variáveis ML Clássico (CÁLCULO!D9:I9)
ML_CLASSICO_VARS = dict(anuncio=0.12, imposto=0.08, lucro=0.05, acos=0.05, afiliados=0.03, embalagem=0.02)
# ML Premium (CÁLCULO!D18:I18) + desconto promo 11%
ML_PREMIUM_VARS = dict(anuncio=0.17, imposto=0.08, lucro=0.05, acos=0.05, afiliados=0.03, embalagem=0.02)
ML_PREMIUM_DESCONTO = 0.11
# Shopee (CÁLCULO!E26:I26 + campanha destaque 3,5%)
SHOPEE_VARS = dict(anuncio=None, imposto=0.08, lucro=0.05, acos=0.05, afiliados=0.03, embalagem=0.02)
SHOPEE_CAMPANHA_DESTAQUE = 0.035
# Shopee comissão/taxa fixa/subsídio frete/PIX por faixa de preço
SHOPEE_FAIXAS = [79.99, 99.99, 199.99, 499.99, 99999]
SHOPEE_COMISSAO = [0.20, 0.14, 0.14, 0.14, 0.14]
SHOPEE_TAXA_FIXA = [4.50, 16.00, 20.00, 26.00, 26.00]
SHOPEE_SUBSIDIO_FRETE = [20.00, 30.00, 30.00, 40.00, 40.00]
SHOPEE_SUBSIDIO_PIX = [0.00, 0.05, 0.05, 0.05, 0.08]
# Shopee: se produto <= 79,00 reais: frete grátis assumido (subsidio frete cobre); tratado via MAX(0,-subsidio)


def _faixa_peso_index(peso_kg: float) -> int:
    """Índice da linha da tabela frete verde para o peso (VLOOKUP TRUE)."""
    idx = 0
    for i, lim in enumerate(PESO_LIMITES):
        if peso_kg >= lim:
            idx = i
    return idx


def frete_por_peso(peso_kg: float, faixa_preco_index: int) -> float:
    return FRETE_VERDE[PESO_LIMITES[_faixa_peso_index(peso_kg)]][faixa_preco_index]


def _soma_vars_ml(v: dict) -> float:
    return sum(x for x in v.values() if x is not None)


def _preco_ml(custo: float, peso_kg: float, vars_: dict, desconto_promo: float = 0.0) -> dict:
    """
    Replicação das colunas E..L + validação M..T + D da planilha.
    Para cada faixa de preço j: candidato_j = (custo + frete_j) / (1 - soma_vars),
    válido se cai dentro da própria faixa j; preço = MAX válidos / 0.6 (B12=0.4 => 1-0.4=0.6).
    Espera: D11 = C7/(1-C9) e C11 = D11/0.6 => B12=0.4, divisor 0.6.
    """
    soma_vars = _soma_vars_ml(vars_)
    candidatos = []
    for j, limite in enumerate(FAIXAS_PRECO_FRETE):
        bruto = (custo + frete_por_peso(peso_kg, j)) / (1 - soma_vars)
        inferior = FAIXAS_PRECO_FRETE[j - 1] if j > 0 else 0.0
        if bruto <= limite and (j == 0 or bruto > inferior):
            candidatos.append(bruto)
    if not candidatos:
        return {"preco_promocional": None, "erro": "nenhuma faixa válida — revisar custo/peso"}
    bruto_valido = max(candidatos)
    # Réplica exata das fórmulas D das abas de produtos:
    # ML: PREÇO PROMOCIONAL = MAX(validados) / CÁLCULO!B12 (=0.4)
    # Shopee: PREÇO = MAX(validados) / CÁLCULO!B28 (=0.6)
    preco_promo = bruto_valido / (1 - 0.6 if desconto_promo is None else 0.4) if False else bruto_valido / 0.4
    return {"bruto_validado": round(bruto_valido, 2), "preco_promocional": round(preco_promo, 2)}


def preco_ml_classico(custo: float, peso_kg: float) -> dict:
    r = _preco_ml(custo, peso_kg, ML_CLASSICO_VARS)
    r["canal"] = "ML_CLASSICO"
    return r


def preco_ml_premium(custo: float, peso_kg: float) -> dict:
    # Premium usa custo variável maior (comissão 17%); mesma fórmula D = MAX/0.4
    r = _preco_ml(custo, peso_kg, ML_PREMIUM_VARS)
    r["canal"] = "ML_PREMIUM"
    return r


def preco_shopee(custo: float, peso_kg: float, campanha_destaque: bool = True) -> dict:
    """
    Replicação 'PRODUTOS - SHOPEE V2' + 'COMISSÃO SHOPEE'.
    Para cada faixa j: bruto_j = (custo + MAX(0, -subsídio_frete_j) + taxa_fixa_j)
                        / (1 - (comissão_j + soma_vars + campanha?))
    Nota da planilha: H2 usa 1-(comissão + B26) onde B26 já inclui campanha destaque
    quando I28 (3,5%) entra em C26 via SUM(D26:I26)+I28.
    """
    soma_vars = _soma_vars_ml(SHOPEE_VARS) + (SHOPEE_CAMPANHA_DESTAQUE if campanha_destaque else 0.0)
    candidatos = []
    detalhes = []
    for j, limite in enumerate(SHOPEE_FAIXAS):
        subs = SHOPEE_SUBSIDIO_FRETE[j]
        bruto = (custo + max(0.0, -subs) + SHOPEE_TAXA_FIXA[j]) / (1 - (SHOPEE_COMISSAO[j] + soma_vars))
        inferior = SHOPEE_FAIXAS[j - 1] if j > 0 else 0.0
        detalhes.append({"faixa_ate": limite, "bruto": round(bruto, 2),
                         "valido": bruto <= limite and (j == 0 or bruto > inferior)})
        if detalhes[-1]["valido"]:
            candidatos.append(bruto)
    if not candidatos:
        return {"preco": None, "erro": "nenhuma faixa Shopee válida", "detalhes": detalhes}
    bruto_valido = max(candidatos)
    preco = bruto_valido / 0.6  # réplica de D = MAX(K:O)/CÁLCULO!B28
    return {"bruto_validado": round(bruto_valido, 2), "preco": round(preco, 2), "canal": "SHOPEE_V2", "detalhes": detalhes}


if __name__ == "__main__":
    # Validação com os SKUs de exemplo da própria planilha
    testes = [(15.00, 0.1, "101272"), (10.76, 0.1, "101286")]
    esperado = {  # valores em cache na própria planilha
        '101272': {'ml': 84.04, 'mlp': 91.04, 'sh': 60.75},
        '101286': {'ml': 67.73, 'mlp': 73.38, 'sh': 47.54},
        '100694': {'ml': 99.42, 'mlp': 107.71, 'sh': 73.21},
    }
    testes.append((19.00, 0.2, '100694'))
    ok = True
    for custo, peso, sku in testes:
        ml = preco_ml_classico(custo, peso)
        mlp = preco_ml_premium(custo, peso)
        sh = preco_shopee(custo, peso)
        e = esperado[sku]
        match = (abs(ml['preco_promocional'] - e['ml']) < 0.02 and
                 abs(mlp['preco_promocional'] - e['mlp']) < 0.02 and
                 abs(sh['preco'] - e['sh']) < 0.02)
        ok = ok and match
        print(f"{sku} | ML {ml['preco_promocional']} (esp {e['ml']}) | PREMIUM {mlp['preco_promocional']} (esp {e['mlp']}) | SHOPEE {sh['preco']} (esp {e['sh']}) | {'OK' if match else 'DIVERGE'}")
    print('VALIDAÇÃO GLOBAL:', 'PASSOU' if ok else 'FALHOU')
