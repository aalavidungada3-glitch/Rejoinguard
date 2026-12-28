import logging
from sqlalchemy import text
from rejoinguard import registry
from rejoinguard.contracts.envelope import Envelope
from rejoinguard.contracts.ports import CommitResult
from rejoinguard.engine.evaluate import PENDING, set_status
from rejoinguard.engine.trust import key_problem

log = logging.getLogger("commit")
MAX_ATTEMPTS = 5

def commit_one(db, resource_key: str, row, snapshot_version: int) -> str:
    """Sends one accepted operation to the application. Call only while holding resource_lock."""
    return call(db, resource_key, row, snapshot_version, lambda adapter, op, digest:
                adapter.check_and_apply(op, digest, snapshot_version), needs_key=True)

def cancel_one(db, resource_key: str, row, reason: str) -> str:
    """Stops an operation whose commit has no answer yet. If it already happened, it stays COMMITTED."""
    return call(db, resource_key, dict(row) | {"close_requested": reason}, row["intent_version"],
                lambda adapter, op, digest: adapter.cancel(op, digest))

def call(db, resource_key, row, snapshot_version, ask, needs_key=False) -> str:
    uid = row["operation_uid"]
    with db.begin() as c:       # saved BEFORE the call, so a crash cannot hide the attempt
        if needs_key and key_problem(c, uid):       # revoked after the decision, so decide again
            c.execute(text("UPDATE operations SET needs_evaluation = true WHERE operation_uid = :u"), {"u": uid})
            return "HELD"
        attempts = c.execute(text("""
            INSERT INTO commit_intents (operation_uid, operation_digest, snapshot_version, state, attempts)
            VALUES (:u, :d, :v, 'SENT', 1)
            ON CONFLICT (operation_uid) DO UPDATE SET snapshot_version = excluded.snapshot_version,
              state = 'SENT', attempts = commit_intents.attempts + 1, updated_at = now()
            RETURNING attempts"""),
            {"u": uid, "d": row["operation_digest"], "v": snapshot_version}).scalar_one()

    _, adapter = registry.lookup(row["application_id"])     # no database connection is held here
    try:
        result = ask(adapter, Envelope.model_validate(row["envelope"]), row["operation_digest"])
    except Exception:
        log.exception("adapter call failed for %s", uid)
        result = CommitResult(outcome="RETRYABLE_ERROR")
    save_outcome(db, resource_key, row, result, attempts)
    return result.outcome

def save_outcome(db, resource_key, row, result, attempts) -> None:
    uid, outcome = row["operation_uid"], result.outcome
    with db.begin() as c:
        if outcome == "RETRYABLE_ERROR":
            # The effect is unknown: keep the intent SENT and never judge or close the operation.
            if attempts >= MAX_ATTEMPTS:
                c.execute(text("UPDATE operations SET reason_code = 'RETRY_EXHAUSTED'"
                               f" WHERE operation_uid = :u AND status IN {PENDING}"), {"u": uid})
                log.error("operation %s still has no answer after %s attempts", uid, attempts)
            return
        done = outcome in ("COMMITTED", "ALREADY_COMMITTED")
        c.execute(text("UPDATE commit_intents SET state = :s, updated_at = now()"
                       " WHERE operation_uid = :u"), {"s": "CONFIRMED" if done else "FAILED", "u": uid})
        if done:
            set_status(c, uid, "COMMITTED", "OK")
            c.execute(text("""
                INSERT INTO commit_acknowledgements (operation_uid, operation_digest, committed_version)
                VALUES (:u, :d, :v) ON CONFLICT DO NOTHING"""),
                {"u": uid, "d": row["operation_digest"], "v": result.version or 0})
        elif outcome == "CONFLICT" and attempts < MAX_ATTEMPTS:
            c.execute(text("UPDATE operations SET status = 'VALIDATED', needs_evaluation = true"
                           f" WHERE operation_uid = :u AND status IN {PENDING}"), {"u": uid})
        elif outcome == "CONFLICT":
            set_status(c, uid, "QUARANTINED", "SNAPSHOT_CONTENTION")
        elif outcome == "INVALID":
            set_status(c, uid, "QUARANTINED", "POLICY_ADAPTER_MISMATCH")
        elif outcome == "CANCELLED":
            set_status(c, uid, "CLOSED", row["close_requested"] or "CANCELLED")
        else:   # PRECONDITION_FAILED or IDEMPOTENCY_CONFLICT
            set_status(c, uid, "REJECTED", "STALE_PRECONDITION"
                       if outcome == "PRECONDITION_FAILED" else outcome)
        # the item changed, so everything still waiting must be judged again
        c.execute(text(f"""
            UPDATE operations SET needs_evaluation = true
            WHERE resource_key = :k AND status IN {PENDING} AND operation_uid <> :u"""),
            {"k": resource_key, "u": uid})
