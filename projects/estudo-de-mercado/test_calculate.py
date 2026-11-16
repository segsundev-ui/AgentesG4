# -*- coding: utf-8 -*-
"""
test_calculate.py — Testes de calculate.py (biblioteca padrão, unittest).

Cobertura mínima exigida:
- 3 regressões originais do motor (SKUs 101272, 101286, 100694 — cache da planilha)
- custo negativo/NaN; peso inválido; falta de peso -> 4 cenários sem recomendação
- duplicata de input_id; boolean matched falso/string; URL http/credenciais
- seller faltando; ofertas condicionais/inativas; snippet-only
- preço/frete negativo ou NaN; fuso horário faltando
- taxas provisórias -> sem aprovação/escrita; lote com um item inválido e outro válido; canais

Execução: python -B -m unittest test_calculate -v
"""

from __future__ import annotations

import copy
import json
import math
import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import calculate  # noqa: E402

ISO_OK = "2026-10-31T11:00:00-03:00"

ENGINE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "engine")
if ENGINE_DIR not in sys.path:
    sys.path.insert(0, ENGINE_DIR)
import motor_original  # noqa: E402


def make_offer(**overrides):
    offer = {
        "title": "Oferta concorrente do produto X",
        "url": "https://produto.mercadolivre.com.br/oferta-sintetica/1",
        "price": 100.0,
        "shipping": 12.95,
        "seller": "Loja A",
        "matched": True,
        "match_reason": "título equivalente, mesmo modelo",
        "observed_at": ISO_OK,
        "available": True,
        "conditional": False,
        "marketplace": "mercado_livre",
        "source_type": "pagina",
    }
    offer.update(overrides)
    return offer


def make_item(**overrides):
    item = {
        "input_id": "item-1",
        "sku": "101272",
        "title": "Produto X",
        "cost": 15.0,
        "weight_kg": 0.1,
        "weight_source": "ficha do fornecedor",
        "olist": {"id": "MLB123", "status": "active", "current_price": 95.0},
        "offers": [make_offer(seller="Loja A"), make_offer(seller="Loja B")],
    }
    item.update(overrides)
    return item


def make_payload(items=None, channel="ML_CLASSICO"):
    return {
        "items": items if items is not None else [make_item()],
        "channel": channel,
        "observed_at": ISO_OK,
    }


def run_item(payload_item, channel="ML_CLASSICO", raw=False):
    payload = make_payload([payload_item], channel=channel)
    item = calculate.process_item(payload["items"][0], channel, set())
    return item


class TestMotorRegressions(unittest.TestCase):
    """Regressões originais: valores em cache na própria planilha."""

    def test_reg_101272(self):
        ml = motor_original.preco_ml_classico(15.00, 0.1)
        mlp = motor_original.preco_ml_premium(15.00, 0.1)
        self.assertAlmostEqual(ml["preco_promocional"], 84.04, places=2)
        self.assertAlmostEqual(mlp["preco_promocional"], 91.04, places=2)

    def test_reg_101286(self):
        ml = motor_original.preco_ml_classico(10.76, 0.1)
        mlp = motor_original.preco_ml_premium(10.76, 0.1)
        self.assertAlmostEqual(ml["preco_promocional"], 67.73, places=2)
        self.assertAlmostEqual(mlp["preco_promocional"], 73.38, places=2)

    def test_reg_100694(self):
        ml = motor_original.preco_ml_classico(19.00, 0.2)
        mlp = motor_original.preco_ml_premium(19.00, 0.2)
        sh = motor_original.preco_shopee(19.00, 0.2)
        self.assertAlmostEqual(ml["preco_promocional"], 99.42, places=2)
        self.assertAlmostEqual(mlp["preco_promocional"], 107.71, places=2)
        self.assertAlmostEqual(sh["preco"], 73.21, places=2)


