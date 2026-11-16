"""Durable local work queue; no network, credentials, or catalog writes.

Pass UTC epoch seconds explicitly. ``observe(now=..., scan_started_at=...)``
uses the completed observation time for a conservative one-hour delay and the
API scan's start time to reject stale overlapping responses after completion.
One processing lease is permitted globally. An expired lease is never retried:
it requires explicit read-only reconciliation first.
"""
from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
import sqlite3


class QueueConflict(RuntimeError):
    """A stale worker or unresolved write cannot advance the queue."""


class QueueStore:
    WAIT_SECONDS = 60 * 60
    TERMINAL = frozenset({"done", "cancelled"})
    STATUS_ALIASES = {"ready": "done", "complete": "done", "completed": "done",
                      "uncertain": "needs_reconciliation"}
    FINISH_STATUSES = frozenset({"done", "cancelled", "blocked", "needs_reference",
                                 "waiting_images", "needs_reconciliation"})

    def __init__(self, path):
        self.path = str(Path(path).resolve())
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        with self._connection() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS products (
                    product_id TEXT PRIMARY KEY, sku TEXT NOT NULL,
                    present INTEGER NOT NULL DEFAULT 0,
                    current_job_id INTEGER,
                    last_event_at INTEGER NOT NULL,
                    last_fingerprint TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS jobs (
                    job_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    product_id TEXT NOT NULL REFERENCES products(product_id),
                    sku TEXT NOT NULL, family_id TEXT NOT NULL,
                    fingerprint TEXT NOT NULL,
                    claimed_fingerprint TEXT,
                    first_seen INTEGER NOT NULL,
                    eligible_at INTEGER NOT NULL,
                    last_seen INTEGER NOT NULL,
                    status TEXT NOT NULL DEFAULT 'waiting',
                    tag_present INTEGER NOT NULL DEFAULT 1,
                    needs_refresh INTEGER NOT NULL DEFAULT 1,
                    lease_owner TEXT, lease_until INTEGER,
                    lease_seconds INTEGER,
                    completed_at INTEGER,
                    note TEXT NOT NULL DEFAULT '',
                    priority INTEGER NOT NULL DEFAULT 0,
                    origin TEXT NOT NULL DEFAULT 'tag',
                    instructions TEXT NOT NULL DEFAULT '',
                    request_id TEXT,
                    skip_wait_authorized INTEGER NOT NULL DEFAULT 0
                );
                CREATE UNIQUE INDEX IF NOT EXISTS one_processing_job
                    ON jobs((1)) WHERE status = 'processing';
                CREATE INDEX IF NOT EXISTS jobs_due
                    ON jobs(status, tag_present, eligible_at, first_seen, job_id);
                CREATE TABLE IF NOT EXISTS events (
                    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    job_id INTEGER, at INTEGER NOT NULL,
                    kind TEXT NOT NULL, owner TEXT, note TEXT NOT NULL DEFAULT ''
                );
            """)
            columns = {r["name"] for r in db.execute("PRAGMA table_info(jobs)")}
            additions = {"priority": "INTEGER NOT NULL DEFAULT 0",
                         "origin": "TEXT NOT NULL DEFAULT 'tag'",
                         "instructions": "TEXT NOT NULL DEFAULT ''",
                         "request_id": "TEXT",
                         "skip_wait_authorized": "INTEGER NOT NULL DEFAULT 0"}
            for column, declaration in additions.items():
                if column not in columns:
                    try:
                        db.execute(f"ALTER TABLE jobs ADD COLUMN {column} {declaration}")
                    except sqlite3.OperationalError:
                        if column not in {r["name"] for r in db.execute("PRAGMA table_info(jobs)")}:
                            raise
            db.execute("CREATE UNIQUE INDEX IF NOT EXISTS unique_manual_request "
                       "ON jobs(request_id) WHERE request_id IS NOT NULL")

    def migrate_waiting_delay(self, now):
        """Apply the authorized one-hour policy only to ordinary waiting jobs.

        Explicit skip-wait grants and every active/terminal/dependency status
        retain their exact times and state. The transaction is idempotent.
        """
        now = self._time(now)
        with self._transaction() as db:
            total = db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
            waiting = db.execute("SELECT COUNT(*) FROM jobs WHERE status='waiting'").fetchone()[0]
            skipped = db.execute("SELECT COUNT(*) FROM jobs WHERE status='waiting' "
                                 "AND skip_wait_authorized=1").fetchone()[0]
            rows = db.execute("SELECT job_id FROM jobs WHERE status='waiting' "
                              "AND skip_wait_authorized=0 AND eligible_at!=first_seen+?",
                              (self.WAIT_SECONDS,)).fetchall()
            for row in rows:
                db.execute("UPDATE jobs SET eligible_at=first_seen+? WHERE job_id=? "
                           "AND status='waiting' AND skip_wait_authorized=0",
                           (self.WAIT_SECONDS, row["job_id"]))
                self._event(db, row["job_id"], now, "wait_policy_changed", "gestor",
                            "Authorized minimum wait changed to one hour; observation time retained.")
            return {"total_jobs": total, "waiting_jobs": waiting, "changed": len(rows),
                    "skip_wait_preserved": skipped, "other_statuses_preserved": total - waiting,
                    "wait_seconds": self.WAIT_SECONDS}

    @contextmanager
    def _connection(self):
        db = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA busy_timeout=30000")
        db.execute("PRAGMA journal_mode=WAL")
        try:
            yield db
        finally:
            db.close()

    @contextmanager
    def _transaction(self):
        with self._connection() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                yield db
                db.commit()
            except BaseException:
                db.rollback()
                raise

    @staticmethod
    def _time(value):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
            raise ValueError("now must be a nonnegative UTC epoch timestamp")
        return int(value)

    @staticmethod
    def _job(row):
        if row is None:
            return None
        result = dict(row)
        result["id"] = result["product_id"]
        result["tag_present"] = bool(result["tag_present"])
        result["needs_refresh"] = bool(result["needs_refresh"])
        result["skip_wait_authorized"] = bool(result.get("skip_wait_authorized", False))
        return result

    @staticmethod
    def _priority(value):
        if isinstance(value, bool) or not isinstance(value, int) or not -(2 ** 31) <= value < 2 ** 31:
            raise ValueError("priority must be a signed 32-bit integer")
        return value

    @staticmethod
    def _event(db, job_id, now, kind, owner=None, note=""):
        db.execute("INSERT INTO events(job_id,at,kind,owner,note) VALUES(?,?,?,?,?)",
                   (job_id, now, kind, owner, str(note)))

    def _expire(self, db, now):
        rows = db.execute("SELECT job_id,lease_owner FROM jobs WHERE status='processing' "
                          "AND lease_until<=?", (now,)).fetchall()
        for row in rows:
            note = "Lease expired; inspect fresh catalog and saved write attempt before retrying."
            db.execute("UPDATE jobs SET status='needs_reconciliation',lease_until=NULL,"
                       "note=? WHERE job_id=?", (note, row["job_id"]))
            self._event(db, row["job_id"], now, "lease_expired", row["lease_owner"], note)

    def observe(self, items, now, full_scan=True, scan_started_at=None, manual_start=False, authorized_ids=None):
        """Observe a completed, authoritative tag scan; never invent tagging times.

        With full_scan=False, omissions do not remove existing jobs. Never pass
        full_scan=True after a partial/failed API listing. Re-observations retain
        the original first_seen even when the product payload changed.
        """
        now = self._time(now)
        scan_started_at = now if scan_started_at is None else self._time(scan_started_at)
        if scan_started_at > now:
            raise ValueError("scan_started_at cannot be after now")
        clean = {}
        for item in items:
            pid, sku, fingerprint = (str(item.get(k, "")).strip()
                                     for k in ("id", "sku", "fingerprint"))
            if not all((pid, sku, fingerprint)):
                raise ValueError("Each observation requires id, sku, and fingerprint")
            candidate = {"id": pid, "sku": sku, "fingerprint": fingerprint,
                         "family_id": str(item.get("family_id") or pid)}
            if pid in clean and clean[pid] != candidate:
                raise ValueError("Conflicting duplicate product in one scan")
            clean[pid] = candidate
        counts = {"created": 0, "updated": 0, "removed": 0, "stale_ignored": 0}
        with self._transaction() as db:
            self._expire(db, now)
            for pid, item in clean.items():
                prior = db.execute("SELECT * FROM products WHERE product_id=?", (pid,)).fetchone()
                if prior is not None and (scan_started_at < prior["last_event_at"] or
                                         (not prior["present"] and scan_started_at == prior["last_event_at"])):
                    counts["stale_ignored"] += 1
                    continue
                if prior is None:
                    db.execute("INSERT INTO products(product_id,sku,present,last_event_at,last_fingerprint) "
                               "VALUES(?,?,0,?,?)", (pid, item["sku"], now, item["fingerprint"]))
                if prior is None or not prior["present"]:
                    cursor = db.execute(
                        "INSERT INTO jobs(product_id,sku,family_id,fingerprint,first_seen,eligible_at,last_seen) "
                        "VALUES(?,?,?,?,?,?,?)", (pid, item["sku"], item["family_id"], item["fingerprint"],
                                                 now, now + self.WAIT_SECONDS, now))
                    job_id = cursor.lastrowid
                    db.execute("UPDATE products SET sku=?,present=1,current_job_id=?,last_event_at=?,"
                               "last_fingerprint=? WHERE product_id=?",
                               (item["sku"], job_id, now, item["fingerprint"], pid))
                    self._event(db, job_id, now, "first_observed")
                    counts["created"] += 1
                else:
                    job_id = prior["current_job_id"]
                    changed = prior["last_fingerprint"] != item["fingerprint"]
                    db.execute("UPDATE jobs SET sku=?,family_id=?,fingerprint=?,last_seen=?,"
                               "needs_refresh=CASE WHEN ? THEN 1 ELSE needs_refresh END WHERE job_id=?",
                               (item["sku"], item["family_id"], item["fingerprint"], now, changed, job_id))
                    db.execute("UPDATE products SET sku=?,last_event_at=?,last_fingerprint=? WHERE product_id=?",
                               (item["sku"], now, item["fingerprint"], pid))
                    if changed:
                        self._event(db, job_id, now, "payload_changed", note="Fresh review required; tag age retained.")
                    counts["updated"] += 1
                if manual_start and (full_scan or (authorized_ids is not None and pid in authorized_ids)):
                    db.execute("UPDATE jobs SET eligible_at=MIN(eligible_at,?),skip_wait_authorized=1 "
                               "WHERE job_id=? AND status IN ('waiting','needs_reference','waiting_images','blocked')", (now, job_id))
            if full_scan:
                present = db.execute("SELECT * FROM products WHERE present=1 AND last_event_at<=?", (scan_started_at,)).fetchall()
                for product in present:
                    if product["product_id"] in clean:
                        continue
                    job_id = product["current_job_id"]
                    job = db.execute("SELECT * FROM jobs WHERE job_id=?", (job_id,)).fetchone()
                    if job["status"] == "processing":
                        status = "needs_reconciliation"
                        note = "Tag disappeared during processing; reconcile possible writes before any new work."
                    elif job["status"] == "needs_reconciliation":
                        status, note = job["status"], job["note"]
                    else:
                        status = "cancelled" if job["status"] not in self.TERMINAL else job["status"]
                        note = "Pending tag removed before production." if status == "cancelled" else job["note"]
                    db.execute("UPDATE jobs SET tag_present=0,status=?,lease_until=NULL,note=? WHERE job_id=?",
                               (status, note, job_id))
                    db.execute("UPDATE products SET present=0,last_event_at=? WHERE product_id=?",
                               (now, product["product_id"]))
                    self._event(db, job_id, now, "tag_removed", note=note)
                    counts["removed"] += 1
        return counts

    def due(self, now):
        now = self._time(now)
        with self._transaction() as db:
            self._expire(db, now)
            return [self._job(r) for r in db.execute(
                "SELECT * FROM jobs WHERE status='waiting' AND (tag_present=1 OR origin='manual') AND eligible_at<=? "
                "ORDER BY priority DESC,first_seen,job_id", (now,))]

    def get(self, job_id):
        """Return one persisted episode, or None. Does not claim or renew work."""
        with self._connection() as db:
            return self._job(db.execute("SELECT * FROM jobs WHERE job_id=?", (int(job_id),)).fetchone())

    def list(self, status=None, limit=200, offset=0, include_terminal=False):
        """Read dashboard rows, ordered as the production queue; no lease mutation."""
        if isinstance(limit, bool) or not 1 <= int(limit) <= 5000 or int(offset) < 0:
            raise ValueError("limit must be 1..5000 and offset must be nonnegative")
        filters, params = [], []
        if status is not None:
            filters.append("status=?")
            params.append(str(status))
        elif not include_terminal:
            filters.append("status NOT IN ('done','cancelled')")
        query = "SELECT * FROM jobs" + (" WHERE " + " AND ".join(filters) if filters else "")
        query += " ORDER BY priority DESC,first_seen,job_id LIMIT ? OFFSET ?"
        with self._connection() as db:
            return [self._job(row) for row in db.execute(query, (*params, int(limit), int(offset)))]

    list_jobs = list

    def set_priority(self, job_id, priority, now, note=""):
        """Change local order only; never interrupts or replaces an active lease."""
        now, priority = self._time(now), self._priority(priority)
        with self._transaction() as db:
            row = db.execute("SELECT * FROM jobs WHERE job_id=?", (int(job_id),)).fetchone()
            if row is None:
                raise QueueConflict("Job does not exist")
            db.execute("UPDATE jobs SET priority=? WHERE job_id=?", (priority, int(job_id)))
            self._event(db, job_id, now, "priority_changed", note=f"{row['priority']} -> {priority}. {note}")
            return self._job(db.execute("SELECT * FROM jobs WHERE job_id=?", (int(job_id),)).fetchone())

    def observe_manual(self, item, now, priority=100, skip_wait=False, note=""):
        """Enqueue an explicitly human-authorized request, independent of Olist tags.

        An optional item.request_id makes repeated imports of a manual request
        idempotent, including after completion. instructions is the human's text.
        Manual requests never preempt current work and are not cancelled by a tag
        scan. Only explicit skip_wait=True waives the normal one-hour delay.
        They have their own episodes, so a concurrent tag observation cannot
        erase or replace the manual request.
        """
        now, priority = self._time(now), self._priority(priority)
        if not isinstance(skip_wait, bool):
            raise ValueError("skip_wait must be an explicit boolean")
        pid, sku, fingerprint = (str(item.get(k, "")).strip()
                                 for k in ("id", "sku", "fingerprint"))
        if not all((pid, sku, fingerprint)):
            raise ValueError("A manual request requires id, sku, and fingerprint")
        family_id = str(item.get("family_id") or pid)
        instructions = str(item.get("instructions") or note or "").strip()
        if not instructions:
            raise ValueError("Manual task instructions are required")
        request_id = str(item.get("request_id") or "").strip() or None
        with self._transaction() as db:
            self._expire(db, now)
            if request_id is not None:
                old = db.execute("SELECT * FROM jobs WHERE request_id=?", (request_id,)).fetchone()
                if old is not None:
                    if old["product_id"] != pid:
                        raise QueueConflict("Manual request_id already belongs to another product")
                    return self._job(old)
            else:
                # Duplicate queue import without an explicit request ID must not
                # restart the delay or erase an in-progress copy of that task.
                old = db.execute("SELECT * FROM jobs WHERE origin='manual' AND product_id=? "
                                 "AND instructions=? AND fingerprint=? AND status NOT IN ('done','cancelled') "
                                 "ORDER BY job_id DESC LIMIT 1", (pid, instructions, fingerprint)).fetchone()
                if old is not None:
                    return self._job(old)
            if db.execute("SELECT 1 FROM products WHERE product_id=?", (pid,)).fetchone() is None:
                db.execute("INSERT INTO products(product_id,sku,present,last_event_at,last_fingerprint) "
                           "VALUES(?,?,0,?,?)", (pid, sku, now, fingerprint))
            cursor = db.execute(
                "INSERT INTO jobs(product_id,sku,family_id,fingerprint,first_seen,eligible_at,last_seen,"
                "tag_present,priority,origin,instructions,request_id,skip_wait_authorized,note) "
                "VALUES(?,?,?,?,?,?,?,0,?,'manual',?,?,?,?)",
                (pid, sku, family_id, fingerprint, now, now if skip_wait else now + self.WAIT_SECONDS,
                 now, priority, instructions, request_id, int(skip_wait), str(note)))
            job_id = cursor.lastrowid
            self._event(db, job_id, now, "manual_requested", note=str(note))
            if skip_wait:
                self._event(db, job_id, now, "manual_skip_wait_authorized", note=instructions)
            return self._job(db.execute("SELECT * FROM jobs WHERE job_id=?", (job_id,)).fetchone())

    def complete_related(self, product_ids, owner, now, note=""):
        """Close verified, mature sibling episodes under the active family lease.

        Call ONLY after the publisher's fresh audit verified removal of the
        pending tag on every supplied member. Pass that audit's UTC timestamp as
        now. An observation newer than the audit is retained for another review.
        The primary job stays processing; finish it separately. Jobs in another
        family, younger than one hour, terminal, or awaiting uncertain-write
        reconciliation are not closed. This is local bookkeeping, never an API
        operation or proof that a remote tag was changed.
        """
        now = self._time(now)
        wanted = sorted({str(pid).strip() for pid in product_ids})
        if any(not pid for pid in wanted):
            raise ValueError("Nonempty product IDs are required")
        with self._transaction() as db:
            self._expire(db, now)
            active = db.execute("SELECT * FROM jobs WHERE status='processing'").fetchone()
            if active is None or active["lease_owner"] != str(owner) or active["lease_until"] <= now:
                raise QueueConflict("Related completion requires the owner's active primary lease")
            closed, ignored = [], []
            for pid in wanted:
                product = db.execute("SELECT * FROM products WHERE product_id=?", (pid,)).fetchone()
                row = None if product is None else db.execute(
                    "SELECT * FROM jobs WHERE job_id=?", (product["current_job_id"],)).fetchone()
                reason = None
                if row is None:
                    reason = "not_observed"
                elif row["job_id"] == active["job_id"]:
                    reason = "primary_lease_retained"
                elif row["family_id"] != active["family_id"]:
                    reason = "different_family"
                elif row["status"] not in {"waiting", "blocked", "needs_reference", "waiting_images"}:
                    reason = "status_requires_separate_handling"
                elif not row["tag_present"]:
                    reason = "pending_tag_not_present"
                elif row["eligible_at"] > now:
                    reason = "one_hour_wait_not_met"
                elif product["last_event_at"] > now:
                    reason = "observation_newer_than_audit"
                if reason:
                    ignored.append({"id": pid, "job_id": None if row is None else row["job_id"], "reason": reason})
                    continue
                db.execute("UPDATE jobs SET status='done',tag_present=0,completed_at=?,lease_owner=NULL,"
                           "lease_until=NULL,note=? WHERE job_id=?", (now, str(note), row["job_id"]))
                db.execute("UPDATE products SET present=0,last_event_at=? WHERE product_id=? AND current_job_id=?",
                           (now, pid, row["job_id"]))
                self._event(db, row["job_id"], now, "related_verified_done", str(owner), str(note))
                closed.append(self._job(db.execute("SELECT * FROM jobs WHERE job_id=?", (row["job_id"],)).fetchone()))
            return {"primary_job_id": active["job_id"], "closed": closed, "ignored": ignored}

    def claim(self, owner, now, lease_seconds=7200, allowed_ids=None):
        """Atomically claim one mature job. None means no eligible work or a global block."""
        now = self._time(now)
        if not str(owner).strip() or int(lease_seconds) <= 0:
            raise ValueError("A nonempty owner and positive lease_seconds are required")
        with self._transaction() as db:
            self._expire(db, now)
            if db.execute("SELECT 1 FROM jobs WHERE status IN ('processing','needs_reconciliation') LIMIT 1").fetchone():
                return None
            rows = db.execute("SELECT * FROM jobs WHERE status='waiting' AND (tag_present=1 OR origin='manual') "
                              "AND eligible_at<=? ORDER BY priority DESC,first_seen,job_id", (now,))
            row = next((row for row in rows if allowed_ids is None or row['product_id'] in allowed_ids), None)
            if row is None:
                return None
            db.execute("UPDATE jobs SET status='processing',lease_owner=?,lease_until=?,lease_seconds=?,"
                       "claimed_fingerprint=fingerprint,needs_refresh=1 WHERE job_id=?",
                       (str(owner), now + int(lease_seconds), int(lease_seconds), row["job_id"]))
            self._event(db, row["job_id"], now, "claimed", str(owner))
            return self._job(db.execute("SELECT * FROM jobs WHERE job_id=?", (row["job_id"],)).fetchone())

    @staticmethod
    def _owned(db, job_id, owner, now):
        row = db.execute("SELECT * FROM jobs WHERE job_id=?", (int(job_id),)).fetchone()
        if row is None or row["status"] != "processing" or row["lease_owner"] != str(owner) or row["lease_until"] <= now:
            raise QueueConflict("Worker does not own a current processing lease")
        return row

    def heartbeat(self, job_id, owner, now):
        now = self._time(now)
        with self._transaction() as db:
            row = self._owned(db, job_id, owner, now)
            db.execute("UPDATE jobs SET lease_until=? WHERE job_id=?", (now + row["lease_seconds"], job_id))
            return self._job(db.execute("SELECT * FROM jobs WHERE job_id=?", (job_id,)).fetchone())

    def finish(self, job_id, owner, status, now, note=""):
        """Finish only after the publisher/auditor proves the outcome.

        A drift observed during the lease cannot be silently marked done. It
        becomes needs_reconciliation even when the caller requested completion.
        Waiting-on-reference/image states do not automatically repeat production.
        """
        now = self._time(now)
        status = self.STATUS_ALIASES.get(status, status)
        if status not in self.FINISH_STATUSES:
            raise ValueError("Unsupported finish status")
        with self._transaction() as db:
            row = self._owned(db, job_id, owner, now)
            if status == "done" and row["fingerprint"] != row["claimed_fingerprint"]:
                status = "needs_reconciliation"
                note = "Payload changed while leased; reconcile saved attempt and fresh catalog. " + str(note)
            db.execute("UPDATE jobs SET status=?,completed_at=?,lease_owner=NULL,lease_until=NULL,note=? WHERE job_id=?",
                       (status, now if status in self.TERMINAL else None, str(note), job_id))
            if status in self.TERMINAL:
                # Verified completion implies the pending tag was removed. A
                # later scan seeing it again is a NEW episode, even if the
                # product payload is identical. Older scan responses are stale.
                db.execute("UPDATE jobs SET tag_present=0 WHERE job_id=?", (job_id,))
                db.execute("UPDATE products SET present=0,last_event_at=? WHERE product_id=? AND current_job_id=?",
                           (now, row["product_id"], job_id))
            self._event(db, job_id, now, "finished_" + status, str(owner), str(note))
            return self._job(db.execute("SELECT * FROM jobs WHERE job_id=?", (job_id,)).fetchone())

    def release(self, job_id, owner, now, note=""):
        """Return an untouched/read-only job to waiting. Never use after an uncertain write."""
        now = self._time(now)
        with self._transaction() as db:
            row = self._owned(db, job_id, owner, now)
            status = "waiting" if row["tag_present"] or row["origin"] == "manual" else "cancelled"
            db.execute("UPDATE jobs SET status=?,lease_owner=NULL,lease_until=NULL,claimed_fingerprint=NULL,"
                       "note=? WHERE job_id=?", (status, str(note), job_id))
            self._event(db, job_id, now, "released", str(owner), str(note))
            return self._job(db.execute("SELECT * FROM jobs WHERE job_id=?", (job_id,)).fetchone())

    def reconcile(self, job_id, owner, now, outcome, note):
        """Resolve uncertainty AFTER fresh read-only audit. note must identify evidence.

        outcome: done (write proved complete), retry (proved no write/explicitly
        planned repair), cancelled (tag removed and no remaining work).
        Also resumes blocked/reference/image jobs after their dependency changes.
        """
        now = self._time(now)
        if outcome not in {"done", "retry", "cancelled"} or not str(note).strip() or not str(owner).strip():
            raise ValueError("Explicit outcome, reviewer identity, and audit evidence are required")
        with self._transaction() as db:
            self._expire(db, now)
            row = db.execute("SELECT * FROM jobs WHERE job_id=?", (int(job_id),)).fetchone()
            if row is None or row["status"] not in {"needs_reconciliation", "blocked", "needs_reference", "waiting_images"}:
                raise QueueConflict("Job is not awaiting reconciliation/dependency resolution")
            status = "waiting" if outcome == "retry" and (row["tag_present"] or row["origin"] == "manual") else ("cancelled" if outcome == "retry" else outcome)
            db.execute("UPDATE jobs SET status=?,lease_owner=NULL,lease_until=NULL,claimed_fingerprint=NULL,"
                       "completed_at=?,note=? WHERE job_id=?", (status, now if status in self.TERMINAL else None, str(note), job_id))
            if status in self.TERMINAL:
                db.execute("UPDATE jobs SET tag_present=0 WHERE job_id=?", (job_id,))
                db.execute("UPDATE products SET present=0,last_event_at=? WHERE product_id=? AND current_job_id=?",
                           (now, row["product_id"], job_id))
            self._event(db, job_id, now, "reconciled_" + status, str(owner), str(note))
            return self._job(db.execute("SELECT * FROM jobs WHERE job_id=?", (job_id,)).fetchone())

    def retire_removed_tag(self, job_id, read_started_at, now, note):
        """Retire only an unowned tag request after a fresh read and journal audit."""
        with self._transaction() as db:
            self._expire(db, now)
            row=db.execute('SELECT * FROM jobs WHERE job_id=?',(int(job_id),)).fetchone()
            if not row or row['origin']=='manual' or row['status'] in self.TERMINAL or row['status']=='processing':return None
            if row['last_seen']>read_started_at:return None
            if db.execute("SELECT 1 FROM jobs WHERE status='processing' LIMIT 1").fetchone():return None
            db.execute("UPDATE jobs SET status='cancelled',tag_present=0,completed_at=?,lease_owner=NULL,lease_until=NULL,claimed_fingerprint=NULL,note=? WHERE job_id=?",(now,str(note),job_id))
            db.execute('UPDATE products SET present=0,last_event_at=? WHERE product_id=? AND current_job_id=?',(now,row['product_id'],job_id))
            self._event(db,job_id,now,'external_tag_removal_verified','gestor-manual',str(note))
            return self._job(db.execute('SELECT * FROM jobs WHERE job_id=?',(job_id,)).fetchone())

    def summary(self, now):
        now = self._time(now)
        with self._transaction() as db:
            self._expire(db, now)
            counts = {r["status"]: r["n"] for r in db.execute("SELECT status,count(*) n FROM jobs GROUP BY status")}
            eligible = db.execute("SELECT count(*) FROM jobs WHERE status='waiting' AND (tag_present=1 OR origin='manual') AND eligible_at<=?", (now,)).fetchone()[0]
            next_at = db.execute("SELECT min(eligible_at) FROM jobs WHERE status='waiting' AND (tag_present=1 OR origin='manual')").fetchone()[0]
            active = db.execute("SELECT * FROM jobs WHERE status='processing'").fetchone()
            blocked = [self._job(r) for r in db.execute("SELECT * FROM jobs WHERE status='needs_reconciliation' ORDER BY job_id")]
            return {"counts": counts, "eligible_count": eligible, "next_eligible_at": next_at,
                    "active_job": self._job(active), "needs_reconciliation": blocked,
                    "claim_blocked": active is not None or bool(blocked), "now": now}
