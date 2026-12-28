from rejoinguard.contracts.ports import PolicyResult
from rejoinguard.intake.placement import find_operation

def check_dependencies(db, op) -> PolicyResult | None:
    """A prerequisite counts only once it is COMMITTED. None = the operation has none."""
    if not op.declared_dependencies:
        return None
    outcome, reason = "PASS", "OK"
    with db.connect() as c:
        for d in op.declared_dependencies:
            row = find_operation(c, op.tenant_id, d.client_id, d.operation_id)
            if row and row["status"] in ("REJECTED", "CLOSED"):
                outcome, reason = "FAIL", "HARD_DEP_UNSATISFIED"
                break
            if row is None or row["status"] != "COMMITTED":
                outcome, reason = "UNKNOWN", "DEP_UNRESOLVED"
    return PolicyResult(outcome=outcome, reason=reason, bound_status="COMPLETE")
