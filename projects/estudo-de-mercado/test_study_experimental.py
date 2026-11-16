"""Synthetic fixtures only; manual expectations, no tariff/ERP authentication."""
import copy
import json
import unittest
from datetime import datetime, timezone, timedelta
from decimal import Decimal, localcontext

from engine.study_experimental import (EXPENSE_CODES, evaluate_study, validate_study_input,
                                       seller_identity_keys, classify_offer_channel)

AT = datetime(2026, 10, 31, 21, 25, tzinfo=timezone.utc)
OBSERVED = "2026-10-30T12:00:00+00:00"


def expense(code, basis="fixed", value=0, hypothesis=True):
    return {"code": code, "basis": basis, "value": value,
            "source": "Hipótese sintética de teste; não é tarifa real",
            "observed_at": OBSERVED, "valid_from": "2026-10-01T00:00:00+00:00",
            "valid_until": "2026-11-30T23:59:59+00:00", "hypothesis": hypothesis}


def study():
    entries = [expense(code) for code in EXPENSE_CODES]
    entries[0] = expense("commission", "percent", 0.2)
    entries[-1] = expense("fixed_fee", "fixed", 10)
    return {"desired_margin": 0.2, "positioning": "Comparar intervalo sem selecionar preço",
            "expenses": entries}


def offer(seller, price, **changes):
    value = {"seller": seller, "price": price, "marketplace": "Mercado Livre",
             "source_type": "pagina", "matched": True, "available": True,
             "conditional": False, "comparable": True, "observed_at": OBSERVED,
             "title": "Produto sintético", "match_reason": "Mesma unidade comercial sintética",
             "url": "https://produto.mercadolivre.com.br/oferta-sintetica"}
    value.update(changes)
    return value


def market(prices=(100, 120)):
    return {"channel_groups": {"ML_CLASSICO": {"offers": [offer("A", prices[0]), offer("B", prices[1])]}}}


def evaluate(cost=50, config=None, reference=None, at=AT, **item_fields):
    return evaluate_study({"cost": cost, "study": study() if config is None else config, **item_fields},
                          "ML_CLASSICO", market() if reference is None else reference, at)


