import logging
from sqlalchemy import text
from rejoinguard import registry
from rejoinguard.contracts.envelope import Envelope
from rejoinguard.engine.commit import cancel_one, commit_one
from rejoinguard.engine.evaluate import PENDING, evaluate_one, load_pending, set_status
from rejoinguard.engine.trust import must_stop

log = logging.getLogger("process")

# After a failed call, wait 2, 4, 8 ... up to 256 seconds before asking again.
DUE = "i.updated_at + make_interval(secs => power(2, least(i.attempts, 8))) <= now()"

# How long the first operation may block others, by the reason it is stuck.
HOLD_LIMIT = """CASE q.reason_code
  WHEN 'SNAPSHOT_CONTENTION' THEN interval '15 minutes'
  WHEN 'POLICY_ADAPTER_MISMATCH' THEN interval '1 hour'
  WHEN 'MODEL_INCOMPLETE' THEN interval '1 hour'
  WHEN 'EVIDENCE_MISSING' THEN interval '4 hours'
  ELSE interval '24 hours' END"""
TOO_OLD = f"(q.expires_at <= now() OR q.blocking_since + {HOLD_LIMIT} <= now())"

def resources_with_work(db, limit: int = 100) -> list[str]:
    """Random order, so a few broken items can never starve the healthy ones."""
    with db.connect() as c:
        return c.execute(text(f"""
            SELECT resource_key FROM (
              SELECT DISTINCT o.resource_key FROM operations o
              LEFT JOIN quarantine_records q USING (operation_uid)
              WHERE o.status IN {PENDING}
                AND (o.needs_evaluation OR o.close_requested IS NOT NULL OR {TOO_OLD}
                  OR (o.status = 'ACCEPTED_PENDING_COMMIT' AND NOT EXISTS (
                    SELECT 1 FROM operations e WHERE e.resource_key = o.resource_key
                      AND e.status IN {PENDING} AND e.resource_queue_index < o.resource_queue_index))
                  OR EXISTS (SELECT 1 FROM commit_intents s
                    WHERE s.operation_uid = o.operation_uid AND s.state = 'SENT'))
                AND NOT EXISTS (
                  SELECT 1 FROM commit_intents i JOIN operations x USING (operation_uid)
                  WHERE x.resource_key = o.resource_key AND i.state = 'SENT' AND NOT ({DUE}))
            ) work ORDER BY random() LIMIT :n"""), {"n": limit}).scalars().all()

def process_resource(db, resource_key: str) -> None:
    """Call only while holding resource_lock for this resource."""
    close_too_old(db, resource_key)
    while step(db, resource_key):
        pass
    watch_head(db, resource_key)

def step(db, resource_key: str) -> bool:
    """Does the next useful thing. Returns True if the queue changed and must be read again."""
    rows = load_pending(db, resource_key)
    if not rows:
        return False

    # 1. A call with no answer yet comes first. Ask again before judging anything.
    #    If the operation must stop, ask the application to cancel it instead of trying again.
    unknown = next((r for r in rows if r["intent_state"] == "SENT"), None)
    if unknown:
        stop = unknown["close_requested"] or ("KEY_REVOKED" if must_stop(db, unknown["operation_uid"]) else None)
        answer = (cancel_one(db, resource_key, unknown, stop) if stop else
                  commit_one(db, resource_key, unknown, unknown["intent_version"]))
        return answer != "RETRYABLE_ERROR"

    # 2. Close what a reviewer asked to close. No commit can be under way here.
    closing = [r for r in rows if r["close_requested"]]
    if closing:
        with db.begin() as c:
            for r in closing:
                set_status(c, r["operation_uid"], "CLOSED", r["close_requested"])
        mark_rest(db, resource_key)
        return True

    # 3. Judge in queue order. The first may commit. A later one may commit only if it is
    #    certified safe against every operation still waiting ahead of it.
    ahead, changed, distrusted = [], False, False
    for row in rows:
        op, status, reason = Envelope.model_validate(row["envelope"]), row["status"], row["reason_code"]
        if row["needs_evaluation"] or changed or status == "ACCEPTED_PENDING_COMMIT":
            status, reason, snap = evaluate_one(db, row, list(ahead), distrusted)
            if status == "ACCEPTED_PENDING_COMMIT" and (not ahead or safe_to_pass(row, op, ahead, snap)):
                return commit_one(db, resource_key, row, snap.version) != "RETRYABLE_ERROR"
        if status == "REJECTED":
            changed = True
        else:
            ahead.append(op)
            distrusted = distrusted or reason == "POLICY_ADAPTER_MISMATCH"
    return False

def safe_to_pass(row, op, ahead, snap) -> bool:
    """The core refuses first, whatever the policy says. Then the policy must say SAFE."""
    if any(x.client_precondition_version is not None for x in [op, *ahead]):
        return False
    names = {(x.client_id, x.operation_id) for x in ahead}
    if any((d.client_id, d.operation_id) in names for d in op.declared_dependencies):
        return False
    policy, _ = registry.lookup(row["application_id"])
    try:
        return policy.can_reorder(ahead, op, snap) == "SAFE"
    except Exception:
        log.exception("the policy could not judge the order of %s", row["operation_uid"])
        return False

def mark_rest(db, resource_key: str) -> None:
    with db.begin() as c:
        c.execute(text(f"UPDATE operations SET needs_evaluation = true"
                       f" WHERE resource_key = :k AND status IN {PENDING}"), {"k": resource_key})

def close_too_old(db, resource_key: str) -> None:
    """Quarantine has time limits. Too old means CLOSED, never accepted."""
    with db.begin() as c:
        old = c.execute(text(f"""
            SELECT o.operation_uid, q.expires_at <= now() AS expired
            FROM operations o JOIN quarantine_records q USING (operation_uid)
            WHERE o.resource_key = :k AND o.status = 'QUARANTINED' AND {TOO_OLD}
            FOR UPDATE OF o"""), {"k": resource_key}).mappings().all()
        for r in old:
            set_status(c, r["operation_uid"], "CLOSED",
                       "QUARANTINE_TTL_EXPIRED" if r["expired"] else "HEAD_HOLD_EXCEEDED")
    if old:
        mark_rest(db, resource_key)

def watch_head(db, resource_key: str) -> None:
    """The hold clock runs only while the first operation is stuck with others behind it."""
    uids = [r["operation_uid"] for r in load_pending(db, resource_key)]
    with db.begin() as c:
        for i, uid in enumerate(uids):
            blocking = i == 0 and len(uids) > 1
            c.execute(text("""
                UPDATE quarantine_records
                SET blocking_since = CASE WHEN :b THEN coalesce(blocking_since, now()) END
                WHERE operation_uid = :u AND (blocking_since IS NOT NULL OR :b)"""),
                {"b": blocking, "u": uid})
