from rejoinguard.contracts.ports import PolicyResult

def decide(results: list[PolicyResult]) -> tuple[str, str]:
    """Returns (new operation status, reason code)."""
    if not results:
        return "QUARANTINED", "MODEL_INCOMPLETE"
    for outcome, status in (("FAIL", "REJECTED"), ("UNKNOWN", "QUARANTINED")):
        for r in results:
            if r.outcome == outcome:
                return status, r.reason
    return "ACCEPTED_PENDING_COMMIT", "OK"