class ContributionTests(unittest.TestCase):
    def test_manual_formulas_and_locked_output(self):
        r = evaluate()
        # rates=.2, fixed=10, cost=50, margin=.2:
        # BE=60/.8=75; target=60/.6=100; max buy=100*.6-10=50,120*.6-10=62.
        self.assertEqual(r["break_even_price"], 75)
        self.assertEqual(r["target_margin_price"], 100)
        self.assertEqual(r["max_purchase_cost_range"], {"min": 50, "max": 62})
        self.assertEqual(r["suggested_study_range"], {"min": 100, "max": 120})
        self.assertEqual(r["market_range"]["median"], 110)
        self.assertEqual(r["status"], "scenario")
        self.assertEqual(r["version"], "study-experimental/v2")
        self.assertIsNone(r["recommended_price"])
        for key in ("economics_validated", "approval_ready", "write_enabled"):
            self.assertIs(r[key], False)
        json.dumps(r, allow_nan=False)

    def test_absence_is_not_default_fact(self):
        self.assertIsNone(validate_study_input(None))
        self.assertEqual(validate_study_input({}), {})
        r = evaluate_study({"cost": 50}, "ML_CLASSICO", {}, AT)
        self.assertIsNone(r["expenses"])
        self.assertIsNone(r["desired_margin"])
        self.assertIsNone(r["cost_composition"]["components"])
        self.assertIsNone(r["cost_composition"]["additional_total"])
        self.assertIsNone(r["break_even_price"])
        self.assertIsNone(r["target_margin_price"])
        self.assertEqual(r["confidence"], "baixa")
        self.assertEqual(r["status"], "pending")
        self.assertEqual(r["market_range"]["distinct_sellers"], 0)

    def test_incomplete_expenses_null_all_economic_metrics(self):
        for code in EXPENSE_CODES:
            s = study()
            s["expenses"] = [e for e in s["expenses"] if e["code"] != code]
            r = evaluate(config=s)
            for field in ("break_even_price", "target_margin_price", "suggested_study_range", "max_purchase_cost_range"):
                self.assertIsNone(r[field], code)
            self.assertIn("expenses." + code, r["missing"])

    def test_missing_desired_margin_only_break_even(self):
        s = study()
        del s["desired_margin"]
        r = evaluate(config=s)
        self.assertEqual(r["break_even_price"], 75)
        self.assertIsNone(r["target_margin_price"])
        self.assertIsNone(r["suggested_study_range"])
        self.assertIsNone(r["max_purchase_cost_range"])

    def test_positioning_required_for_suggestion(self):
        s = study()
        del s["positioning"]
        r = evaluate(config=s)
        self.assertEqual(r["target_margin_price"], 100)
        self.assertIsNone(r["suggested_study_range"])
        self.assertIn("positioning", r["missing"])

    def test_explicit_documented_zeros_and_zero_margin(self):
        s = {"expenses": [expense(c) for c in EXPENSE_CODES], "desired_margin": 0,
             "positioning": "hipótese de equilíbrio"}
        r = evaluate(cost=24.68, config=s)
        self.assertEqual(r["break_even_price"], 24.68)
        self.assertEqual(r["target_margin_price"], 24.68)

    def test_missing_source_dates_hypothesis_block_even_if_zero(self):
        for key in ("source", "observed_at", "valid_from", "valid_until", "hypothesis", "basis", "value"):
            s = study()
            del s["expenses"][3][key]
            r = evaluate(config=s)
            self.assertIsNone(r["break_even_price"], key)
            self.assertIn("expenses.affiliates." + key, r["missing"])

    def test_expired_future_and_missing_reference_time(self):
        s = study()
        s["expenses"][0]["valid_until"] = "2026-10-20T00:00:00+00:00"
        self.assertIsNone(evaluate(config=s)["break_even_price"])
        s = study()
        s["expenses"][0]["observed_at"] = "2026-11-01T00:00:00+00:00"
        self.assertIsNone(evaluate(config=s)["break_even_price"])
        self.assertIsNone(evaluate(at=None)["break_even_price"])

    def test_no_weight_never_invents_shipping(self):
        r = evaluate()
        self.assertIn("shipping_weight_kg", r["missing"])
        self.assertIn("weight_source", r["missing"])
        self.assertEqual(r["break_even_price"], 75)
        self.assertEqual(next(e for e in r["expenses"] if e["code"] == "seller_shipping")["value"], 0)
        s = study()
        s["expenses"] = [e for e in s["expenses"] if e["code"] != "seller_shipping"]
        s["shipping_weight_kg"] = 1
        self.assertIsNone(evaluate(config=s)["break_even_price"])

    def test_synthetic_hypotheses_label_without_validation(self):
        r = evaluate()
        self.assertTrue(any("hipótese declarada" in v for v in r["assumptions"]))
        self.assertFalse(r["economics_validated"])
        s = study()
        for entry in s["expenses"]:
            entry["hypothesis"] = False
        self.assertFalse(evaluate(config=s)["economics_validated"])

    def test_manager_350_precedes_erp_398_75(self):
        # (350+10)/.8=450; target=360/.6=600.
        r = evaluate(cost=350, erp_cost=398.75, reference=market((500, 700)))
        self.assertEqual(r["effective_cost"], 350)
        self.assertEqual(r["costs"], {"manager": 350, "erp": 398.75, "composition": None})
        self.assertEqual(r["break_even_price"], 450)
        self.assertEqual(r["target_margin_price"], 600)
        self.assertEqual(r["suggested_study_range"], {"min": 600, "max": 700})

    def test_kit_composition_24_68_comparative_only(self):
        s = study()
        s["components"] = [{"sku": "component-1", "title": "Unidade sintética",
                            "quantity": 2, "unit_cost": 10.76, "source": "Hipótese sintética",
                            "observed_at": OBSERVED}]
        s["additional_costs"] = [{"label": "Complemento sintético", "value": 3.16,
                                 "source": "Hipótese sintética", "observed_at": OBSERVED}]
        # 2*10.76 + 3.16 = 24.68; item cost deliberately differs, no conversion.
        r = evaluate(cost=30, config=s, units_per_pack=12)
        self.assertEqual(r["cost_composition"]["components_total"], 21.52)
        self.assertEqual(r["cost_composition"]["computed_cost"], 24.68)
        self.assertTrue(r["cost_composition"]["complete"])
        self.assertEqual(r["effective_cost"], 30)
        self.assertEqual(r["target_margin_price"], 66.67)

    def test_zero_and_incomplete_components_are_unknown(self):
        for changes in ({"unit_cost": 0}, {"unit_cost": None}, {"source": ""}, {"title": ""}):
            s = study()
            component = {"sku": "X", "title": "Teste", "quantity": 1, "unit_cost": 5,
                         "source": "Hipótese", "observed_at": OBSERVED}
            component.update(changes)
            s.update(components=[component], additional_costs=[])
            r = evaluate(config=s)
            self.assertFalse(r["cost_composition"]["complete"])
            self.assertIsNone(r["cost_composition"]["components_total"])
            self.assertIsNone(r["cost_composition"]["computed_cost"])
            self.assertEqual(r["effective_cost"], 50)

    def test_composition_cannot_fill_missing_manager_cost(self):
        s = study()
        s.update(components=[{"sku": "X", "title": "Teste", "quantity": 1, "unit_cost": 5,
                              "source": "Hipótese", "observed_at": OBSERVED}], additional_costs=[])
        r = evaluate(cost=None, config=s)
        self.assertEqual(r["cost_composition"]["computed_cost"], 5)
        self.assertIsNone(r["effective_cost"])
        self.assertIsNone(r["break_even_price"])

    def test_target_above_market_and_negative_purchase_cost_preserved(self):
        s = study()
        s["expenses"][-1]["value"] = 100
        # target=(10+100)/.6=183.333; limits=100*.6-100=-40 and 120*.6-100=-28.
        r = evaluate(cost=10, config=s)
        self.assertEqual(r["target_margin_price"], 183.34)
        self.assertEqual(r["diagnosis"], "margem_nao_atendida_no_cenario")
        self.assertEqual(r["max_purchase_cost_range"], {"min": -40, "max": -28})
        self.assertIsNone(r["suggested_study_range"])

    def test_total_rates_and_margin_impossible(self):
        s = study()
        s["desired_margin"] = .9
        r = evaluate(config=s)
        self.assertEqual(r["break_even_price"], 75)
        self.assertIsNone(r["target_margin_price"])
        self.assertEqual(r["diagnosis"], "margem_nao_atendida_no_cenario")
        self.assertEqual(r["max_purchase_cost_range"], {"min": -22, "max": -20})
        s = study()
        s["expenses"][1] = expense("taxes", "percent", .8)
        self.assertIsNone(evaluate(config=s)["break_even_price"])

    def test_bands_historical_weights_and_legacy_stats_not_used(self):
        s = study()
        s["bands"] = [{"max": 100, "rate": .9}]
        r = evaluate(config=s, reference={"bands": [{"min": 10, "max": 9000}],
                     "corroborated": True, "distinct_sellers_strong": 9,
                     "item_price_only": {"min_price": 10, "max_price": 9000, "median_price": 400}})
        self.assertEqual(r["break_even_price"], 75)
        self.assertIsNone(r["market_range"]["min"])
        self.assertIsNone(r["suggested_study_range"])
        self.assertNotIn("bands", validate_study_input(s))

    def test_stable_json_and_no_input_mutation(self):
        s, m = study(), market()
        before_s, before_m = copy.deepcopy(s), copy.deepcopy(m)
        r1, r2 = evaluate(config=s, reference=m), evaluate(config=s, reference=m)
        self.assertEqual(r1, r2)
        self.assertEqual(s, before_s)
        self.assertEqual(m, before_m)
        json.dumps(r1, allow_nan=False)


