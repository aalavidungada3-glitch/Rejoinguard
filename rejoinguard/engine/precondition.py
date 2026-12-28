from rejoinguard.contracts.ports import PolicyResult

def check_precondition(op, snap, pending) -> PolicyResult | None:
    """The device may say: apply only if the item is still at version N. None = nothing was asked."""
    want = op.client_precondition_version
    if want is None:
        return None
    if snap.version > want or (snap.version < want and not pending):
        outcome, reason = "FAIL", "STALE_PRECONDITION"
    elif pending:       # an earlier operation may still change the version
        outcome, reason = "UNKNOWN", "PRECONDITION_PENDING"
    else:
        outcome, reason = "PASS", "OK"
    return PolicyResult(outcome=outcome, reason=reason, bound_status="COMPLETE")
