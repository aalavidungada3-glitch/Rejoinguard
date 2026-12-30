import logging
from sqlalchemy import text
from rejoinguard import registry
from rejoinguard.contracts.envelope import Envelope
from rejoinguard.contracts.ports import PolicyResult, Snapshot
from rejoinguard.engine.decision import decide
from rejoinguard.engine.dependencies import check_dependencies
from rejoinguard.engine.precondition import check_precondition
from rejoinguard.intake.daily_limit import HOLDS
from rejoinguard.engine.trust import DECLINED, NEEDS_REVIEW, key_problem

log = logging.getLogger("evaluate")

PENDING = "('VALIDATED','QUARANTINED','ACCEPTED_PENDING_COMMIT')"

def load_pending(db, resource_key: str) -> list[dict]:
    with db.connect() as c:
        return c.execute(text(f"""
            SELECT o.operation_uid, o.application_id, o.envelope, o.operation_digest, o.status,
                   o.reason_code, o.needs_evaluation, o.close_requested, i.state AS intent_state, i.snapshot_version AS intent_version
            FROM operations o LEFT JOIN commit_intents i USING (operation_uid)
            WHERE o.resource_key = :k AND o.status IN {PENDING}
            ORDER BY o.resource_queue_index"""), {"k": resource_key}).mappings().all()

def load_evidence(db, uid) -> list[dict]:
    with db.connect() as c:
        return [dict(r) for r in c.execute(text("""
            SELECT kind, finding, reason_ref FROM review_evidence
            WHERE operation_uid = :u ORDER BY created_at"""), {"u": uid}).mappings().all()]

def evaluate_one(db, row, pending: list[Envelope], distrusted=False) -> tuple[str, str, Snapshot]:
    """Decides one operation. Returns (new status, reason, state of the item it was judged against).
    distrusted: an earlier operation showed that the policy and the application disagree."""
    op = Envelope.model_validate(row["envelope"])
    policy, adapter = registry.lookup(row["application_id"])
    evidence = load_evidence(db, row["operation_uid"])
    snap = adapter.read_snapshot(op.resource_type, op.resource_id)
    # allowing an operation although its key was revoked, or over the daily limit, does not approve its content
    about_content = [e for e in evidence if e["reason_ref"] not in (NEEDS_REVIEW, *HOLDS)]
    try:
        verdict = policy.evaluate(op, snap, pending, [], about_content)
    except Exception:       # a broken rule must not block the item forever, and must never mean PASS
        log.exception("the policy failed for operation %s", row["operation_uid"])
        verdict = PolicyResult(outcome="UNKNOWN", reason="MODEL_INCOMPLETE", bound_status="UNBOUNDED")
    results = {"policy": verdict,
               "precondition": check_precondition(op, snap, pending),
               "dependencies": check_dependencies(db, op)}
    if distrusted:
        results["model"] = PolicyResult(outcome="UNKNOWN", reason="MODEL_INCOMPLETE",
                                        bound_status="UNBOUNDED")
    results = {name: r for name, r in results.items() if r is not None}
    status, reason = decide(list(results.values()))
    status, reason = save_decision(db, row["operation_uid"], results, snap.version, status, reason, len(evidence))
    return status, reason, snap

def save_decision(db, uid, results, snapshot_version, status, reason, evidence_seen) -> tuple[str, str]:
    """Returns the decision that was saved. It is stricter if the key was revoked meanwhile."""
    with db.begin() as c:
        # Lock first. If a reviewer added evidence while we were thinking, judge again.
        now = c.execute(text("SELECT status FROM operations WHERE operation_uid = :u FOR UPDATE"),
                        {"u": uid}).scalar_one()
        if now in ("COMMITTED", "REJECTED", "CLOSED"):
            raise RuntimeError("another worker already finished this operation")
        problem = key_problem(c, uid)
        if problem and status != "REJECTED":
            status, reason = ("REJECTED" if problem == DECLINED else "QUARANTINED"), problem
            results = results | {"key": PolicyResult(outcome="FAIL" if problem == DECLINED else "UNKNOWN",
                                                     reason=problem, bound_status="COMPLETE")}
        evidence_now = c.execute(text("SELECT count(*) FROM review_evidence WHERE operation_uid = :u"),
                                 {"u": uid}).scalar_one()
        for name, r in results.items():
            c.execute(text("""
                INSERT INTO validation_results
                  (operation_uid, validator, outcome, reason_code, snapshot_version)
                VALUES (:u, :n, :o, :r, :v)"""),
                {"u": uid, "n": name, "o": r.outcome, "r": r.reason, "v": snapshot_version})
        set_status(c, uid, status, reason)
        if status == "QUARANTINED" and evidence_now > evidence_seen:
            c.execute(text("UPDATE operations SET needs_evaluation = true WHERE operation_uid = :u"),
                      {"u": uid})
    return status, reason

def set_status(c, uid, status, reason) -> None:
    """Changes only an operation that is still open."""
    changed = c.execute(text(f"""
        UPDATE operations SET status = :s, reason_code = :r,
          needs_evaluation = false, updated_at = now()
        WHERE operation_uid = :u AND status IN {PENDING}"""), {"s": status, "r": reason, "u": uid}).rowcount
    if not changed:
        return
    if status == "QUARANTINED":
        c.execute(text("""
            INSERT INTO quarantine_records (operation_uid, reason_code, expires_at)
            VALUES (:u, :r, now() + interval '7 days')
            ON CONFLICT (operation_uid) DO UPDATE SET reason_code = excluded.reason_code"""),
            {"u": uid, "r": reason})
    else:
        c.execute(text("DELETE FROM quarantine_records WHERE operation_uid = :u"), {"u": uid})
