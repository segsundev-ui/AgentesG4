# -*- coding: utf-8 -*-
"""
calculate.py — Cálculo de preços e referências de mercado a partir de JSON de evidências.

Contrato CLI:
    python -B calculate.py --input <json> --output <json>

Entrada: {"items": [...], "channel": "ML_CLASSICO"|"ML_PREMIUM", "observed_at": "ISO com fuso"}
Saída: resultados por item (ordem de input_id únicos preservada), erros isolados por item,
JSON estrito (allow_nan=False), sem escrita de segredos, sem inferência de demanda/vendas.

Regras desta versão (travas conservadoras):
- O motor (engine/motor_original.py) é read-only: apenas importado, nunca alterado
  (nenhuma global do motor é modificada).
- taxas do motor são réplica de planilha, NÃO vigência autenticada => economics_validated
  é SEMPRE False; approval_ready e write_enabled sempre False; recommended_price sempre null.
- Margem/custo máximo são ESTIMATIVAS PROVISÓRIAS, calculados somente com peso conhecido
  e referência de mercado corroborada (>= 2 vendedores distintos, ofertas fortes com
  source_type 'pagina'). Preço do item e frete do comprador são separados.
  Snippets são apenas indicativos.
- Peso desconhecido => motor_price null e apenas cenários declarados [0.1, 0.5, 1.0, 2.0]
  rotulados como 'hipótese de peso, não dado real'; nenhum cenário é escolhido como recomendação.
- Custo máximo negativo é mantido como inviabilidade do cenário (sem clamp).
- Nunca há sentença definitiva de "não vale vender"; decisões incluem caveats.

Somente biblioteca padrão. Sem rede, sem credenciais, sem escrita fora do --output informado.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import math
import statistics
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

# ---------------------------------------------------------------------------
# Carregamento do motor original (read-only, sem alterar globals)
# ---------------------------------------------------------------------------

ENGINE_PATH = Path(__file__).resolve().parent / "engine" / "motor_original.py"


def _load_engine():
    spec = importlib.util.spec_from_file_location("motor_original_ro", ENGINE_PATH)
    if spec is None or spec.loader is None:  # pragma: no cover - defesa
        raise RuntimeError(f"não foi possível carregar o motor em {ENGINE_PATH}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


motor = _load_engine()


def _load_study_engine():
    path = ENGINE_PATH.with_name("study_experimental.py")
    spec = importlib.util.spec_from_file_location("study_experimental_ro", path)
    if spec is None or spec.loader is None:
        raise RuntimeError("Modelo experimental indisponível")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


study_engine = _load_study_engine()


def _load_pricing_engine():
    path = ENGINE_PATH.with_name("pricing_spreadsheet.py")
    spec = importlib.util.spec_from_file_location("pricing_spreadsheet_ro", path)
    if spec is None or spec.loader is None:
        raise RuntimeError("Perfil de cálculo da planilha indisponível")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


pricing_engine = _load_pricing_engine()

KNOWN_CHANNELS = ("ML_CLASSICO", "ML_PREMIUM")
SCHEMA = "market-calc/v1"
UNKNOWN_WEIGHT_SCENARIOS = [0.1, 0.5, 1.0, 2.0]
UNKNOWN_WEIGHT_LABEL = "hipótese de peso, não dado real"
STRONG_SOURCE_TYPES = ("pagina", "api")  # apenas 'pagina' é evidência forte; snippet = indicativo

CAVEAT_TARIFAS = (
    "Tarifas provisórias: taxas do motor são réplica de planilha, sem vigência autenticada; "
    "margem e custo máximo são estimativas, não 'lucro real'."
)
CAVEAT_REFERENCIAS = (
    "Referências de mercado limitadas a evidências verificadas; demanda e vendas nunca são inferidas."
)
CAVEAT_INACTIVE = (
    "Cadastro Olist inativo: preço cadastrado não é evidência de oferta ativa."
)
CAVEAT_PESO_CONHECIDO = "Peso declarado no input; validar peso real antes de qualquer operação."
CAVEAT_PESO_DESCONHECIDO = (
    "Peso desconhecido: cenários são hipóteses de peso, não dado real; nenhum cenário é recomendação."
)


# ---------------------------------------------------------------------------
# Utilitários
# ---------------------------------------------------------------------------

def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _finite_positive(value) -> bool:
    return _is_number(value) and math.isfinite(value) and value > 0


def _has_timezone(value: str) -> bool:
    """Aceita apenas ISO 8601 COM fuso horário explícito."""
    if not isinstance(value, str) or not value.strip():
        return False
    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        return False
    return dt.tzinfo is not None and dt.utcoffset() is not None


def _valid_https_url(url) -> bool:
    """URL https sem credenciais (user:pass@)."""
    if not isinstance(url, str) or not url.startswith("https://"):
        return False
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    if not parts.netloc:
        return False
    if "@" in parts.netloc:  # credenciais na URL
        return False
    return True


def _redact_url(value):
    """URL pública canônica: nunca devolve credenciais, query ou fragmento."""
    if not isinstance(value, str):
        return None
    try:
        parts = urlsplit(value)
        host = parts.netloc.rsplit("@", 1)[-1]
        return urlunsplit((parts.scheme, host, parts.path, "", ""))
    except ValueError:
        return None


def _safe_offer(offer):
    if not isinstance(offer, dict):
        return None
    fields = ("title", "url", "price", "shipping", "seller", "matched", "match_reason",
              "observed_at", "available", "conditional", "marketplace", "source_type",
              "units_per_pack", "timestamp_source", "payment_type", "buyer_shipping",
              "seller_shipping", "promotion_limit", "availability", "condition", "accessories",
              "variant", "evidence_note", "seller_id", "page_status", "captured_at", "captured_window",
              "captured_at_source", "price_card_total", "price_pix")
    safe = {k: offer[k] for k in fields if k in offer}
    if "url" in safe:
        safe["url"] = _redact_url(safe["url"])
    return _sanitize(safe)


def _seller_key(value):
    return " ".join(value.split()).casefold()


def _market_group(offer):
    return study_engine.classify_offer_channel(offer)


def _sanitize(obj):
    """Substitui floats não finitos (NaN/Infinity) por None para permitir dump estrito."""
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, dict):
        secrets = {"token", "access_token", "refresh_token", "password", "secret", "authorization", "api_key", "client_secret"}
        return {k: (_redact_url(v) if k == "url" else _sanitize(v))
                for k, v in obj.items() if str(k).casefold() not in secrets}
    if isinstance(obj, list):
        return [_sanitize(v) for v in obj]
    return obj


def _parse_input_constant(name: str):
    """parse_constant: literais NaN/Infinity do JSON viram float não finito,
    que será rejeitado campo a campo (erro de item/oferta, sem quebrar o lote)."""
    return float(name)


def _faixa_preco_index_para_preco(preco: float):
    """Índice da faixa de preço (tabela frete verde) em que o PREÇO FINAL cai."""
    faixas = motor.FAIXAS_PRECO_FRETE
    for j, limite in enumerate(faixas):
        inferior = faixas[j - 1] if j > 0 else 0.0
        if preco <= limite and preco > inferior:
            return j
    return None


def _channel_vars(channel: str) -> dict:
    return dict(motor.ML_CLASSICO_VARS if channel == "ML_CLASSICO" else motor.ML_PREMIUM_VARS)


def compute_economics(preco_final: float, custo: float, peso_kg: float, channel: str):
    """Estimativa provisória de margem e custo máximo de compra no preço mediano.

    taxas = sum(vars.values()) - vars['lucro']  (todas as taxas variáveis exceto o lucro alvo)
    frete  = faixa do PREÇO FINAL, tabela de faixas do motor
    margem = (P*(1-taxas) - frete - custo) / P
    max_cost = P*(1 - taxas - vars['lucro']) - frete
    """
    vars_ = _channel_vars(channel)
    taxas = sum(vars_.values()) - vars_["lucro"]
    idx = _faixa_preco_index_para_preco(preco_final)
    if idx is None:
        return None
    frete = motor.frete_por_peso(peso_kg, idx)
    margem = (preco_final * (1.0 - taxas) - frete - custo) / preco_final
    max_cost = preco_final * (1.0 - taxas - vars_["lucro"]) - frete
    return {
        "estimated_margin_at_market": round(margem, 4),
        "estimated_max_cost_at_market": round(max_cost, 2),
        "taxas_provisorias": round(taxas, 4),
        "frete_faixa_preco_final": round(frete, 2),
        "preco_referencia": round(preco_final, 2),
        "economics_validated": False,
        "nota": "estimativa provisória; taxas de réplica de planilha, não vigência autenticada",
    }


def _run_motor(custo: float, peso_kg: float):
    """Executa o motor para AMBOS os canais, sem alterar globals do motor."""
    resultados = {}
    for channel in KNOWN_CHANNELS:
        if channel == "ML_CLASSICO":
            r = motor.preco_ml_classico(custo, peso_kg)
        else:
            r = motor.preco_ml_premium(custo, peso_kg)
        resultados[channel] = {
            "bruto_validado": r.get("bruto_validado"),
            "motor_price": r.get("preco_promocional"),
            "canal": r.get("canal"),
            "error": r.get("erro"),
        }
    return resultados


# ---------------------------------------------------------------------------
# Validação de ofertas
# ---------------------------------------------------------------------------

def validate_offer(offer) -> tuple[bool, str | None]:
    """Retorna (válida_como_evidência, motivo_de_exclusão). Ofertas inválidas são
    excluídas com motivo e não quebram o lote."""
    if not isinstance(offer, dict):
        return False, "oferta não é um objeto"

    url = offer.get("url")
    if not _valid_https_url(url):
        return False, "url inválida: exige https sem credenciais"

    if not _has_timezone(offer.get("observed_at")):
        return False, "observed_at ausente ou sem fuso horário (ISO com fuso obrigatório)"

    seller = offer.get("seller")
    if not isinstance(seller, str) or not seller.strip() or len(seller) > 500:
        return False, "seller ausente, vazio ou excede 500 caracteres"
    if "seller_id" in offer:
        seller_id = offer["seller_id"]
        if not isinstance(seller_id, str) or not seller_id.strip() or len(seller_id) > 500:
            return False, "seller_id inválido: exige texto não vazio de até 500 caracteres"

    title = offer.get("title")
    if not isinstance(title, str) or not title.strip():
        return False, "title ausente ou vazio"

    match_reason = offer.get("match_reason")
    if not isinstance(match_reason, str) or not match_reason.strip():
        return False, "match_reason ausente ou vazio"

    price = offer.get("price")
    if not _finite_positive(price):
        return False, "preço inválido: deve ser numérico, finito e > 0"

    shipping = offer.get("shipping", None)
    if shipping is not None:
        if not _is_number(shipping) or not math.isfinite(shipping) or shipping < 0:
            return False, "frete inválido: deve ser numérico, finito e >= 0 (null = frete oculto)"

    if offer.get("matched") is not True or not isinstance(offer.get("matched"), bool):
        return False, "matched deve ser boolean True literal"

    if offer.get("available") is not True or not isinstance(offer.get("available"), bool):
        return False, "available deve ser boolean True (oferta ativa)"

    if offer.get("conditional") is not False or not isinstance(offer.get("conditional"), bool):
        return False, "conditional deve ser boolean False (oferta incondicional)"

    payment = str(offer.get("payment_type", "")).casefold()
    if any(term in payment for term in ("pix", "cupom", "boleto com desconto")):
        return False, "pagamento condicional não compõe a referência padrão"
    if offer.get("promotion_limit") not in (None, "", False):
        return False, "promoção com limite: preço condicional separado"
    if str(offer.get("page_status", "")).casefold() in ("404", "403", "429", "unavailable", "inaccessible", "bloqueada"):
        return False, "página indisponível: oferta não comprovada"
    if offer.get("condition") is not None and str(offer["condition"]).casefold() not in ("novo", "nova", "new"):
        return False, "condição diferente de produto novo"

    source_type = offer.get("source_type")
    if source_type not in ("pagina", "snippet", "api"):
        return False, "source_type deve ser 'pagina', 'api' ou 'snippet'"

    marketplace = offer.get("marketplace")
    if not isinstance(marketplace, str) or not marketplace.strip():
        return False, "marketplace ausente ou vazio"
    if _market_group(offer) is None:
        return False, "plataforma incompatível com o host da URL; oferta não comparável"

    return True, None


def is_strong_offer(offer: dict) -> bool:
    """Evidência forte: válida, matched/available/incondicional e source_type 'pagina'."""
    return offer.get("source_type") in STRONG_SOURCE_TYPES


# ---------------------------------------------------------------------------
# Referência de mercado (sem misturar frete oculto)
# ---------------------------------------------------------------------------

def _price_stats(offers: list[dict]):
    # Um voto por vendedor; múltiplos anúncios não dominam a referência.
    grouped = {}
    for offer, identity in zip(offers, study_engine.seller_identity_keys(offers)):
        if identity is not None:
            grouped.setdefault(identity, []).append(offer["price"])
    prices = [statistics.median(values) for values in grouped.values()]
    return {
        "count": len(offers),
        "distinct_sellers": len(grouped),
        "median_price": round(statistics.median(prices), 2) if prices else None,
        "min_price": round(min(prices), 2) if prices else None,
        "max_price": round(max(prices), 2) if prices else None,
        "dispersion": round((max(prices) - min(prices)) / statistics.median(prices), 4) if prices else None,
    }


def build_market_reference(valid_offers: list[dict]):
    strong = [o for o in valid_offers if is_strong_offer(o)]
    snippets = [o for o in valid_offers if o.get("source_type") == "snippet"]
    disclosed = [o for o in strong if o.get("shipping") is not None]
    hidden = [o for o in strong if o.get("shipping") is None]
    sellers_strong = set(filter(None, study_engine.seller_identity_keys(strong)))
    corroborated = len(sellers_strong) >= 2
    groups = {}
    for name in ("mercado_livre", "outras_plataformas", "lojas_proprias"):
        scoped = [o for o in strong if _market_group(o) == name]
        stats = _price_stats(scoped)
        groups[name] = {"channel": name, "item_price_only": stats, "strong_offers": [_safe_offer(o) for o in scoped],
                        "corroborated": stats["distinct_sellers"] >= 2,
                        "distinct_sellers_strong": stats["distinct_sellers"], "strong": True, "comparable": True}
    return {
        "evidence_basis": "Somente páginas verificadas; um voto por vendedor; snippets indicativos",
        "strong_offers_count": len(strong),
        "distinct_sellers_strong": len(sellers_strong),
        "corroborated": corroborated,
        "corroboration_rule": "mínimo 2 vendedores distintos, páginas disponíveis e incondicionais",
        "item_price_only": _price_stats(strong),
        "strong_all": _price_stats(strong),
        "channel_groups": groups,
        "global_reference_note": "Agregado geral apenas descritivo; cálculo experimental usa somente o canal compatível.",
        "shipping_disclosed": _price_stats(disclosed),
        "shipping_hidden": _price_stats(hidden),
        "shipping_note": "Preço do item, sem frete do comprador; frete desconhecido não é grátis. Economia usa apenas frete provisório do vendedor do motor.",
        "seller_note": "Nomes normalizados; identidade jurídica e sites duplicados exigem auditoria do agente.",
        "snippets_indicative_count": len(snippets),
        "snippet_note": "Snippets indicativos não verificados, não ofertas confirmadas.",
        "basis_for_economics": "item_price_only" if corroborated else None,
    }


# ---------------------------------------------------------------------------
# Processamento de item
# ---------------------------------------------------------------------------

def process_item(item, channel: str, seen_ids: set, reference_at=None) -> dict:
    input_id = item.get("input_id") if isinstance(item, dict) else None

    def erro(msg: str) -> dict:
        return {
            "input_id": input_id if isinstance(input_id, str) else input_id,
            "status": "erro",
            "error": msg,
        }

    if not isinstance(item, dict):
        return erro("item não é um objeto")
    if not isinstance(input_id, str) or not input_id.strip():
        return erro("input_id obrigatório (string não vazia)")
    if input_id in seen_ids:
        return erro(f"input_id duplicado: {input_id}")
    seen_ids.add(input_id)

    title = item.get("title")
    if not isinstance(title, str) or not title.strip():
        return erro("title obrigatório (string não vazia)")

    cost = item.get("cost")
    if not _finite_positive(cost):
        return erro("cost inválido: deve ser numérico, finito e > 0")

    # Perfil independente: validação isolada por item, sem importar defaults.
    try:
        # O perfil D12 é específico de ML; ausência de perfil não bloqueia
        # análises experimentais de outros canais já aceitas pelo processador.
        spreadsheet_pricing = (pricing_engine.evaluate_pricing(item, channel)
                               if channel in pricing_engine.CHANNELS or item.get('pricing') is not None
                               else None)
    except ValueError as exc:
        return erro(str(exc))

    weight_raw = item.get("weight_kg", None)
    weight_known = weight_raw is not None
    if weight_known:
        if not _is_number(weight_raw) or not math.isfinite(weight_raw) or weight_raw <= 0:
            return erro("weight_kg inválido: quando declarado deve ser numérico, finito e > 0")
    weight_source = item.get("weight_source")
    if weight_known and (not isinstance(weight_source, str) or not weight_source.strip()):
        return erro("weight_source obrigatória para peso conhecido")
    units_per_pack = item.get("units_per_pack", 1)
    if not isinstance(units_per_pack, int) or isinstance(units_per_pack, bool) or units_per_pack <= 0:
        return erro("units_per_pack deve ser inteiro positivo; cost é por unidade comercial vendida")

    olist = item.get("olist")
    if olist is not None:
        if not isinstance(olist, dict):
            return erro("olist deve ser um objeto")
        oprice = olist.get("current_price")
        if oprice is not None and not (_is_number(oprice) and math.isfinite(oprice) and oprice >= 0):
            return erro("olist.current_price inválido: deve ser numérico, finito e >= 0")

    offers_raw = item.get("offers", [])
    if not isinstance(offers_raw, list):
        return erro("offers deve ser uma lista")

    valid_offers: list[dict] = []
    exclusions: list[dict] = []
    for i, offer in enumerate(offers_raw):
        ok, reason = validate_offer(offer)
        if ok:
            pack = offer.get("units_per_pack", 1)
            if not isinstance(pack, int) or isinstance(pack, bool) or pack != units_per_pack:
                ok, reason = False, "quantidade/unidade comercial diferente da entrada"
        if ok and reference_at is not None:
            age = (reference_at - datetime.fromisoformat(offer["observed_at"])).total_seconds()
            if age < 0 or age > 48 * 3600:
                ok, reason = False, "data da oferta futura ou anterior a 48h da referência; atualizar pesquisa"
        if ok:
            valid_offers.append(offer)
        else:
            details = [reason]
            if isinstance(offer, dict):
                if offer.get("available") is not True: details.append("Disponibilidade ativa não comprovada")
                if offer.get("matched") is not True: details.append("Identidade/variante/composição não confirmadas")
                if offer.get("conditional") is not False: details.append("Preço condicionado a pagamento ou promoção")
                if offer.get("promotion_limit"): details.append("Promoção com limite não é preço padrão")
                if offer.get("units_per_pack", 1) != units_per_pack: details.append("Unidade/quantidade diferente")
            exclusions.append({
                "offer_index": i,
                "url": _redact_url(offer.get("url")) if isinstance(offer, dict) else None,
                "reason": reason, "details": list(dict.fromkeys(details)),
            })

    # Motor: sempre executa para o canal solicitado (resultados de ambos os canais
    # são calculados, sem alterar globals do motor).
    if weight_known:
        motor_results = _run_motor(cost, weight_raw)
    else:
        # Peso desconhecido: apenas cenários declarados, rotulados como hipótese.
        motor_results = None

    scenarios = None
    if not weight_known:
        scenarios = []
        for w in UNKNOWN_WEIGHT_SCENARIOS:
            res = _run_motor(cost, w)
            scenarios.append({
                "weight_hypothesis_kg": w,
                "label": UNKNOWN_WEIGHT_LABEL,
                "results": res,
            })

    requested = motor_results[channel] if motor_results is not None else None
    motor_price = requested.get("motor_price") if requested else None
    bruto_validado = requested.get("bruto_validado") if requested else None

    market_ref = build_market_reference(valid_offers)
    # Modelo independente e versionado: não altera fórmulas, tabelas ou resultados históricos.
    is_ml = channel in ("ML_CLASSICO", "ML_PREMIUM")
    scoped = market_ref["channel_groups"]["mercado_livre" if is_ml else "outras_plataformas"]
    marketplace_for_study = "mercado livre" if is_ml else "shopee"
    scoped_offers = scoped["strong_offers"] if is_ml else [o for o in scoped["strong_offers"]
                    if str(o.get("marketplace", "")).strip().casefold() == "shopee"]
    study_market = {"channel": channel, "marketplace": marketplace_for_study,
                    "strong_offers": [{**o, "marketplace": marketplace_for_study, "channel": channel, "comparable": True}
                                      for o in scoped_offers]}
    study_item = dict(item)
    erp_cost = (olist or {}).get("cost")
    study_item["erp_cost"] = erp_cost if _finite_positive(erp_cost) else None
    study_item["erp_cost_source"] = (olist or {}).get("source")
    study_item["erp_cost_observed_at"] = (olist or {}).get("observed_at")
    try:
        study_economics = study_engine.evaluate_study(study_item, channel, study_market, reference_at)
    except ValueError as exc:
        return erro(str(exc))
    if isinstance(erp_cost, (int, float)) and not isinstance(erp_cost, bool) and erp_cost == 0:
        # Zero cadastrado é evidência comparativa, nunca custo produtivo gratuito.
        study_economics["costs"]["erp"] = 0
        study_economics["assumptions"].append("ERP registra custo zero; não comprova gratuidade e não substitui o custo de estudo informado.")
    if isinstance(olist, dict) and "cost" in olist and not _finite_positive(erp_cost):
        study_economics["missing"].append("erp_cost_nonpositive_or_invalid")
        if erp_cost != 0:
            study_economics["assumptions"].append("Custo ERP inválido/negativo; não é custo comparativo confirmado e não substitui o custo do gestor.")
    study = item.get("study") or {}
    study_provenance = {
        "manager_cost": {"value": cost, "source": item.get("cost_source"), "observed_at": item.get("cost_recorded_at"),
                         "batch_processed_at": item.get("observed_at"), "timestamp_note": "Data do lote não é data de observação do custo."},
        "erp_cost": {"value": erp_cost, "source": (olist or {}).get("source"), "observed_at": (olist or {}).get("observed_at")},
        "composition": study_economics["cost_composition"],
        "net_weight_kg": study.get("net_weight_kg"), "shipping_weight_kg": study.get("shipping_weight_kg"),
        "package_dimensions_cm": study.get("package_dimensions_cm"), "weight_source": study.get("weight_source"),
        "legacy_weight": {"value": weight_raw, "source": weight_source, "observed_at": item.get("weight_observed_at"),
                          "note": "Peso do contrato histórico; não substitui automaticamente peso líquido ou de envio documentado no estudo."},
        "weight_observed_at": study.get("weight_observed_at"), "dimensions_source": study.get("dimensions_source"),
        "dimensions_observed_at": study.get("dimensions_observed_at"),
    }

    # Economia provisória: SOMENTE peso conhecido + referência corroborada
    # (>= 2 vendedores distintos, preço do item de ofertas 'pagina').
    economics = None
    if weight_known and market_ref["corroborated"]:
        preco_ref = market_ref["item_price_only"]["median_price"]
        if preco_ref is not None and preco_ref > 0:
            economics = compute_economics(preco_ref, float(cost), float(weight_raw), channel)

    # Decisão conservadora (nunca sentença definitiva)
    caveats = [CAVEAT_TARIFAS, CAVEAT_REFERENCIAS,
               "Versão de estudo: nenhuma aprovação operacional ou escrita habilitada.",
               market_ref["shipping_note"]]
    if isinstance(olist, dict) and str(olist.get("status", "")).strip().casefold() in ("i", "inactive", "inativo"):
        caveats.append(CAVEAT_INACTIVE)
    assessment: list[str] = []
    if not weight_known:
        caveats.append(CAVEAT_PESO_DESCONHECIDO)
        decision = "dados_insuficientes"
    elif motor_price is None:
        caveats.append(CAVEAT_PESO_CONHECIDO)
        caveats.append("Motor não produziu preço para o canal solicitado (revisar custo/peso).")
        decision = "dados_insuficientes"
    else:
        caveats.append(CAVEAT_PESO_CONHECIDO)
        if not market_ref["corroborated"]:
            decision = "dados_insuficientes"
            caveats.append(
                "Referência de mercado não corroborada (mínimo 2 vendedores distintos com ofertas padrão verificadas)."
            )
        else:
            preco_ref = market_ref["item_price_only"]["median_price"]
            if motor_price > preco_ref:
                decision = "nao_competitivo_no_cenario"
                assessment.append("preço da planilha acima da referência observada")
            elif economics is None:
                decision = "dados_insuficientes"
            else:
                max_cost = economics["estimated_max_cost_at_market"]
                vars_ = _channel_vars(channel)
                if max_cost < 0:
                    decision = "nao_competitivo_no_cenario"
                    caveats.append(
                        "Custo máximo de compra negativo: cenário inviável no preço de referência "
                        "(valor negativo preservado, sem clamp)."
                    )
                elif max_cost >= float(cost):
                    decision = "vale_sob_condicoes"
                    assessment.append(
                        "viabilidade preliminar condicionada à validação de taxas e demanda"
                    )
                else:
                    decision = "nao_competitivo_no_cenario"
                    caveats.append(
                        "Margem provisória no preço mediano abaixo da margem alvo da planilha."
                    )

    return {
        "input_id": input_id,
        "sku": item.get("sku"),
        "title": title,
        "channel": channel,
        "cost": cost,
        "units_per_pack": units_per_pack,
        "cost_basis": "BRL por unidade comercial vendida, sem conversão implícita de caixa/kit",
        "weight_kg": weight_raw,
        "weight_source": weight_source,
        "olist": _sanitize(olist),
        "status": "ok",
        "error": None,
        "motor": {
            "channel_requested": channel,
            "motor_price": motor_price,
            "bruto_validado": bruto_validado,
            "results": motor_results,
        },
        "scenarios": scenarios,
        "market_reference": market_ref,
        "economics": economics,
        "historical_economics_note": "Estimativa legada com tarifas históricas; não é piso validado nem diagnóstico experimental.",
        "spreadsheet_pricing": spreadsheet_pricing,
        "study_economics": study_economics,
        "study_provenance": _sanitize(study_provenance),
        "execution_status": "processado",
        "decision_is_historical": True,
        "recommended_price": None,
        "decision": decision,
        "decision_caveats": caveats,
        "business_assessment": assessment,
        "offers": [_safe_offer(o) for o in offers_raw],
        "exclusions": exclusions,
        "economics_validated": False,
        "approval_ready": False,
        "write_enabled": False,
    }


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def run(input_path: str, output_path: str) -> int:
    try:
        with open(input_path, "r", encoding="utf-8") as f:
            data = json.load(f, parse_constant=_parse_input_constant)
    except (OSError, json.JSONDecodeError) as exc:
        payload = {"error": f"falha ao ler input: {exc}", "approval_ready": False, "write_enabled": False}
        _write_output(output_path, payload)
        return 1

    if not isinstance(data, dict):
        payload = {"error": "input deve ser um objeto JSON", "approval_ready": False, "write_enabled": False}
        _write_output(output_path, payload)
        return 1

    channel = data.get("channel")
    if channel not in KNOWN_CHANNELS:
        payload = {
            "error": f"channel inválido: deve ser um de {list(KNOWN_CHANNELS)}",
            "approval_ready": False,
            "write_enabled": False,
        }
        _write_output(output_path, payload)
        return 1

    if not _has_timezone(data.get("observed_at")):
        payload = {
            "error": "observed_at do lote ausente ou sem fuso horário (ISO com fuso obrigatório)",
            "approval_ready": False,
            "write_enabled": False,
        }
        _write_output(output_path, payload)
        return 1

    items = data.get("items")
    if not isinstance(items, list):
        payload = {"error": "items deve ser uma lista", "approval_ready": False, "write_enabled": False}
        _write_output(output_path, payload)
        return 1

    seen_ids: set = set()
    reference_at = datetime.fromisoformat(data["observed_at"])
    results = [process_item(item, channel, seen_ids, reference_at) for item in items]

    payload = {
        "schema": SCHEMA,
        "channel": channel,
        "observed_at": data.get("observed_at"),
        "items_count": len(items),
        "items_ok": sum(1 for r in results if r["status"] == "ok"),
        "items_erro": sum(1 for r in results if r["status"] == "erro"),
        "economics_validated": False,
        "approval_ready": False,
        "write_enabled": False,
        "demand_inferred": False,
        "items": results,
    }
    _write_output(output_path, payload)
    return 0


def _write_output(output_path: str, payload: dict) -> None:
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(_sanitize(payload), f, ensure_ascii=False, indent=2, allow_nan=False)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Cálculo de preços a partir de evidências (JSON).")
    parser.add_argument("--input", required=True, help="caminho do JSON de entrada")
    parser.add_argument("--output", required=True, help="caminho do JSON de saída")
    args = parser.parse_args(argv)
    return run(args.input, args.output)


if __name__ == "__main__":
    sys.exit(main())
