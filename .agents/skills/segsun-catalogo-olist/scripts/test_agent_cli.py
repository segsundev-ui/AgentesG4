"""CLI boundaries exercised with a temporary queue and mocked Olist/publisher.

These tests never decrypt credentials, make network requests, or change any live
catalog. The real local queue is used so state transitions are observable.
"""
import copy
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import agent_cli as cli
from queue_store import QueueStore


def product(pid, parent=None, is_parent=False):
    return {"id": str(pid), "codigo": "SKU-" + str(pid), "nome": "Produto " + str(pid),
            "tipoVariacao": "V" if parent else ("P" if is_parent else "N"),
            "idProdutoPai": str(parent or "0"), "situacao": "A"}


class FakeClient:
    def __init__(self, audit_dir, products, tags):
        self.audit_dir = Path(audit_dir)
        self.products = copy.deepcopy(products)
        self.tag_rows = copy.deepcopy(tags)
        self.identity_calls = []
        self.searches = []

    def identity(self, suffix):
        self.identity_calls.append(suffix)
        return {"account_suffix": suffix}

    def product(self, pid):
        return copy.deepcopy(self.products[str(pid)])

    def tags(self, pid):
        return list(self.tag_rows.get(str(pid), []))

    def snapshot(self, pid, download_images=False):
        return {"product": self.product(pid), "tags": self.tags(pid),
                "fingerprint": "fp-" + str(pid), "hashes": []}

    def call(self, endpoint, **fields):
        if endpoint != "produtos.pesquisa.php":
            raise AssertionError("Unexpected endpoint in mocked test: " + endpoint)
        self.searches.append(dict(fields))
        matches = [p for p in self.products.values() if p["codigo"] == fields["pesquisa"]]
        return {"numero_paginas": 1, "produtos": [{"produto": copy.deepcopy(p)} for p in matches]}


class AgentCliTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.state = Path(self.temp.name)
        self.config = copy.deepcopy(cli.CONFIG)
        self.pending = self.config["pending_tag_id"]
        self.ready = self.config["ready_tag_id"]
        self.t = 2_000_000_000
        self.now = self.t + 3601
        self.owner = "gestor-test"
        self.q = QueueStore(self.state / "queue.db")
        self.q.observe([{"id": "1", "sku": "SKU-1", "fingerprint": "fp-1", "family_id": "1"}], self.t)
        self.active = self.q.claim(self.owner, self.now)
        self.primary = product("1", is_parent=True)
        self.fake = FakeClient(self.state / "api-audit", {"1": self.primary}, {"1": [self.pending]})
        patches = [patch.object(cli, "STATE", self.state),
                   patch.object(cli, "CONFIG", self.config),
                   patch.object(cli, "stamp", side_effect=lambda: self.now),
                   patch.object(cli, "client", return_value=self.fake),
                   patch.object(cli, "Publisher"),
                   patch.object(cli, "emit")]
        self.started = [p.start() for p in patches]
        self.client_factory = self.started[3]
        self.publisher = self.started[4]
        self.emit = self.started[5]
        for p in reversed(patches):
            self.addCleanup(p.stop)
        self.addCleanup(self.temp.cleanup)

    def row(self, p, preserve_only=False):
        return {"before": copy.deepcopy(p), "wanted": copy.deepcopy(p),
                "tags": [self.ready], "preserve_only": preserve_only}

    def args_for(self, rows, wrong_hash=False):
        path = self.state / "plan.json"
        path.write_text(json.dumps({"records": rows}, ensure_ascii=False, indent=2), encoding="utf-8")
        review = self.state / "review.json"
        review.write_text(json.dumps({"approved": True, "reviewer": "revisor-auditor",
                                      "plan_sha256": "wrong" if wrong_hash else hashlib.sha256(path.read_bytes()).hexdigest()}),
                          encoding="utf-8")
        return SimpleNamespace(role="gestor", owner=self.owner, job_id=self.active["job_id"],
                               plan=str(path), review=str(review))

    def test_other_family_is_rejected_before_publisher(self):
        foreign = product("999")
        self.fake.products["999"] = foreign
        self.fake.tag_rows["999"] = [self.pending]
        args = self.args_for([self.row(self.primary), self.row(foreign)])
        with self.assertRaisesRegex(cli.CatalogError, "outra família"):
            cli.apply(args)
        self.publisher.assert_not_called()
        self.assertEqual(self.q.get(self.active["job_id"])["status"], "processing")

    def test_old_platform_status_is_rejected_before_publisher(self):
        row = self.row(self.primary)
        row["tags"] = ["361177656"]
        with self.assertRaisesRegex(cli.CatalogError, "Revisão"):
            cli.apply(self.args_for([row]))
        self.publisher.assert_not_called()

    def test_review_and_another_status_cannot_coexist(self):
        row = self.row(self.primary)
        row["tags"] = [self.ready, "361898208"]
        with self.assertRaisesRegex(cli.CatalogError, "Revisão"):
            cli.apply(self.args_for([row]))
        self.publisher.assert_not_called()

    def test_verified_review_status_completes_job(self):
        self.assertEqual(self.ready, "361438167")
        self.assertEqual(self.config["ready_tag_name"], "Revisão")
        self.publisher.return_value.publish.return_value = {
            "1": {"product": self.primary, "tags": [self.ready], "hashes": ["known-hash"] * 8}}
        cli.apply(self.args_for([self.row(self.primary)]))
        self.publisher.return_value.publish.assert_called_once()
        self.assertEqual(self.q.get(self.active["job_id"])["status"], "done")

    def test_removed_sibling_tag_is_rejected_before_publisher(self):
        sibling = product("2", parent="1")
        self.fake.products["2"] = sibling
        self.fake.tag_rows["2"] = []
        self.q.observe([{"id": "2", "sku": "SKU-2", "fingerprint": "fp-2", "family_id": "1"}],
                       self.t, full_scan=False)
        args = self.args_for([self.row(self.primary), self.row(sibling)])
        with self.assertRaisesRegex(cli.CatalogError, "Tag do familiar"):
            cli.apply(args)
        self.publisher.assert_not_called()

    def test_changed_plan_after_review_is_rejected_before_client(self):
        args = self.args_for([self.row(self.primary)], wrong_hash=True)
        with self.assertRaisesRegex(cli.CatalogError, "plano alterado"):
            cli.apply(args)
        self.publisher.assert_not_called()
        self.client_factory.assert_not_called()

    def test_reimported_manual_uuid_does_not_duplicate_completed_request(self):
        manual_product = product("300")
        self.fake.products["300"] = manual_product
        self.fake.tag_rows["300"] = [self.ready]
        request = {"request_id": "human-request-fixed-uuid", "sku": "SKU-300",
                   "instructions": "Revisar título usando a referência nova.",
                   "priority": "urgent", "skip_wait": True, "status": "pending"}
        request_file = self.state / "manual_requests.json"
        cli.atomic_save(request_file, [request])
        first = cli.process_manual_requests(self.fake)
        manual_id = first[0]["job_id"]
        # Finish the unrelated test lease, then the explicitly immediate manual task.
        self.q.finish(self.active["job_id"], self.owner, "done", self.now)
        manual = self.q.claim(self.owner, self.now)
        self.assertEqual(manual["job_id"], manual_id)
        self.q.finish(manual_id, self.owner, "done", self.now + 1)
        self.now += 2
        cli.atomic_save(request_file, [request])
        repeated = cli.process_manual_requests(self.fake)
        self.assertEqual(repeated[0]["job_id"], manual_id)
        manual_rows = [j for j in self.q.list(include_terminal=True) if j["origin"] == "manual"]
        self.assertEqual(len(manual_rows), 1)
        self.assertEqual(manual_rows[0]["status"], "done")
        self.assertIsNone(self.q.claim("next-worker", self.now))

    def test_prepublication_failure_blocks_only_the_affected_job(self):
        args = self.args_for([self.row(self.primary)])
        self.publisher.return_value.publish.side_effect = cli.CatalogError("Falta origem fiscal")
        with self.assertRaisesRegex(cli.CatalogError, "origem fiscal"):
            cli.apply(args)
        self.assertEqual(self.q.get(self.active["job_id"])["status"], "blocked")
        self.assertFalse(self.q.summary(self.now)["claim_blocked"])
        self.assertFalse((cli.job_dir(self.active) / "reviewed-plan.json").exists())

    def test_post_publication_validation_failure_requires_reconciliation(self):
        args = self.args_for([self.row(self.primary)])
        # Simulates a publisher returning a record whose final tag wasn't proved.
        # No real publisher/network is used; the CLI must still protect its queue.
        self.publisher.return_value.publish.return_value = {
            "1": {"product": self.primary, "tags": [self.pending], "hashes": ["known-hash"] * 8}}
        with self.assertRaisesRegex(cli.CatalogError, "Transição de tag"):
            cli.apply(args)
        self.publisher.return_value.publish.assert_called_once()
        self.assertEqual(self.q.get(self.active["job_id"])["status"], "needs_reconciliation")
        self.q.observe_manual({"id": "next", "sku": "NEXT", "fingerprint": "next-fp",
                               "instructions": "Outra tarefa explicitamente urgente.", "request_id": "next-request"},
                              self.now + 1, skip_wait=True)
        self.assertTrue(self.q.due(self.now + 1))
        self.assertIsNone(self.q.claim("next-worker", self.now + 1))


if __name__ == "__main__":
    unittest.main(verbosity=2)