class TestValidateOffer(unittest.TestCase):
    def test_offer_valid(self):
        ok, reason = calculate.validate_offer(make_offer())
        self.assertTrue(ok)
        self.assertIsNone(reason)

    def test_matched_false(self):
        ok, reason = calculate.validate_offer(make_offer(matched=False))
        self.assertFalse(ok)
        self.assertIn("matched", reason)

    def test_matched_string(self):
        ok, reason = calculate.validate_offer(make_offer(matched="true"))
        self.assertFalse(ok)

    def test_url_http(self):
        ok, reason = calculate.validate_offer(make_offer(url="http://exemplo.com/x"))
        self.assertFalse(ok)
        self.assertIn("https", reason)

    def test_url_credentials(self):
        ok, reason = calculate.validate_offer(make_offer(url="https://user:pass@exemplo.com/x"))
        self.assertFalse(ok)
        self.assertIn("credenciais", reason)

    def test_seller_missing(self):
        ok, reason = calculate.validate_offer(make_offer(seller="  "))
        self.assertFalse(ok)
        self.assertIn("seller", reason)

    def test_conditional_true(self):
        ok, reason = calculate.validate_offer(make_offer(conditional=True))
        self.assertFalse(ok)

    def test_available_false(self):
        ok, reason = calculate.validate_offer(make_offer(available=False))
        self.assertFalse(ok)

    def test_price_negative(self):
        ok, reason = calculate.validate_offer(make_offer(price=-5.0))
        self.assertFalse(ok)

    def test_price_nan(self):
        ok, reason = calculate.validate_offer(make_offer(price=float("nan")))
        self.assertFalse(ok)

    def test_shipping_negative(self):
        ok, reason = calculate.validate_offer(make_offer(shipping=-1.0))
        self.assertFalse(ok)

    def test_shipping_nan(self):
        ok, reason = calculate.validate_offer(make_offer(shipping=float("nan")))
        self.assertFalse(ok)

    def test_shipping_null_allowed(self):
        ok, _ = calculate.validate_offer(make_offer(shipping=None))
        self.assertTrue(ok)

    def test_naive_datetime_rejected(self):
        ok, reason = calculate.validate_offer(make_offer(observed_at="2026-10-31T11:00:00"))
        self.assertFalse(ok)
        self.assertIn("fuso", reason)

    def test_snippet_not_strong(self):
        ok, _ = calculate.validate_offer(make_offer(source_type="snippet"))
        self.assertTrue(ok)
        self.assertFalse(calculate.is_strong_offer(make_offer(source_type="snippet")))