class MarketTests(unittest.TestCase):
    def test_no_other_channel_or_retailer_contamination(self):
        m = market()
        m["channel_groups"]["ML_PREMIUM"] = {"offers": [offer("C", 1000), offer("D", 1200)]}
        m["channel_groups"]["ML_CLASSICO"]["offers"].extend([
            offer("Loja", 1, marketplace="Varejista"), offer("Premium", 2, channel="ML_PREMIUM")])
        r = evaluate(reference=m)
        self.assertEqual(r["market_range"], {"min": 100, "max": 120, "median": 110,
                         "distinct_sellers": 2, "channel": "ML_CLASSICO"})

    def test_one_seller_with_many_ads_not_corroboration(self):
        m = {"channel_groups": {"ML_CLASSICO": {"offers": [offer(" A  ", 100), offer("a", 120)]}}}
        self.assertEqual(evaluate(reference=m)["market_range"]["distinct_sellers"], 1)
        self.assertIsNone(evaluate(reference=m)["suggested_study_range"])

    def test_one_vote_per_seller(self):
        m = market()
        m["channel_groups"]["ML_CLASSICO"]["offers"].append(offer("a", 80))
        r = evaluate(reference=m)
        # Seller A median 90, seller B 120; pooled seller median 105.
        self.assertEqual(r["market_range"]["median"], 105)
        self.assertEqual(r["market_range"]["min"], 90)

    def test_weak_noncomparable_inactive_conditional_future_ignored(self):
        for changes in ({"source_type": "snippet"}, {"comparable": False}, {"matched": False},
                        {"available": False}, {"conditional": True}, {"observed_at": "2027-01-01T00:00:00Z"},
                        {"price": True}, {"price": float("nan")}, {"url": "https://user:secret@example.invalid/"},
                        {"title": ""}, {"match_reason": ""}):
            m = market()
            m["channel_groups"]["ML_CLASSICO"]["offers"][1].update(changes)
            self.assertIsNone(evaluate(reference=m)["market_range"]["min"], changes)

    def test_explicit_parent_aggregate_contract(self):
        group = {"strong": True, "comparable": True, "corroborated": True,
                 "observed_at": OBSERVED, "ref_time": AT.isoformat(),
                 "seller_audit": [{"seller": "A"}, {"seller": "B"}],
                 "item_price_only": {"min_price": 100, "max_price": 120,
                                     "median_price": 110, "distinct_sellers": 2}}
        m = {"channel_groups": {"ML_CLASSICO": group}}
        self.assertEqual(evaluate(reference=m)["market_range"]["median"], 110)
        for flag in ("strong", "comparable", "corroborated"):
            broken = copy.deepcopy(m)
            del broken["channel_groups"]["ML_CLASSICO"][flag]
            self.assertIsNone(evaluate(reference=broken)["market_range"]["min"])

    def test_retail_channel_does_not_accept_ml(self):
        group = {"offers": [offer("A", 100, marketplace="Varejista", url="https://example.invalid/oferta"), offer("B", 120)]}
        r = evaluate_study({"cost": 50, "study": study()}, "VAREJISTA",
                           {"channel_groups": {"VAREJISTA": group}}, AT)
        self.assertEqual(r["market_range"]["distinct_sellers"], 1)
        self.assertIsNone(r["market_range"]["min"])

    def test_list_groups_and_conflicting_groups(self):
        group = {"channel": "ML_CLASSICO", "offers": [offer("A", 100), offer("B", 120)]}
        self.assertEqual(evaluate(reference={"channel_groups": [group]})["market_range"]["min"], 100)
        self.assertIsNone(evaluate(reference={"channel_groups": [group, group]})["market_range"]["min"])


