"""Independent contribution scenarios. No historical engine, I/O or tariff defaults.

Public API: validate_study_input(study), evaluate_study(item, channel,
market_reference, reference_at), seller_identity_keys(offers),
classify_offer_channel(offer). All returned values are strict-JSON compatible.
See docs/calculo-experimental.md for the input and market contracts.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, ROUND_CEILING, ROUND_FLOOR, localcontext
from urllib.parse import urlsplit
from unicodedata import normalize
from math import nextafter, inf

VERSION = "study-experimental/v2"
MARKET_MAX_AGE = timedelta(hours=48)
EXPENSE_CODES = ("commission", "taxes", "ads", "affiliates", "packaging",
                 "seller_shipping", "fixed_fee")
STUDY_FIELDS = ("desired_margin", "positioning", "expenses", "components",
                "additional_costs", "net_weight_kg", "shipping_weight_kg",
                "weight_source", "weight_observed_at", "package_dimensions_cm",
                "dimensions_source", "dimensions_observed_at")
MAX_TEXT = 500
MAX_NUMBER = Decimal("1e12")


def _fail(field):
    # Never interpolate user values, URLs, paths or credential-like payloads.
    raise ValueError("Campo inválido no estudo: " + field)


def _number(value, field, *, positive=False, percent=False):
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        _fail(field)
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError):
        _fail(field)
    if not result.is_finite() or result < 0 or result > MAX_NUMBER:
        _fail(field)
    if result and result.as_tuple().exponent < -18:
        _fail(field)
    if positive and result <= 0:
        _fail(field)
    if percent and result >= 1:
        _fail(field)
    return result


def _text(value, field, limit=MAX_TEXT):
    if not isinstance(value, str) or len(value) > limit:
        _fail(field)
    return value.strip()


def _date(value, field):
    if isinstance(value, str):
        if len(value) > 64:
            _fail(field)
        try:
            value = datetime.fromisoformat(value)
        except ValueError:
            _fail(field)
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        _fail(field)
    return value


def _json(value):
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {k: _json(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_json(v) for v in value]
    return value


def _money(value, rounding=ROUND_HALF_UP):
    if value is None:
        return None
    with localcontext() as ctx:
        ctx.prec = 80
        rounded = value.quantize(Decimal("0.01"), rounding=rounding)
        result = float(rounded)
        # JSON uses floats. At very large magnitudes a cent is unrepresentable;
        # keep the serialized decimal conservative, not nearest in the wrong direction.
        if rounding == ROUND_CEILING and Decimal(str(result)) < rounded:
            result = nextafter(result, inf)
        elif rounding == ROUND_FLOOR and Decimal(str(result)) > rounded:
            result = nextafter(result, -inf)
        return result



def _identity_text(value):
    if not isinstance(value, str) or not value.strip() or len(value) > MAX_TEXT:
        return None
    return " ".join(normalize("NFKC", value).split()).casefold()


def seller_identity_keys(offers: list) -> list[str | None]:
    """Aligned, deterministic conservative identity components (no mutation).

    Explicit malformed seller_id invalidates that offer, never falls back to a
    name. Names connect IDs transitively; ambiguous shared names merge rather
    than manufacture independent votes. IDs are opaque within this offer set.
    """
    if not isinstance(offers, list):
        _fail("market.offers")
    parent, nodes = {}, []

    def root(key):
        parent.setdefault(key, key)
        while parent[key] != key:
            parent[key] = parent[parent[key]]
            key = parent[key]
        return key

    def union(left, right):
        a, b = root(left), root(right)
        parent[max(a, b)] = min(a, b)

    for offer in offers:
        if not isinstance(offer, dict):
            nodes.append(None)
            continue
        identifier = _identity_text(offer.get("seller_id"))
        if "seller_id" in offer and identifier is None:
            nodes.append(None)
            continue
        name = _identity_text(offer.get("seller"))
        key = "id:" + identifier if identifier else "name:" + name if name else None
        nodes.append(key)
        if key is not None:
            root(key)
            if identifier and name:
                union(key, "name:" + name)
    return [root(key) if key is not None else None for key in nodes]


def classify_offer_channel(offer: dict) -> str | None:
    """Classify coherent HTTPS host+label only; never authenticate a page.

    Shopee and Amazon return outras_plataformas, retaining their input labels
    and genuine hosts for the integrator to distinguish (especially Shopee).
    """
    if not isinstance(offer, dict):
        return None
    label = _identity_text(offer.get("marketplace"))
    url = offer.get("url")
    if label is None or not isinstance(url, str) or len(url) > 2048:
        return None
    label = label.replace("_", " ")
    try:
        parsed = urlsplit(url)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
            return None
        host = parsed.hostname.casefold()
        # Access port to reject syntactically malformed authority, too.
        parsed.port
    except ValueError:
        return None

    def genuine(domain):
        return host == domain or host.endswith("." + domain)

    platform = ("mercado_livre" if genuine("mercadolivre.com.br") else
                "shopee" if genuine("shopee.com.br") else
                "amazon" if genuine("amazon.com.br") or genuine("amazon.com") else
                "magalu" if genuine("magazineluiza.com.br") or genuine("magalu.com") else None)
    aliases = {"ml": "mercado_livre", "mercado livre": "mercado_livre",
               "mercadolivre": "mercado_livre", "shopee": "shopee",
               "amazon": "amazon", "magalu": "magalu",
               "magazine luiza": "magalu"}
    declared = aliases.get(label)
    if platform or declared:
        if platform != declared:
            return None
        return "mercado_livre" if platform == "mercado_livre" else "outras_plataformas"
    if label in ("outras plataformas", "marketplace"):
        return "outras_plataformas"
    return "lojas_proprias"


def _recent_market(value, reference_at):
    try:
        observed = _date(value, "market.observed_at")
        return reference_at is not None and timedelta(0) <= reference_at - observed <= MARKET_MAX_AGE
    except ValueError:
        return False


def _source_ages(item, study, reference_at):
    """Report observed ages, without inventing a financial refresh policy."""
    values = {"item.cost_recorded_at": item.get("cost_recorded_at"),
              "item.erp_cost_observed_at": item.get("erp_cost_observed_at"),
              "weight_observed_at": study.get("weight_observed_at"),
              "dimensions_observed_at": study.get("dimensions_observed_at")}
    for section in ("expenses", "components", "additional_costs"):
        for i, entry in enumerate(study.get(section) or []):
            values[f"{section}.{i}.observed_at"] = entry.get("observed_at")
    ages, signals = {}, []
    for key, value in values.items():
        state, age, observed = "missing", None, None
        if value is not None:
            try:
                observed = _date(value, key)
                if reference_at is None:
                    state = "reference_missing"
                else:
                    age = (reference_at - observed).total_seconds() / 3600
                    state = "future" if age < 0 else "observed"
            except ValueError:
                state = "invalid"
        ages[key] = {"observed_at": observed.isoformat() if observed else None,
                     "age_hours": age, "state": state,
                     "refresh_policy": None}
        if state in ("future", "invalid"):
            signals.append(key + ("_future" if state == "future" else "_invalid"))
    return ages, signals

def validate_study_input(study: dict | None) -> dict | None:
    """Return a new normalized whitelist dictionary; absence stays absence.

    Incomplete records are allowed for pending drafts; malformed supplied values
    raise ValueError with static field-only messages. Numeric strings and bools
    are not amounts. Lists contain at most 30 records. Datetimes must be aware.
    """
    if study is None:
        return None
    if not isinstance(study, dict):
        _fail("study")
    result = {}
    for key in STUDY_FIELDS:
        if key not in study:
            continue
        value = study[key]
        if value is None:
            result[key] = None
        elif key == "desired_margin":
            result[key] = _number(value, key, percent=True)
        elif key in ("net_weight_kg", "shipping_weight_kg"):
            result[key] = _number(value, key, positive=True)
        elif key.endswith("observed_at"):
            result[key] = _date(value, key).isoformat()
        elif key in ("positioning", "weight_source", "dimensions_source"):
            result[key] = _text(value, key)
        elif key == "package_dimensions_cm":
            if not isinstance(value, dict):
                _fail(key)
            result[key] = {}
            for dimension in ("height", "width", "length"):
                if dimension in value:
                    raw = value[dimension]
                    result[key][dimension] = (None if raw is None else
                        _number(raw, key + "." + dimension, positive=True))
        else:
            if not isinstance(value, list) or len(value) > 30:
                _fail(key)
            entries, seen = [], set()
            fields = ({"code", "basis", "value", "source", "observed_at", "valid_from", "valid_until", "hypothesis"}
                      if key == "expenses" else
                      {"sku", "title", "quantity", "unit_cost", "source", "observed_at"}
                      if key == "components" else
                      {"label", "value", "source", "observed_at"})
            for record in value:
                if not isinstance(record, dict):
                    _fail(key)
                entry = {}
                for field in sorted(fields):
                    if field not in record:
                        continue
                    raw = record[field]
                    path = key + "." + field
                    if raw is None:
                        entry[field] = None
                    elif field in ("value", "unit_cost", "quantity"):
                        entry[field] = _number(raw, path, positive=field == "quantity",
                            percent=field == "value" and record.get("basis") == "percent")
                    elif field in ("observed_at", "valid_from", "valid_until"):
                        entry[field] = _date(raw, path).isoformat()
                    elif field == "hypothesis":
                        if not isinstance(raw, bool):
                            _fail(path)
                        entry[field] = raw
                    else:
                        entry[field] = _text(raw, path)
                if key == "expenses":
                    code, basis = entry.get("code"), entry.get("basis")
                    if code is not None:
                        if code not in EXPENSE_CODES or code in seen:
                            _fail("expenses.code")
                        seen.add(code)
                    if basis is not None and basis not in ("percent", "fixed"):
                        _fail("expenses.basis")
                    if code == "seller_shipping" and basis == "percent":
                        _fail("expenses.seller_shipping.basis")
                    if entry.get("valid_from") and entry.get("valid_until"):
                        if _date(entry["valid_from"], "expenses.valid_from") > _date(entry["valid_until"], "expenses.valid_until"):
                            _fail("expenses.valid_until")
                entries.append(entry)
            result[key] = entries
    return result


def _metadata_complete(entry, reference_at, *, validity=False):
    required = ["source", "observed_at"] + (["valid_from", "valid_until"] if validity else [])
    missing = [key for key in required if not entry.get(key)]
    if validity and not isinstance(entry.get("hypothesis"), bool):
        missing.append("hypothesis")
    if reference_at is None:
        missing.append("reference_at")
    elif not missing:
        if _date(entry["observed_at"], "observed_at") > reference_at:
            missing.append("observed_at_future")
        if validity and not (_date(entry["valid_from"], "valid_from") <= reference_at <=
                             _date(entry["valid_until"], "valid_until")):
            missing.append("validity")
    return missing


def _composition(study, reference_at):
    components = study.get("components")
    additional = study.get("additional_costs")
    # additional_costs=[] explicitly declares none; absent is unknown, not zero.
    complete = bool(components) and additional is not None
    component_sum, additional_sum = Decimal(0), Decimal(0)
    component_complete, additional_complete = bool(components), additional is not None
    missing = []
    for i, entry in enumerate(components or []):
        absent = [key for key in ("sku", "title", "quantity", "unit_cost") if entry.get(key) is None or entry.get(key) == ""]
        absent += _metadata_complete(entry, reference_at)
        if entry.get("unit_cost") == 0:
            absent.append("unit_cost_positive_evidence")
        if absent:
            component_complete = complete = False
            missing.extend("components." + str(i) + "." + key for key in absent)
        else:
            with localcontext() as ctx:
                ctx.prec = 80
                component_sum += Decimal(str(entry["quantity"])) * Decimal(str(entry["unit_cost"]))
    for i, entry in enumerate(additional or []):
        absent = [key for key in ("label", "value") if entry.get(key) is None or entry.get(key) == ""]
        absent += _metadata_complete(entry, reference_at)
        if absent:
            additional_complete = complete = False
            missing.extend("additional_costs." + str(i) + "." + key for key in absent)
        else:
            with localcontext() as ctx:
                ctx.prec = 80
                additional_sum += Decimal(str(entry["value"]))
    if not components:
        missing.append("components")
    if additional is None:
        missing.append("additional_costs")
    with localcontext() as ctx:
        ctx.prec = 80
        computed_cost = _money(component_sum + additional_sum) if complete else None
    return {"components": components, "components_total": _money(component_sum) if component_complete else None,
            "additional_total": _money(additional_sum) if additional_complete else None,
            "computed_cost": computed_cost,
            "complete": bool(complete),
            "source_note": "Composição comparativa por unidade comercial; nunca substitui item.cost. Sem conversão implícita de caixa/kit ou unidade."}, missing


def _market_range(market_reference, channel, reference_at):
    """Use only scoped strong comparable offers, or explicitly attested stats.

    Never consume legacy global statistics, price bands or other channels.
    channel_groups may be a mapping or a list of groups containing channel.
    """
    empty = {"min": None, "max": None, "median": None, "distinct_sellers": 0, "channel": channel}
    groups = market_reference.get("channel_groups")
    if isinstance(groups, dict):
        group = groups.get(channel)
    elif isinstance(groups, list):
        matches = [g for g in groups if isinstance(g, dict) and g.get("channel") == channel]
        group = matches[0] if len(matches) == 1 else None
    else:
        # A single scoped group is accepted; unscoped legacy references are not.
        group = market_reference if market_reference.get("channel") == channel else None
    if not isinstance(group, dict) or group.get("channel", channel) != channel:
        return empty
    offers = group.get("strong_offers", group.get("offers"))
    if isinstance(offers, list):
        sellers = {}
        expected_marketplace = {"ML_CLASSICO": "mercado livre", "ML_PREMIUM": "mercado livre",
                                "SHOPEE_V2": "shopee"}.get(channel)
        if expected_marketplace is None:
            identity = group.get("marketplace", channel)
            if not isinstance(identity, str) or not identity.strip():
                return empty
            expected_marketplace = " ".join(identity.split()).casefold()
        for offer, seller_key in zip(offers, seller_identity_keys(offers)):
            if not isinstance(offer, dict):
                continue
            if (offer.get("source_type") not in ("pagina", "api") or offer.get("matched") is not True or
                offer.get("available") is not True or offer.get("conditional") is not False or
                offer.get("comparable") is not True):
                continue
            if offer.get("channel", channel) != channel:
                continue
            marketplace = offer.get("marketplace")
            if not isinstance(marketplace, str):
                continue
            marketplace = " ".join(marketplace.split()).casefold().replace("_", " ")
            accepted_marketplaces = {expected_marketplace}
            if expected_marketplace == "mercado livre":
                accepted_marketplaces.update(("ml", "mercadolivre"))
            if marketplace not in accepted_marketplaces:
                continue
            classified = classify_offer_channel(offer)
            if classified is None:
                continue
            if expected_marketplace == "mercado livre" and classified != "mercado_livre":
                continue
            if expected_marketplace == "shopee" and classified != "outras_plataformas":
                continue
            url = offer.get("url")
            if not isinstance(url, str) or len(url) > 2048:
                continue
            try:
                parsed = urlsplit(url)
                if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
                    continue
            except ValueError:
                continue
            if any(not isinstance(offer.get(key), str) or not offer[key].strip() or len(offer[key]) > MAX_TEXT
                   for key in ("title", "match_reason")):
                continue
            if seller_key is None:
                continue
            try:
                price = _number(offer.get("price"), "market.price", positive=True)
                if not _recent_market(offer.get("observed_at"), reference_at):
                    continue
            except ValueError:
                continue
            sellers.setdefault(seller_key, []).append(price)
        votes = sorted(_median(prices) for prices in sellers.values())
        if len(votes) < 2:
            return {**empty, "distinct_sellers": len(votes)}
        return {"min": votes[0], "max": votes[-1], "median": _median(votes),
                "distinct_sellers": len(votes), "channel": channel}
    # Parent may supply a prevalidated scoped aggregate, but must attest both
    # strength and comparability; older unscoped medians are insufficient.
    if group.get("strong") is not True or group.get("comparable") is not True or group.get("corroborated") is not True:
        return empty
    if not _recent_market(group.get("observed_at"), reference_at):
        return empty
    try:
        if _date(group.get("ref_time"), "market.ref_time") != reference_at:
            return empty
    except ValueError:
        return empty
    audit = group.get("seller_audit")
    if not isinstance(audit, list) or not audit:
        return empty
    audited_keys = seller_identity_keys(audit)
    if any(key is None for key in audited_keys):
        return empty
    stats = group.get("item_price_only")
    if not isinstance(stats, dict):
        return empty
    count = stats.get("distinct_sellers", group.get("distinct_sellers_strong"))
    if isinstance(count, bool) or not isinstance(count, int) or count < 2:
        return empty
    if len(set(audited_keys)) != count:
        return empty
    try:
        low = _number(stats.get("min_price"), "market.min", positive=True)
        high = _number(stats.get("max_price"), "market.max", positive=True)
        median = _number(stats.get("median_price"), "market.median", positive=True)
        if not low <= median <= high:
            return empty
    except ValueError:
        return empty
    return {"min": low, "max": high, "median": median, "distinct_sellers": count, "channel": channel}


def _median(values):
    ordered = sorted(values)
    n = len(ordered)
    with localcontext() as ctx:
        ctx.prec = 80
        return ordered[n // 2] if n % 2 else (ordered[n // 2 - 1] + ordered[n // 2]) / 2


def evaluate_study(item: dict, channel: str, market_reference: dict,
                   reference_at: datetime | None) -> dict:
    """Calculate a labeled, nonvalidated scenario; never recommend or write.

    item.cost is authoritative. item.erp_cost (optional) is a comparison only.
    Aware reference_at is supplied by caller; no clock or implicit tariff used.
    """
    if not isinstance(item, dict):
        _fail("item")
    channel = _text(channel, "channel", 80)
    if not channel:
        _fail("channel")
    if not isinstance(market_reference, dict):
        _fail("market_reference")
    if reference_at is not None:
        if not isinstance(reference_at, datetime):
            _fail("reference_at")
        reference_at = _date(reference_at, "reference_at")
    study = validate_study_input(item.get("study")) or {}
    cost = None if item.get("cost") is None else _number(item["cost"], "item.cost", positive=True)
    erp = None if item.get("erp_cost") is None else _number(item["erp_cost"], "item.erp_cost", positive=True)
    margin = None if study.get("desired_margin") is None else Decimal(str(study["desired_margin"]))
    expenses = study.get("expenses")
    composition, composition_missing = _composition(study, reference_at)
    source_ages, age_signals = _source_ages(item, study, reference_at)
    missing, assumptions = list(age_signals), []
    if cost is None:
        missing.append("item.cost")
    if margin is None:
        missing.append("desired_margin")
    if not study.get("positioning"):
        missing.append("positioning")
    fixed, rates = Decimal(0), Decimal(0)
    by_code = {e.get("code"): e for e in expenses or []}
    expenses_complete = True
    for code in EXPENSE_CODES:
        entry = by_code.get(code)
        if entry is None:
            missing.append("expenses." + code)
            expenses_complete = False
            continue
        absent = [key for key in ("basis", "value") if entry.get(key) is None]
        absent += _metadata_complete(entry, reference_at, validity=True)
        if absent:
            missing.extend("expenses." + code + "." + key for key in absent)
            expenses_complete = False
            continue
        value = Decimal(str(entry["value"]))
        with localcontext() as ctx:
            ctx.prec = 80
            if entry["basis"] == "percent":
                rates += value
            else:
                fixed += value
        if entry["hypothesis"]:
            assumptions.append("Despesa " + code + ": hipótese declarada; cenário não validado.")
    # Anonymous incomplete expense entries cannot be silently ignored.
    if any(e.get("code") is None for e in expenses or []):
        expenses_complete = False
        missing.append("expenses.code")
    market = _market_range(market_reference, channel, reference_at)
    if market["min"] is None:
        missing.append("market.channel_comparable_two_sellers")
    for field in ("net_weight_kg", "shipping_weight_kg", "weight_source", "weight_observed_at",
                  "package_dimensions_cm", "dimensions_source", "dimensions_observed_at"):
        if not study.get(field):
            missing.append(field)
    dimensions = study.get("package_dimensions_cm") or {}
    for field in ("height", "width", "length"):
        if not dimensions.get(field):
            missing.append("package_dimensions_cm." + field)
    missing.extend(composition_missing)
    assumptions.append("Cenário de contribuição independente; fontes são declarações do input, não autenticação de tarifas.")
    assumptions.append("Peso e dimensões não inferem frete: seller_shipping deve ser fixo, explícito e documentado; nesse caso peso não é pré-requisito aritmético.")
    if erp is not None and cost is not None and erp != cost:
        assumptions.append("Custo informado prevalece sobre ERP divergente; ERP e composição são apenas comparativos.")
    if composition["complete"] and cost is not None:
        with localcontext() as ctx:
            ctx.prec = 80
            composed_exact = sum((e["quantity"] * e["unit_cost"] for e in study["components"]), Decimal(0))
            composed_exact += sum((e["value"] for e in study["additional_costs"]), Decimal(0))
        if composed_exact != cost:
            assumptions.append("Composição completa diverge do custo informado; custo do gestor prevalece, sem inventar adicionais ou conversões.")
    assumptions.append("Idades das fontes e custos são informativas; não há política de atualização financeira definida. Vigência explícita rege despesas; idade não invalida automaticamente uma taxa legal antiga.")
    if age_signals:
        assumptions.append("Há datas de fonte/custo futuras ou inválidas sinalizadas; não equivalem a evidência temporal válida.")
    break_even = target = suggested = max_purchase = None
    diagnosis = "dados_insuficientes"
    available = expenses_complete and cost is not None
    with localcontext() as ctx:
        ctx.prec = 80
        denominator = Decimal(1) - rates
        if available and denominator > 0:
            break_even = (cost + fixed) / denominator
            diagnosis = "ponto_equilibrio_apenas" if margin is None else "cenario_de_contribuicao"
            if margin is not None:
                target_denominator = denominator - margin
                if market["min"] is not None:
                    # Preserve negative values: no zero clamp, even when target
                    # margin makes the target-price denominator nonpositive.
                    bounds = [Decimal(str(market[key])) * target_denominator - fixed for key in ("min", "max")]
                    max_purchase = {"min": _money(min(bounds), ROUND_FLOOR), "max": _money(max(bounds), ROUND_FLOOR)}
                if target_denominator <= 0:
                    diagnosis = "margem_nao_atendida_no_cenario"
                    missing.append("positive_target_denominator")
                else:
                    target = (cost + fixed) / target_denominator
                    if market["max"] is not None and target > Decimal(str(market["max"])):
                        diagnosis = "margem_nao_atendida_no_cenario"
                    elif market["min"] is not None and study.get("positioning"):
                        # Positioning is a rationale, NOT an automatic selector
                        # (no low/median/high strategy invented by this engine).
                        low = _money(max(target, Decimal(str(market["min"]))), ROUND_CEILING)
                        high = _money(market["max"], ROUND_FLOOR)
                        if low <= high:
                            suggested = {"min": low, "max": high}
                        else:
                            diagnosis = "margem_nao_atendida_no_cenario"
        elif available:
            diagnosis = "taxas_inviabilizam_ponto_equilibrio"
            missing.append("positive_break_even_denominator")
    return _json({"version": VERSION, "status": "scenario" if break_even is not None else "pending",
            "effective_cost": _money(cost), "cost_composition": composition,
            "costs": {"manager": _money(cost), "erp": _money(erp), "composition": composition["computed_cost"]},
            "break_even_price": _money(break_even, ROUND_CEILING), "target_margin_price": _money(target, ROUND_CEILING),
            "market_range": {**market, **{k: _money(market[k]) for k in ("min", "max", "median")}}, "suggested_study_range": suggested,
            "max_purchase_cost_range": max_purchase, "desired_margin": _json(margin),
            "source_ages": source_ages, "assumptions": assumptions, "missing": list(dict.fromkeys(missing)),
            "confidence": "baixa", "diagnosis": diagnosis, "expenses": expenses,
            "recommended_price": None, "economics_validated": False,
            "approval_ready": False, "write_enabled": False})