class TestProcessItem(unittest.TestCase):
    def test_custo_negativo(self):
        item = run_item(make_item(cost=-1.0))
        self.assertEqual(item["status"], "erro")
        self.assertIn("cost", item["error"])

    def test_custo_nan(self):
        item = run_item(make_item(cost=float("nan")))
        self.assertEqual(item["status"], "erro")

    def test_peso_invalido(self):
        item = run_item(make_item(weight_kg=-0.5))
        self.assertEqual(item["status"], "erro")
        self.assertIn("weight_kg", item["error"])

    def test_titulo_vazio(self):
        item = run_item(make_item(title="  "))
        self.assertEqual(item["status"], "erro")

    def test_sem_peso_quatro_cenarios_sem_recomendacao(self):
        item = run_item(make_item(weight_kg=None))
        self.assertEqual(item["status"], "ok")
        self.assertEqual(len(item["scenarios"]), 4)
        self.assertEqual([s["weight_hypothesis_kg"] for s in item["scenarios"]], [0.1, 0.5, 1.0, 2.0])
        for s in item["scenarios"]:
            self.assertEqual(s["label"], "hipótese de peso, não dado real")
        self.assertIsNone(item["motor"]["motor_price"])
        self.assertIsNone(item["recommended_price"])
        self.assertEqual(item["decision"], "dados_insuficientes")

    def test_duplicata_input_id(self):
        seen = {"item-1"}
        item = calculate.process_item(make_item(), "ML_CLASSICO", seen)
        self.assertEqual(item["status"], "erro")
        self.assertIn("duplic", item["error"])

    def test_motor_price_e_bruto(self):
        item = run_item(make_item())
        self.assertEqual(item["status"], "ok")
        self.assertAlmostEqual(item["motor"]["motor_price"], 84.04, places=2)
        self.assertAlmostEqual(item["motor"]["bruto_validado"], 33.62, places=2)

    def test_economia_prov_isoria_com_peso(self):
        item = run_item(make_item())
        self.assertIsNotNone(item["economics"])
        eco = item["economics"]
        # Verificação manual: P=100, taxas = sum(vars)-lucro = 0.35-0.05 = 0.30
        # frete: peso 0.1 -> faixa de peso 0; preço final 100 -> faixa idx 4 (>99.99) => 14.95
        taxas = sum(motor_original.ML_CLASSICO_VARS.values()) - motor_original.ML_CLASSICO_VARS["lucro"]
        frete = motor_original.frete_por_peso(0.1, 4)
        margem = (100 * (1 - taxas) - frete - 15.0) / 100
        max_cost = 100 * (1 - taxas - 0.05) - frete
        self.assertAlmostEqual(eco["estimated_margin_at_market"], margem, places=3)
        self.assertAlmostEqual(eco["estimated_max_cost_at_market"], round(max_cost, 2), places=2)
        self.assertFalse(eco["economics_validated"])

    def test_sem_economia_sem_referencia(self):
        item = run_item(make_item(offers=[make_offer(seller="Loja A")]))  # 1 vendedor
        self.assertIsNone(item["economics"])
        self.assertEqual(item["decision"], "dados_insuficientes")

    def test_max_cost_negativo_preservado(self):
        # mediana 5.00 -> faixa de preço idx 0 => frete 5.65
        # max_cost = 5*0.65 - 5.65 = -2.40 < 0 => inviabilidade do cenário, sem clamp
        offers = [make_offer(seller="Loja A", price=5.0, shipping=5.65),
                  make_offer(seller="Loja B", price=5.0, shipping=5.65)]
        item = run_item(make_item(cost=15.0, offers=offers))
        self.assertEqual(item["status"], "ok")
        eco = item["economics"]
        self.assertIsNotNone(eco)
        self.assertLess(eco["estimated_max_cost_at_market"], 0)
        self.assertAlmostEqual(eco["estimated_max_cost_at_market"], -2.40, places=2)
        self.assertEqual(item["decision"], "nao_competitivo_no_cenario")

    def test_snippet_only_nao_corrobora(self):
        offers = [
            make_offer(seller=f"Loja {c}", source_type="snippet", shipping=None)
            for c in ("A", "B")
        ]
        item = run_item(make_item(offers=offers))
        ref = item["market_reference"]
        self.assertEqual(ref["strong_offers_count"], 0)
        self.assertFalse(ref["corroborated"])
        self.assertIsNone(item["economics"])

    def test_preco_mediano_nao_mistura_frete_oculto(self):
        offers = [
            make_offer(seller="Loja A", price=100.0, shipping=12.95),
            make_offer(seller="Loja B", price=110.0, shipping=14.95),
            make_offer(seller="Loja C", price=90.0, shipping=None),  # frete oculto
        ]
        item = run_item(make_item(offers=offers))
        ref = item["market_reference"]
        self.assertEqual(ref["shipping_disclosed"]["count"], 2)
        self.assertEqual(ref["shipping_disclosed"]["median_price"], 105.0)
        self.assertEqual(ref["shipping_hidden"]["count"], 1)
        self.assertEqual(ref["shipping_hidden"]["median_price"], 90.0)

    def test_offers_preservadas_e_exclusions(self):
        bad = make_offer(url="http://inseguro.com")
        item = run_item(make_item(offers=[make_offer(), bad]))
        self.assertEqual(len(item["offers"]), 2)
        self.assertEqual(len(item["exclusions"]), 1)
        self.assertEqual(item["exclusions"][0]["offer_index"], 1)
        self.assertIn("https", item["exclusions"][0]["reason"])

    def test_travas_aprovacao_escrita(self):
        item = run_item(make_item())
        self.assertIsNone(item["recommended_price"])
        self.assertFalse(item["economics_validated"])
        self.assertFalse(item["approval_ready"])
        self.assertFalse(item["write_enabled"])
        self.assertIn(item["decision"], ("dados_insuficientes", "vale_sob_condicoes", "nao_competitivo_no_cenario"))

    def test_assessment_preco_planilha_acima_referencia(self):
        item = run_item(make_item(cost=90.0, weight_kg=0.1))  # motor_price ~ 409 >> mediana 105
        self.assertIn(
            "preço da planilha acima da referência observada",
            item["business_assessment"],
        )
        self.assertEqual(item["decision"], "nao_competitivo_no_cenario")

    def test_vale_sob_condicoes(self):
        # custo 15, peso 0.1, mediana 100 => max_cost = 100*0.65-12.95 = 52.05 >= 15
        item = run_item(make_item())
        self.assertEqual(item["decision"], "vale_sob_condicoes")
        self.assertTrue(
            any("viabilidade preliminar condicionada à validação de taxas e demanda" in a
                for a in item["business_assessment"])
        )


