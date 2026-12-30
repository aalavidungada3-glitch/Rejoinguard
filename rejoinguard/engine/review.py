from sqlalchemy import text
from rejoinguard import registry
from rejoinguard.db.audit import audit
from rejoinguard.engine.trust import NEEDS_REVIEW
from rejoinguard.intake.daily_limit import HOLDS

class ReviewError(Exception):
    """code is NOT_FOUND, FORBIDDEN or NOT_REVIEWABLE."""
    def __init__(self, code):
        super().__init__(code)
        self.code = code

def confirm(db, reviewer: dict, operation_uid: str, satisfied: bool, justification: str) -> None:
    """Adds evidence and asks for a new decision. It never changes the decision itself."""
    if reviewer["role"] != "REVIEWER":
        raise ReviewError("FORBIDDEN")
    if not justification.strip():
        raise ReviewError("NOT_REVIEWABLE")
    with db.begin() as c:
        row = c.execute(text("""
            SELECT application_id, status, reason_code FROM operations
            WHERE operation_uid = :u AND tenant_id = :t FOR UPDATE"""),
            {"u": operation_uid, "t": reviewer["tenant_id"]}).mappings().first()
        if row is None:
            raise ReviewError("NOT_FOUND")
        policy, _ = registry.lookup(row["application_id"])
        before_queue = row["status"] == "WAITING_DEPENDENCY" and row["reason_code"] in HOLDS
        in_queue = row["status"] == "QUARANTINED" and row["reason_code"] in [NEEDS_REVIEW, *policy.reviewable_reasons()]
        if not (before_queue or in_queue):
            raise ReviewError("NOT_REVIEWABLE")
        finding = "SATISFIED" if satisfied else "NOT_SATISFIED"
        c.execute(text("""
            INSERT INTO review_evidence
              (operation_uid, reason_ref, kind, finding, reviewer_id, justification)
            VALUES (:u, :r, 'CONFIRMATION', :f, :p, :j)"""),
            {"u": operation_uid, "r": row["reason_code"], "f": finding,
             "p": reviewer["principal_id"], "j": justification})
        if in_queue:        # the worker looks at waiting requests by itself
            c.execute(text("UPDATE operations SET needs_evaluation = true WHERE operation_uid = :u"),
                      {"u": operation_uid})
        audit(c, reviewer["tenant_id"], reviewer["principal_id"], "REVIEW", operation_uid, finding)

def close(db, reviewer: dict, operation_uid: str, justification: str) -> None:
    """Asks for an operation to be closed. The worker does it, so it can never clash with a commit."""
    if reviewer["role"] != "REVIEWER":
        raise ReviewError("FORBIDDEN")
    if not justification.strip():
        raise ReviewError("NOT_REVIEWABLE")
    with db.begin() as c:
        row = c.execute(text("""
            SELECT status, reason_code FROM operations
            WHERE operation_uid = :u AND tenant_id = :t FOR UPDATE"""),
            {"u": operation_uid, "t": reviewer["tenant_id"]}).mappings().first()
        if row is None:
            raise ReviewError("NOT_FOUND")
        if row["status"] == "WAITING_DEPENDENCY":       # not in any queue, so it can close at once
            c.execute(text("UPDATE operations SET status = 'CLOSED', reason_code = 'REVIEWER_CLOSED',"
                           " updated_at = now() WHERE operation_uid = :u"), {"u": operation_uid})
        elif row["status"] in ("VALIDATED", "QUARANTINED", "ACCEPTED_PENDING_COMMIT"):
            c.execute(text("UPDATE operations SET close_requested = 'REVIEWER_CLOSED'"
                           " WHERE operation_uid = :u"), {"u": operation_uid})
        else:
            raise ReviewError("NOT_REVIEWABLE")
        c.execute(text("""
            INSERT INTO review_evidence (operation_uid, reason_ref, kind, reviewer_id, justification)
            VALUES (:u, :r, 'CLOSURE', :p, :j)"""),
            {"u": operation_uid, "r": row["reason_code"] or row["status"],
             "p": reviewer["principal_id"], "j": justification})
        audit(c, reviewer["tenant_id"], reviewer["principal_id"], "REVIEW", operation_uid, "CLOSURE")
