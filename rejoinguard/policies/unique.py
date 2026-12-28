import re
from rejoinguard.contracts.ports import PolicyResult

class UniquePolicy:
    """Each booking ID can be registered once."""

    def authorize(self, op, limits):
        if op.action != "register":
            return "UNAUTHORIZED_ACTION"
        holder = op.payload.get("holder")
        if set(op.payload) != {"holder"} or type(holder) is not str or not 1 <= len(holder) <= 100:
            return "PAYLOAD_INVALID"
        # one spelling per ID, so "room-1" and "ROOM-1" cannot both be booked
        if not re.fullmatch(r"[A-Z0-9-]{1,40}", op.resource_id):
            return "PAYLOAD_INVALID"
        return None

    def evaluate(self, op, snap, pending, missing, evidence) -> PolicyResult:
        if snap.state["taken"]:
            outcome, reason = "FAIL", "ALREADY_TAKEN"
        elif missing:
            outcome, reason = "UNKNOWN", "EVIDENCE_MISSING"
        elif pending:       # an earlier claim on this ID may still succeed
            outcome, reason = "UNKNOWN", "BOUND_AMBIGUOUS"
        else:
            outcome, reason = "PASS", "OK"
        return PolicyResult(outcome=outcome, reason=reason, bound_status="COMPLETE")

    def can_reorder(self, earlier, op, snap): return "UNSAFE"
    def derive_dependencies(self, op, snap): return []
    def reviewable_reasons(self): return []