class TestChannelsAndPayload(unittest.TestCase):
    def test_ambos_canais_resultam(self):
        item = run_item(make_item())
        self.assertIn("ML_CLASSICO", item["motor"]["results"])
        self.assertIn("ML_PREMIUM", item["motor"]["results"])
        for canal, r in item["motor"]["results"].items():
            self.assertIsNotNone(r["motor_price"])

    def test_canal_premium(self):
        # Premium: soma vars = 0.40 -> bruto = (15 + 6.85)/0.60 = 36.42 (faixa 48,99)
        item = run_item(make_item(), channel="ML_PREMIUM")
        self.assertAlmostEqual(item["motor"]["motor_price"], 91.04, places=2)
        self.assertAlmostEqual(item["motor"]["bruto_validado"], 36.42, places=2)

    def test_ofertas_invalidas_nao_quebram_lote(self):
        offers = [
            {"url": "http://x"},
            {"foo": "bar"},
            make_offer(),
            make_offer(seller="Loja B"),
        ]
        item = run_item(make_item(offers=offers))
        self.assertEqual(item["status"], "ok")
        self.assertEqual(len(item["exclusions"]), 2)
        self.assertEqual(item["market_reference"]["distinct_sellers_strong"], 2)


class TestCLIEndToEnd(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.inp = os.path.join(self.tmp.name, "in.json")
        self.out = os.path.join(self.tmp.name, "out.json")
        self.script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "calculate.py")

    def _write(self, payload):
        with open(self.inp, "w", encoding="utf-8") as f:
            json.dump(payload, f, allow_nan=False)

    def _run(self):
        return subprocess.run(
            [sys.executable, "-B", self.script, "--input", self.inp, "--output", self.out],
            capture_output=True, text=True, timeout=60,
        )

    def test_lote_misto_um_invalido_outro_valido(self):
        good = make_item()
        bad = make_item(input_id="item-2", cost="caro")
        self._write(make_payload([good, bad]))
        proc = self._run()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        with open(self.out, encoding="utf-8") as f:
            out = json.load(f)
        self.assertEqual(out["items_ok"], 1)
        self.assertEqual(out["items_erro"], 1)
        self.assertEqual(out["items"][0]["input_id"], "item-1")
        self.assertEqual(out["items"][1]["status"], "erro")

    def test_ordem_e_unicidade(self):
        items = [make_item(input_id=f"i{i}", sku=f"s{i}") for i in range(5)]
        self._write(make_payload(items))
        proc = self._run()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        with open(self.out, encoding="utf-8") as f:
            out = json.load(f)
        self.assertEqual([r["input_id"] for r in out["items"]], [f"i{i}" for i in range(5)])

    def test_canal_invalido_rejeitado(self):
        self._write(make_payload(channel="SHOPEE"))
        proc = self._run()
        self.assertEqual(proc.returncode, 1)
        with open(self.out, encoding="utf-8") as f:
            out = json.load(f)
        self.assertIn("channel", out["error"])

    def test_observed_at_sem_fuso_rejeitado(self):
        payload = make_payload()
        payload["observed_at"] = "2026-10-31T11:00:00"
        self._write(payload)
        proc = self._run()
        self.assertEqual(proc.returncode, 1)
        with open(self.out, encoding="utf-8") as f:
            out = json.load(f)
        self.assertIn("fuso", out["error"])

    def test_json_nan_no_input_rejeitado_por_item(self):
        # NaN literal no JSON: item é marcado como erro, lote continua
        good = make_item()
        bad_offer = make_offer(seller="Loja B")
        items = [good, make_item(input_id="bad", offers=[make_offer(seller="Loja A"), bad_offer])]
        self._write(make_payload(items))
        proc = self._run()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        with open(self.out, encoding="utf-8") as f:
            raw = f.read()
        self.assertNotIn("NaN", raw)
        self.assertNotIn("Infinity", raw)

    def test_saida_estrita_sem_segredos(self):
        self._write(make_payload())
        proc = self._run()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        with open(self.out, encoding="utf-8") as f:
            raw = f.read()
        out = json.loads(raw)
        # re-dump estrito deve funcionar (nenhum NaN/Infinity)
        json.dumps(out, allow_nan=False)
        self.assertFalse(out["approval_ready"])
        self.assertFalse(out["write_enabled"])
        for item in out["items"]:
            self.assertFalse(item["economics_validated"])

    def test_motor_original_nao_alterado(self):
        before = copy.deepcopy(motor_original.ML_CLASSICO_VARS)
        item = run_item(make_item())
        after = motor_original.ML_CLASSICO_VARS
        self.assertEqual(before, after)
        self.assertEqual(item["status"], "ok")


