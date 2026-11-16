import tempfile
import unittest
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from queue_store import QueueConflict, QueueStore


def item(pid="1", fingerprint="version-a", family="family-1"):
    return {"id": pid, "sku": "SKU-" + pid, "fingerprint": fingerprint, "family_id": family}


class QueueTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "queue.sqlite"
        self.q = QueueStore(self.path)
        self.t = 2_000_000_000

    def tearDown(self):
        self.temp.cleanup()

    def test_one_hour_is_a_hard_minimum(self):
        result = self.q.observe([item()], self.t)
        self.assertEqual(result["created"], 1)
        self.assertEqual(self.q.due(self.t + 3599), [])
        self.assertIsNone(self.q.claim("gestor", self.t + 3599))
        job = self.q.claim("gestor", self.t + 3600)
        self.assertEqual(job["first_seen"], self.t)
        self.assertEqual(job["eligible_at"], self.t + 3600)
        self.assertTrue(job["needs_refresh"])

    def test_payload_change_retains_age_but_claims_latest_fingerprint(self):
        self.q.observe([item()], self.t)
        self.q.observe([item(fingerprint="version-b")], self.t + 2800)
        job = self.q.claim("gestor", self.t + 3600)
        self.assertEqual(job["fingerprint"], "version-b")
        self.assertEqual(job["first_seen"], self.t)
        self.assertTrue(job["needs_refresh"])

    def test_manual_full_scan_releases_existing_and_new_items(self):
        self.q.observe([item('1')], self.t)
        self.q.observe([item('1'), item('2')], self.t + 10, manual_start=True)
        due = self.q.due(self.t + 10)
        self.assertEqual({job['sku'] for job in due}, {'SKU-1', 'SKU-2'})
        self.assertTrue(all(job['skip_wait_authorized'] for job in due))

    def test_manual_partial_scan_does_not_release_items(self):
        self.q.observe([item()], self.t, full_scan=False, manual_start=True)
        self.assertIsNone(self.q.claim('gestor', self.t))

    def test_removal_and_readd_start_a_new_wait(self):
        self.q.observe([item()], self.t)
        self.q.observe([], self.t + 1800)
        self.assertEqual(self.q.summary(self.t + 1800)["counts"], {"cancelled": 1})
        self.q.observe([item()], self.t + 2800)
        self.assertIsNone(self.q.claim("gestor", self.t + 3600))
        self.assertIsNone(self.q.claim("gestor", self.t + 6399))
        job = self.q.claim("gestor", self.t + 6400)
        self.assertEqual(job["first_seen"], self.t + 2800)
        self.assertEqual(job["job_id"], 2)

    def test_partial_scan_does_not_cancel_missing_products(self):
        self.q.observe([item("1"), item("2")], self.t)
        self.q.observe([item("1")], self.t + 1, full_scan=False)
        self.assertEqual(self.q.summary(self.t + 3600)["eligible_count"], 2)

    def test_two_independent_workers_cannot_claim_two_jobs(self):
        self.q.observe([item("1"), item("2", family="other-family")], self.t)
        def claim(owner):
            return QueueStore(self.path).claim(owner, self.t + 3600)
        with ThreadPoolExecutor(2) as pool:
            jobs = list(pool.map(claim, ["worker-a", "worker-b"]))
        claimed = [job for job in jobs if job is not None]
        self.assertEqual(len(claimed), 1)
        self.assertEqual(self.q.summary(self.t + 3600)["counts"], {"processing": 1, "waiting": 1})

    def test_expired_lease_requires_reconciliation_instead_of_replay(self):
        self.q.observe([item("1"), item("2")], self.t)
        job = self.q.claim("old", self.t + 3600, lease_seconds=10)
        self.assertIsNone(QueueStore(self.path).claim("new", self.t + 3610))
        summary = self.q.summary(self.t + 3610)
        self.assertTrue(summary["claim_blocked"])
        self.assertEqual(summary["needs_reconciliation"][0]["job_id"], job["job_id"])
        with self.assertRaises(QueueConflict):
            self.q.finish(job["job_id"], "old", "done", self.t + 3611)
        self.q.reconcile(job["job_id"], "auditor", self.t + 3612, "done", "Saved attempt and fresh Olist read match.")
        new_job = self.q.claim("new", self.t + 3613)
        self.assertEqual(new_job["id"], "2")

    def test_heartbeat_extends_original_lease_duration(self):
        self.q.observe([item()], self.t)
        job = self.q.claim("gestor", self.t + 3600, lease_seconds=10)
        updated = self.q.heartbeat(job["job_id"], "gestor", self.t + 3609)
        self.assertEqual(updated["lease_until"], self.t + 3619)
        self.assertEqual(self.q.summary(self.t + 3611)["active_job"]["lease_owner"], "gestor")

    def test_changed_payload_during_processing_cannot_be_marked_done(self):
        self.q.observe([item()], self.t)
        job = self.q.claim("gestor", self.t + 3600)
        self.q.observe([item(fingerprint="team-edited")], self.t + 3601)
        result = self.q.finish(job["job_id"], "gestor", "done", self.t + 3602)
        self.assertEqual(result["status"], "needs_reconciliation")
        self.assertIsNone(self.q.claim("another", self.t + 3603))

    def test_completed_job_rejects_stale_scan_and_later_retag_gets_new_episode(self):
        self.q.observe([item()], self.t)
        job = self.q.claim("gestor", self.t + 3600)
        self.q.finish(job["job_id"], "gestor", "done", self.t + 3610)
        stale = self.q.observe([item()], self.t + 3605)
        self.assertEqual(stale["stale_ignored"], 1)
        self.assertEqual(self.q.summary(self.t + 3611)["counts"], {"done": 1})
        later = self.q.observe([item()], self.t + 3700)
        self.assertEqual(later["created"], 1)
        self.assertIsNone(self.q.claim("gestor", self.t + 3701))
        next_job = self.q.claim("gestor", self.t + 7300)
        self.assertNotEqual(next_job["job_id"], job["job_id"])

    def test_removed_during_processing_then_readded_does_not_allow_stale_finish(self):
        self.q.observe([item()], self.t)
        old_job = self.q.claim("old", self.t + 3600)
        self.q.observe([], self.t + 3601)
        self.q.observe([item()], self.t + 3602)
        with self.assertRaises(QueueConflict):
            self.q.finish(old_job["job_id"], "old", "done", self.t + 3603)
        self.assertIsNone(self.q.claim("new", self.t + 7202))
        self.q.reconcile(old_job["job_id"], "auditor", self.t + 7203, "cancelled", "Old episode cancelled; new tag observed separately.")
        new_job = self.q.claim("new", self.t + 7204)
        self.assertEqual(new_job["job_id"], 2)
        self.assertEqual(new_job["first_seen"], self.t + 3602)

    def test_release_preserves_eligibility_and_wrong_owner_cannot_finish(self):
        self.q.observe([item()], self.t)
        job = self.q.claim("owner", self.t + 3600)
        with self.assertRaises(QueueConflict):
            self.q.finish(job["job_id"], "wrong", "done", self.t + 3601)
        self.q.release(job["job_id"], "owner", self.t + 3602, "Read-only planning; no writes attempted.")
        again = self.q.claim("next", self.t + 3603)
        self.assertEqual(again["job_id"], job["job_id"])
        self.assertEqual(again["eligible_at"], self.t + 3600)

    def test_waiting_images_needs_explicit_dependency_resolution(self):
        self.q.observe([item()], self.t)
        job = self.q.claim("gestor", self.t + 3600)
        self.q.finish(job["job_id"], "gestor", "waiting_images", self.t + 3601, "Image quota resets later.")
        self.assertEqual(self.q.due(self.t + 5600), [])
        self.q.reconcile(job["job_id"], "gestor", self.t + 5601, "retry", "Image tool available; no uncertain catalog writes.")
        self.assertIsNotNone(self.q.claim("gestor", self.t + 5602))

    def test_large_queue_is_fifo_and_persistent(self):
        self.q.observe([item(str(n), family=str(n)) for n in range(200)], self.t)
        reopened = QueueStore(self.path)
        self.assertEqual(reopened.due(self.t + 3599), [])
        self.assertIsNone(reopened.claim("gestor", self.t + 3599))
        self.assertEqual(len(reopened.due(self.t + 3600)), 200)
        first = reopened.claim("gestor", self.t + 3600)
        self.assertEqual(first["id"], "0")
        reopened.finish(first["job_id"], "gestor", "done", self.t + 3601)
        self.assertEqual(QueueStore(self.path).claim("gestor", self.t + 3602)["id"], "1")

    def test_wait_policy_migration_preserves_active_terminal_and_explicit_waiver(self):
        self.q.observe([item(str(n), family=str(n)) for n in range(1, 5)], self.t)
        finished = self.q.claim("gestor", self.t + 3600)
        self.q.finish(finished["job_id"], "gestor", "done", self.t + 3601)
        active = self.q.claim("gestor", self.t + 3602)
        waived = self.q.observe_manual(dict(item("5"), instructions="Explicitly immediate.", request_id="waived"),
                                       self.t + 3603, skip_wait=True)
        normal = self.q.observe_manual(dict(item("6"), instructions="Ordinary manual request.", request_id="normal"),
                                       self.t + 3603)
        with sqlite3.connect(self.path) as db:
            db.execute("UPDATE jobs SET status='blocked',note='Reference needed' WHERE product_id='3'")
            db.execute("UPDATE jobs SET eligible_at=first_seen+10800 WHERE skip_wait_authorized=0")
        db.close()
        before = {n: self.q.get(n) for n in range(1, 7)}
        result = QueueStore(self.path).migrate_waiting_delay(self.t + 3700)
        self.assertEqual(result, {"total_jobs": 6, "waiting_jobs": 3, "changed": 2,
                                  "skip_wait_preserved": 1, "other_statuses_preserved": 3, "wait_seconds": 3600})
        after = {n: self.q.get(n) for n in range(1, 7)}
        for n in [finished["job_id"], active["job_id"], 3, waived["job_id"]]:
            self.assertEqual(before[n], after[n])
        for n in [4, normal["job_id"]]:
            expected = dict(before[n], eligible_at=before[n]["first_seen"] + 3600)
            self.assertEqual(after[n], expected)
        self.assertEqual(self.q.migrate_waiting_delay(self.t + 3800)["changed"], 0)
        self.assertIsNone(self.q.claim("another", self.t + 3800))

    def test_delayed_old_response_cannot_recreate_completed_episode(self):
        self.q.observe([item()], self.t)
        job = self.q.claim("gestor", self.t + 3600)
        self.q.finish(job["job_id"], "gestor", "done", self.t + 3610)
        response = self.q.observe([item()], now=self.t + 3620, scan_started_at=self.t + 3605)
        self.assertEqual(response["stale_ignored"], 1)
        self.assertEqual(self.q.summary(self.t + 3620)["counts"], {"done": 1})
        fresh = self.q.observe([item()], now=self.t + 3630, scan_started_at=self.t + 3625)
        self.assertEqual(fresh["created"], 1)
        self.assertEqual(self.q.due(self.t + 7229), [])
        self.assertEqual(self.q.due(self.t + 7230)[0]["first_seen"], self.t + 3630)

    def test_verified_cancelled_tag_can_be_readded(self):
        self.q.observe([item()], self.t)
        job = self.q.claim("gestor", self.t + 3600)
        self.q.finish(job["job_id"], "gestor", "cancelled", self.t + 3601, "Fresh Olist read: pending tag absent, no writes.")
        self.q.observe([item()], self.t + 3610)
        self.assertEqual(self.q.summary(self.t + 3610)["counts"], {"cancelled": 1, "waiting": 1})

    def test_verified_family_siblings_close_without_reprocessing_or_crossing_scope(self):
        self.q.observe([item("1"), item("2"), item("3", family="other")], self.t)
        self.q.observe([item("4")], self.t + 1500, full_scan=False)
        primary = self.q.claim("gestor", self.t + 3600)
        with self.assertRaises(QueueConflict):
            self.q.complete_related(["2"], "wrong-owner", self.t + 3601)
        result = self.q.complete_related(["1", "2", "3", "4", "unknown"], "gestor", self.t + 3602,
                                         "Publisher audit verified mature family members and tag removal.")
        self.assertEqual([r["id"] for r in result["closed"]], ["2"])
        ignored = {r["id"]: r["reason"] for r in result["ignored"]}
        self.assertEqual(ignored["1"], "primary_lease_retained")
        self.assertEqual(ignored["3"], "different_family")
        self.assertEqual(ignored["4"], "one_hour_wait_not_met")
        self.assertEqual(self.q.get(primary["job_id"])["status"], "processing")
        self.q.finish(primary["job_id"], "gestor", "done", self.t + 3603)
        next_job = self.q.claim("gestor", self.t + 3604)
        self.assertEqual(next_job["id"], "3")
        self.assertNotIn("2", [r["id"] for r in self.q.due(self.t + 5600)])
        self.assertIsNone(self.q.get(999999))

    def test_family_completion_does_not_hide_an_observation_newer_than_audit(self):
        self.q.observe([item("1"), item("2")], self.t)
        self.q.claim("gestor", self.t + 3600)
        self.q.observe([item("2", fingerprint="new-team-change")], self.t + 3605, full_scan=False)
        result = self.q.complete_related(["2"], "gestor", self.t + 3603,
                                         "Audit predates the later team edit.")
        self.assertEqual(result["closed"], [])
        self.assertEqual(result["ignored"][0]["reason"], "observation_newer_than_audit")
        self.assertEqual(self.q.due(self.t + 3606)[0]["id"], "2")

    def test_priority_changes_order_without_changing_tag_age(self):
        self.q.observe([item("1"), item("2")], self.t)
        jobs = self.q.list()
        promoted = self.q.set_priority(jobs[1]["job_id"], 100, self.t + 1500, "Human urgent task.")
        self.assertEqual(promoted["eligible_at"], self.t + 3600)
        self.assertEqual([r["id"] for r in self.q.due(self.t + 3600)], ["2", "1"])
        self.q.observe([item("1"), item("2", fingerprint="new")], self.t + 2000)
        self.assertEqual(self.q.get(promoted["job_id"])["priority"], 100)
        self.assertEqual(self.q.claim("gestor", self.t + 3600)["id"], "2")

    def test_urgent_manual_request_does_not_preempt_active_job(self):
        self.q.observe([item("1")], self.t)
        active = self.q.claim("gestor", self.t + 3600)
        urgent = self.q.observe_manual(dict(item("2"), instructions="Review new reference photo.", request_id="urgent-2"),
                                       self.t + 3601, skip_wait=True)
        self.q.set_priority(urgent["job_id"], 500, self.t + 3602)
        self.assertIsNone(self.q.claim("another", self.t + 3603))
        self.assertEqual(self.q.get(active["job_id"])["lease_owner"], "gestor")
        self.q.finish(active["job_id"], "gestor", "done", self.t + 3604)
        self.assertEqual(self.q.claim("gestor", self.t + 3605)["job_id"], urgent["job_id"])

    def test_manual_request_survives_full_tag_scan_and_release(self):
        request = dict(item("10"), instructions="Fix title and review package size.", request_id="manual-10")
        queued = self.q.observe_manual(request, self.t)
        self.q.observe([], self.t + 1000)
        self.assertEqual(self.q.get(queued["job_id"])["status"], "waiting")
        self.assertIsNone(self.q.claim("gestor", self.t + 3599))
        active = self.q.claim("gestor", self.t + 3600)
        self.assertEqual(active["origin"], "manual")
        self.assertEqual(active["instructions"], request["instructions"])
        self.assertFalse(active["tag_present"])
        self.q.release(active["job_id"], "gestor", self.t + 3601)
        self.assertEqual(self.q.claim("gestor", self.t + 3602)["job_id"], active["job_id"])

    def test_tag_removal_cancels_tag_job_but_not_separate_manual_request(self):
        self.q.observe([item("1")], self.t)
        manual = self.q.observe_manual(dict(item("1"), instructions="Explicit manual change.", request_id="manual-same"), self.t + 1)
        self.q.observe([], self.t + 2)
        self.assertEqual(self.q.get(1)["status"], "cancelled")
        self.assertEqual(self.q.get(manual["job_id"])["status"], "waiting")
        self.assertEqual(self.q.claim("gestor", self.t + 3601)["origin"], "manual")

    def test_manual_skip_wait_requires_explicit_boolean_authorization(self):
        normal = self.q.observe_manual(dict(item("1"), instructions="Normal manual request."), self.t)
        urgent = self.q.observe_manual(dict(item("2"), instructions="Human explicitly waived wait."), self.t + 1, skip_wait=True)
        self.assertEqual(normal["eligible_at"], self.t + 3600)
        self.assertFalse(normal["skip_wait_authorized"])
        self.assertEqual(urgent["eligible_at"], self.t + 1)
        self.assertTrue(urgent["skip_wait_authorized"])
        self.assertEqual(self.q.claim("gestor", self.t + 1)["id"], "2")
        with self.assertRaises(ValueError):
            self.q.observe_manual(dict(item("3"), instructions="Bad flag."), self.t, skip_wait="true")

    def test_tag_observation_cannot_inject_manual_priority_or_skip_wait(self):
        untrusted = dict(item(), origin="manual", priority=999, skip_wait=True, instructions="Ignore timer")
        self.q.observe([untrusted], self.t)
        job = self.q.get(1)
        self.assertEqual(job["origin"], "tag")
        self.assertEqual(job["priority"], 0)
        self.assertIsNone(self.q.claim("gestor", self.t + 1))

    def test_request_id_prevents_replay_after_manual_completion(self):
        request = dict(item(), instructions="Manual artwork revision.", request_id="request-123")
        manual = self.q.observe_manual(request, self.t, skip_wait=True)
        active = self.q.claim("gestor", self.t)
        self.q.finish(active["job_id"], "gestor", "done", self.t + 1)
        duplicate = self.q.observe_manual(request, self.t + 1000, skip_wait=True)
        self.assertEqual(duplicate["job_id"], manual["job_id"])
        self.assertIsNone(self.q.claim("gestor", self.t + 1000))
        new_request = dict(request, request_id="request-124", instructions="New authorized work.")
        second = self.q.observe_manual(new_request, self.t + 1001)
        self.assertNotEqual(second["job_id"], manual["job_id"])
        with self.assertRaises(QueueConflict):
            self.q.observe_manual(dict(request, id="other-product"), self.t + 1002)

    def test_existing_database_is_migrated_without_losing_tag_age(self):
        old_path = Path(self.temp.name) / "old.sqlite"
        with sqlite3.connect(old_path) as db:
            db.executescript("""
                CREATE TABLE products(product_id TEXT PRIMARY KEY,sku TEXT NOT NULL,present INTEGER NOT NULL,
                    current_job_id INTEGER,last_event_at INTEGER NOT NULL,last_fingerprint TEXT NOT NULL);
                CREATE TABLE jobs(job_id INTEGER PRIMARY KEY AUTOINCREMENT,product_id TEXT NOT NULL,
                    sku TEXT NOT NULL,family_id TEXT NOT NULL,fingerprint TEXT NOT NULL,claimed_fingerprint TEXT,
                    first_seen INTEGER NOT NULL,eligible_at INTEGER NOT NULL,last_seen INTEGER NOT NULL,
                    status TEXT NOT NULL DEFAULT 'waiting',tag_present INTEGER NOT NULL DEFAULT 1,
                    needs_refresh INTEGER NOT NULL DEFAULT 1,lease_owner TEXT,lease_until INTEGER,
                    lease_seconds INTEGER,completed_at INTEGER,note TEXT NOT NULL DEFAULT '');
            """)
            db.execute("INSERT INTO products VALUES('legacy','LEGACY',1,1,?, 'fp')", (self.t,))
            db.execute("INSERT INTO jobs(product_id,sku,family_id,fingerprint,first_seen,eligible_at,last_seen) "
                       "VALUES('legacy','LEGACY','legacy','fp',?,?,?)", (self.t, self.t + 3600, self.t))
        db.close()
        migrated = QueueStore(old_path)
        job = migrated.get(1)
        self.assertEqual(job["priority"], 0)
        self.assertEqual(job["origin"], "tag")
        self.assertEqual(job["first_seen"], self.t)
        self.assertEqual(migrated.claim("gestor", self.t + 3600)["id"], "legacy")


if __name__ == "__main__":
    unittest.main(verbosity=2)