class ConservativeRoundingTests(unittest.TestCase):
    def zero_study(self, margin=0, fixed=0):
        s = {"expenses": [expense(c) for c in EXPENSE_CODES], "desired_margin": margin,
             "positioning": "Fronteira sintética"}
        s["expenses"][-1]["value"] = fixed
        return s

    def test_decimal_required_price_boundary_and_descriptive_half_up(self):
        # No rates/fixed: exact required 10.004 -> conservative cent 10.01.
        r = evaluate(cost=Decimal("10.004"), config=self.zero_study(),
                     reference=market((Decimal("10.004"), Decimal("10.05"))))
        self.assertEqual(r["break_even_price"], 10.01)
        self.assertEqual(r["target_margin_price"], 10.01)
        self.assertEqual(r["suggested_study_range"], {"min": 10.01, "max": 10.05})
        self.assertEqual(r["effective_cost"], 10.00)  # descriptive, never a floor
        self.assertEqual(r["market_range"]["min"], 10.00)

    def test_decimal_purchase_boundary_and_negative_floor(self):
        # 10.01*.5=5.005, 10.05*.5=5.025 -> 5.00 and 5.02 (not HALF_UP).
        r = evaluate(cost=1, config=self.zero_study(Decimal(".5")),
                     reference=market((Decimal("10.01"), Decimal("10.05"))))
        self.assertEqual(r["max_purchase_cost_range"], {"min": 5.00, "max": 5.02})
        # Subtract fixed 10: -4.995 and -4.975 -> -5.00 and -4.98.
        r = evaluate(cost=1, config=self.zero_study(Decimal(".5"), 10),
                     reference=market((Decimal("10.01"), Decimal("10.05"))))
        self.assertEqual(r["max_purchase_cost_range"], {"min": -5.00, "max": -4.98})

    def test_large_prices_keep_serialized_conservative_direction(self):
        # Tiny positive denominator: JSON cannot represent each cent at this
        # magnitude. The serialized price must still never go below the floor.
        with localcontext() as ctx:
            ctx.prec = 80
            for cost in (Decimal("123456789012.345678901234567890"),
                         Decimal("123456789012.345688901234567890")):
                s = self.zero_study()
                s["expenses"][0] = expense("commission", "percent", Decimal(".999999999999999999"))
                r = evaluate(cost=cost, config=s)
                exact = cost / Decimal(".000000000000000001")
                self.assertGreaterEqual(Decimal(str(r["break_even_price"])), exact)
                self.assertGreaterEqual(Decimal(str(r["target_margin_price"])), exact)
                json.dumps(r, allow_nan=False)

    def test_no_cent_price_inside_narrow_market(self):
        r = evaluate(cost=Decimal("10.004"), config=self.zero_study(),
                     reference=market((Decimal("10.004"), Decimal("10.005"))))
        self.assertIsNone(r["suggested_study_range"])
        self.assertEqual(r["diagnosis"], "margem_nao_atendida_no_cenario")

    def test_conservative_properties_decimal_grid(self):
        with localcontext() as ctx:
            ctx.prec = 80
            for cost in (Decimal(".001"), Decimal("10.004"), Decimal("10.005"), Decimal("27.999")):
                for rate in (Decimal(0), Decimal(".123"), Decimal(".2")):
                    for margin in (Decimal(0), Decimal(".25"), Decimal(".9")):
                        for fixed in (Decimal(0), Decimal(".005"), Decimal("50.003")):
                            s = self.zero_study(margin, fixed)
                            s["expenses"][0] = expense("commission", "percent", rate)
                            low, high = Decimal("10.01"), Decimal("100.055")
                            r = evaluate(cost=cost, config=s, reference=market((low, high)))
                            be = (cost + fixed) / (1 - rate)
                            got = Decimal(str(r["break_even_price"]))
                            self.assertGreaterEqual(got, be)
                            self.assertLess(got - be, Decimal(".01"))
                            d = 1 - rate - margin
                            exact_bounds = sorted((low*d-fixed, high*d-fixed))
                            for key, exact in zip(("min", "max"), exact_bounds):
                                got = Decimal(str(r["max_purchase_cost_range"][key]))
                                self.assertLessEqual(got, exact)
                                self.assertLess(exact - got, Decimal(".01"))
                            if d > 0:
                                target = (cost + fixed) / d
                                got = Decimal(str(r["target_margin_price"]))
                                self.assertGreaterEqual(got, target)
                                self.assertLess(got-target, Decimal(".01"))
                                if r["suggested_study_range"]:
                                    bounds = r["suggested_study_range"]
                                    self.assertGreaterEqual(Decimal(str(bounds["min"])), max(target, low))
                                    self.assertLessEqual(Decimal(str(bounds["max"])), high)
                                    self.assertLessEqual(bounds["min"], bounds["max"])
                            else:
                                self.assertIsNone(r["target_margin_price"])