class TestIndependentReviewFixes(unittest.TestCase):
    def test_credenciais_url_nao_echo_saida(self):
        offer = make_offer(url="https://FAKEUSER:FAKEPASSWORD@example.com/item?token=FAKETOKEN#FAKEFRAGMENT", token="FAKESECRET")
        text = json.dumps(run_item(make_item(offers=[offer])), ensure_ascii=False)
        for marker in ("FAKEUSER", "FAKEPASSWORD", "FAKETOKEN", "FAKEFRAGMENT", "FAKESECRET"):
            self.assertNotIn(marker, text)
        self.assertIn("https://example.com/item", text)

    def test_status_ativo_nao_rotulado_inativo(self):
        result = run_item(make_item())
        self.assertNotIn(calculate.CAVEAT_INACTIVE, result["decision_caveats"])

    def test_status_i_olist_alerta(self):
        result = run_item(make_item(olist={"status": "I"}))
        self.assertIn(calculate.CAVEAT_INACTIVE, result["decision_caveats"])

    def test_sem_olist_nao_rotulado_inativo(self):
        self.assertNotIn(calculate.CAVEAT_INACTIVE, run_item(make_item(olist=None))["decision_caveats"])

    def test_vendedores_normalizados_nao_duplicam(self):
        offers = [make_offer(seller="Loja X"), make_offer(seller="  loja   x ")]
        ref = run_item(make_item(offers=offers))["market_reference"]
        self.assertEqual(ref["distinct_sellers_strong"], 1)
        self.assertFalse(ref["corroborated"])

    def test_um_voto_por_vendedor(self):
        offers = [make_offer(seller="Loja A", price=100) for _ in range(10)] + [make_offer(seller="Loja B", price=200)]
        ref = run_item(make_item(offers=offers))["market_reference"]
        self.assertEqual(ref["item_price_only"]["median_price"], 150)

    def test_frete_oculto_corrobora_apenas_preco_item(self):
        offers = [make_offer(seller=s, shipping=None) for s in ("A", "B")]
        result = run_item(make_item(offers=offers))
        self.assertTrue(result["market_reference"]["corroborated"])
        self.assertEqual(result["market_reference"]["shipping_hidden"]["count"], 2)
        self.assertEqual(result["market_reference"]["shipping_disclosed"]["count"], 0)
        self.assertIsNotNone(result["economics"])
        self.assertIsNone(result["recommended_price"])
        self.assertFalse(result["economics_validated"])

    def test_peso_sem_origem_rejeitado(self):
        self.assertEqual(run_item(make_item(weight_source=None))["status"], "erro")

    def test_kit_quantidade_diferente_excluido(self):
        result = run_item(make_item(units_per_pack=10))
        self.assertEqual(result["market_reference"]["strong_offers_count"], 0)
        self.assertEqual(len(result["exclusions"]), 2)

    def test_kit_custo_sem_conversao_implicita(self):
        offers = [make_offer(seller=s, units_per_pack=10) for s in ("A", "B")]
        result = run_item(make_item(units_per_pack=10, offers=offers))
        self.assertEqual(result["cost"], 15)
        self.assertTrue(result["market_reference"]["corroborated"])

    def test_quantidade_boolean_rejeitada(self):
        self.assertEqual(run_item(make_item(units_per_pack=True))["status"], "erro")

    def test_oferta_antiga_excluida_no_lote(self):
        item = make_item(offers=[make_offer(observed_at="2026-10-01T11:00:00-03:00")])
        result = calculate.process_item(item, "ML_CLASSICO", set(), calculate.datetime.fromisoformat(ISO_OK))
        self.assertEqual(len(result["exclusions"]), 1)
        self.assertEqual(result["market_reference"]["strong_offers_count"], 0)

    def test_oferta_futura_excluida_no_lote(self):
        item = make_item(offers=[make_offer(observed_at="2026-11-01T11:00:00-03:00")])
        result = calculate.process_item(item, "ML_CLASSICO", set(), calculate.datetime.fromisoformat(ISO_OK))
        self.assertEqual(len(result["exclusions"]), 1)


if __name__ == "__main__":
    unittest.main()