class IdentityAndTemporalTests(unittest.TestCase):
    def test_id_plus_matching_name_cannot_corroborate(self):
        offers = [offer(" Loja X ", 100, seller_id="mlb-1"), offer("loja  x", 120)]
        before = copy.deepcopy(offers)
        keys = seller_identity_keys(offers)
        self.assertEqual(keys[0], keys[1])
        self.assertEqual(offers, before)
        r = evaluate(reference={"channel": "ML_CLASSICO", "offers": offers})
        self.assertEqual(r["market_range"]["distinct_sellers"], 1)
        self.assertIsNone(r["suggested_study_range"])

    def test_transitive_ambiguous_names_conservatively_merge(self):
        offers = [offer("X", 100, seller_id="1"), offer("Y", 101, seller_id="1"),
                  offer("Y", 102, seller_id="2"), offer("X", 103)]
        keys = seller_identity_keys(offers)
        self.assertEqual(len(set(keys)), 1)
        self.assertEqual(keys, list(reversed(seller_identity_keys(list(reversed(offers))))))

    def test_invalid_explicit_ids_do_not_fall_back_or_crash(self):
        for invalid in (None, 123, True, "", "   ", "X"*501, [], {}):
            offers = [offer("A", 100), offer("B", 120, seller_id=invalid)]
            self.assertEqual(seller_identity_keys(offers)[1], None)
            r = evaluate(reference={"channel": "ML_CLASSICO", "offers": offers})
            self.assertEqual(r["market_range"]["distinct_sellers"], 1)
        self.assertEqual(seller_identity_keys([None, {}, {"seller_id": "ID"}]), [None, None, "id:id"])
        self.assertIsNotNone(seller_identity_keys([{"seller_id": "X"*500}])[0])
        with self.assertRaises(ValueError):
            seller_identity_keys({})

    def test_public_classifier_genuine_hosts_and_conflicts(self):
        cases = [
            ("ML", "https://mercadolivre.com.br/p", "mercado_livre"),
            ("mercado_livre", "https://produto.mercadolivre.com.br/p", "mercado_livre"),
            ("ML", "https://mercadolivre.com.br.evil.invalid/p", None),
            ("ML", "https://evilmercadolivre.com.br/p", None),
            ("ML", "https://amazon.com.br/p", None),
            ("Amazon", "https://mercadolivre.com.br/p", None),
            ("Shopee", "https://mercadolivre.com.br/p", None),
            ("ML", "https://example.invalid/p", None),
            ("Shopee", "https://shopee.com.br/p", "outras_plataformas"),
            ("Amazon", "https://www.amazon.com.br/p", "outras_plataformas"),
            ("Amazon", "https://shopee.com.br/p", None),
            ("Varejista", "https://example.invalid/p", "lojas_proprias"),
            ("ML", "http://mercadolivre.com.br/p", None),
            ("ML", "https://user:secret@mercadolivre.com.br/p", None),
            ("ML", "https://mercadolivre.com.br:bad/p", None),
        ]
        for label, url, expected in cases:
            with self.subTest(label=label, url=url):
                self.assertEqual(classify_offer_channel({"marketplace": label, "url": url}), expected)
        self.assertIsNone(classify_offer_channel(None))

    def test_conflicting_ml_offers_cannot_enable_market(self):
        for label, host in (("ML", "amazon.com.br"), ("Shopee", "mercadolivre.com.br"),
                            ("ML", "mercadolivre.com.br.evil.invalid")):
            offers = [offer("A", 100, marketplace=label, url="https://"+host+"/p"),
                      offer("B", 120, marketplace=label, url="https://"+host+"/p")]
            r = evaluate(reference={"channel": "ML_CLASSICO", "offers": offers})
            self.assertEqual(r["market_range"]["distinct_sellers"], 0)
            self.assertIsNone(r["market_range"]["median"])

    def test_shopee_never_accepts_amazon(self):
        offers = [offer("A", 100, marketplace="Shopee", url="https://shopee.com.br/p"),
                  offer("B", 120, marketplace="Amazon", url="https://amazon.com.br/p")]
        r = evaluate_study({"cost": 50, "study": study()}, "SHOPEE_V2",
                           {"channel": "SHOPEE_V2", "offers": offers}, AT)
        self.assertEqual(r["market_range"]["distinct_sellers"], 1)
        offers[1].update(marketplace="Shopee", url="https://shopee.com.br/p")
        r = evaluate_study({"cost": 50, "study": study()}, "SHOPEE_V2",
                           {"channel": "SHOPEE_V2", "offers": offers}, AT)
        self.assertEqual(r["market_range"]["distinct_sellers"], 2)

    def test_direct_market_age_boundary_and_missing_reference(self):
        for delta, accepted in ((timedelta(hours=48), True),
                                (timedelta(hours=48, microseconds=1), False),
                                (timedelta(days=30), False),
                                (timedelta(microseconds=-1), False)):
            offers = [offer("A", 100, observed_at=(AT-delta).isoformat()),
                      offer("B", 120, observed_at=(AT-delta).isoformat())]
            m = {"channel": "ML_CLASSICO", "offers": offers}
            self.assertEqual(evaluate(reference=m)["market_range"]["min"] is not None, accepted)
        self.assertIsNone(evaluate(at=None)["market_range"]["min"])

    def aggregate(self):
        return {"channel": "ML_CLASSICO", "strong": True, "comparable": True,
                "corroborated": True, "observed_at": OBSERVED, "ref_time": AT.isoformat(),
                "seller_audit": [{"seller_id": "1", "seller": "A"}, {"seller": "B"}],
                "item_price_only": {"min_price": 100, "max_price": 120,
                                    "median_price": 110, "distinct_sellers": 2}}

    def test_aggregate_requires_time_and_identity_audit(self):
        m = self.aggregate()
        self.assertEqual(evaluate(reference=m)["market_range"]["median"], 110)
        for field in ("observed_at", "ref_time", "seller_audit"):
            broken = copy.deepcopy(m)
            del broken[field]
            self.assertIsNone(evaluate(reference=broken)["market_range"]["min"])
        for field in ("observed_at", "ref_time"):
            for value in (None, "not-date", "2026-10-31", (AT+timedelta(days=1)).isoformat(),
                          (AT-timedelta(days=30)).isoformat()):
                broken = copy.deepcopy(m)
                broken[field] = value
                self.assertIsNone(evaluate(reference=broken)["market_range"]["min"])
        self.assertIsNone(evaluate(reference=m, at=None)["market_range"]["min"])
        for audit in ([], [{"seller": "A", "seller_id": "1"}, {"seller": "A"}],
                      [{"seller_id": 123}, {"seller": "B"}], [{"seller": "A"}]):
            broken = copy.deepcopy(m)
            broken["seller_audit"] = audit
            self.assertIsNone(evaluate(reference=broken)["market_range"]["min"])

    def test_old_valid_financial_sources_have_age_not_arbitrary_expiry(self):
        s = study()
        old = (AT-timedelta(days=900)).isoformat()
        for entry in s["expenses"]:
            entry["observed_at"] = old
            entry["hypothesis"] = False  # declared law still not authenticated
        s.update(components=[{"sku": "X", "title": "Teste", "quantity": 1, "unit_cost": 50,
                              "source": "Hipótese", "observed_at": old}], additional_costs=[])
        r = evaluate(config=s, cost_recorded_at=old, erp_cost_observed_at=old)
        self.assertEqual(r["break_even_price"], 75)
        self.assertTrue(r["cost_composition"]["complete"])
        for key in ("item.cost_recorded_at", "item.erp_cost_observed_at", "expenses.0.observed_at",
                    "components.0.observed_at"):
            self.assertEqual(r["source_ages"][key]["age_hours"], 21600)
            self.assertEqual(r["source_ages"][key]["state"], "observed")
            self.assertIsNone(r["source_ages"][key]["refresh_policy"])
        self.assertTrue(any("não há política de atualização financeira" in a for a in r["assumptions"]))
        self.assertFalse(r["economics_validated"])

    def test_future_cost_weight_and_invalid_cost_dates_signaled(self):
        future = (AT+timedelta(days=10)).isoformat()
        s = study()
        s["weight_observed_at"] = future
        r = evaluate(config=s, cost_recorded_at=future, erp_cost_observed_at="bad-date")
        self.assertIn("item.cost_recorded_at_future", r["missing"])
        self.assertIn("item.erp_cost_observed_at_invalid", r["missing"])
        self.assertIn("weight_observed_at_future", r["missing"])
        self.assertEqual(r["source_ages"]["item.cost_recorded_at"]["age_hours"], -240)
        # No fallback from item.observed_at to cost; absent cost date stays absent.
        r = evaluate(observed_at=OBSERVED)
        self.assertEqual(r["source_ages"]["item.cost_recorded_at"]["state"], "missing")

    def test_complete_composition_divergence_without_invented_extras(self):
        s = study()
        s.update(components=[{"sku": "X", "title": "Teste", "quantity": 1, "unit_cost": Decimal("10.004"),
                              "source": "Hipótese", "observed_at": OBSERVED}], additional_costs=[])
        r = evaluate(cost=Decimal("10.003"), config=s)
        # Display rounds both to 10.00, but exact composition diverges.
        self.assertTrue(any("Composição completa diverge" in a for a in r["assumptions"]))
        self.assertEqual(r["cost_composition"]["additional_total"], 0)
        r = evaluate(cost=Decimal("10.004"), config=s)
        self.assertFalse(any("Composição completa diverge" in a for a in r["assumptions"]))
        del s["additional_costs"]
        r = evaluate(cost=50, config=s)
        self.assertFalse(any("Composição completa diverge" in a for a in r["assumptions"]))


class ValidationTests(unittest.TestCase):
    def test_invalid_types_finiteness_and_percent_bounds(self):
        for value in (True, False, float("nan"), float("inf"), -1, 1, "0.2", [], {}):
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_study_input({"desired_margin": value})
        for value in (True, float("inf"), -1, "50"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                evaluate(cost=value)
        for value in (True, float("nan"), -1, 1):
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_study_input({"expenses": [expense("commission", "percent", value)]})

    def test_duplicates_unknown_codes_shipping_percent(self):
        for entries in ([expense("ads"), expense("ads")], [expense("unknown")],
                        [expense("seller_shipping", "percent", .1)], [expense("ads", "unknown")]):
            with self.assertRaises(ValueError):
                validate_study_input({"expenses": entries})

    def test_text_list_and_component_quantity_limits(self):
        for s in ({"positioning": "X" * 501}, {"components": [{}] * 31},
                  {"expenses": "invalid"}, {"additional_costs": [True]},
                  {"components": [{"quantity": 0}]}, {"components": [{"quantity": True}]},
                  {"shipping_weight_kg": 0}, {"package_dimensions_cm": {"width": -1}}):
            with self.assertRaises(ValueError):
                validate_study_input(s)

    def test_aware_dates_required_and_reversed_validity_rejected(self):
        for value in (datetime(2026, 10, 1), "2026-10-01", "not-date", True):
            with self.assertRaises(ValueError):
                validate_study_input({"weight_observed_at": value})
        with self.assertRaises(ValueError):
            evaluate(at=datetime(2026, 10, 1))
        s = study()
        s["expenses"][0]["valid_from"] = "2027-01-01T00:00:00Z"
        with self.assertRaises(ValueError):
            validate_study_input(s)
        self.assertEqual(validate_study_input({"weight_observed_at": AT})["weight_observed_at"], AT.isoformat())

    def test_error_does_not_echo_payload(self):
        payload = "password=DO-NOT-ECHO"
        with self.assertRaises(ValueError) as caught:
            validate_study_input({"expenses": [{"code": payload}]})
        self.assertNotIn(payload, str(caught.exception))

    def test_decimal_precision_and_safe_json(self):
        s = study()
        s["desired_margin"] = Decimal("0.200000000000000001")
        normalized = validate_study_input(s)
        self.assertEqual(normalized["desired_margin"], Decimal("0.200000000000000001"))
        json.dumps(evaluate(config=s), allow_nan=False)


if __name__ == "__main__":
    unittest.main()
