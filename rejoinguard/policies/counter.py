from rejoinguard.contracts.envelope import Envelope
from rejoinguard.contracts.ports import PolicyResult, Snapshot

def stock_bounds(stock, pending):
    """pending: (op_id, change, uncommitted_hard_dep_ids) in queue order"""
    if len(pending) > 12:
        return (stock + sum(c for _, c, _ in pending if c < 0),
                stock + sum(c for _, c, _ in pending if c > 0), "CONSERVATIVE")
    states = {frozenset(): stock}
    for op_id, change, deps in pending:
        for chosen, value in list(states.items()):
            if set(deps) <= chosen:
                states[chosen | {op_id}] = value + change
    return min(states.values()), max(states.values()), "COMPLETE"

def op_key(op: Envelope): return (op.client_id, op.operation_id)

class StockPolicy:
    """Stock never goes below zero. The two action names can be changed for other applications."""

    def __init__(self, review_above: int = 400, increase: str = "receipt", decrease: str = "sale"):
        self.review_above, self.increase, self.decrease = review_above, increase, decrease

    def authorize(self, op, limits):
        q = op.payload.get("quantity")
        if set(op.payload) != {"quantity"} or type(q) is not int or q <= 0:
            return "PAYLOAD_INVALID"
        if op.action not in (self.increase, self.decrease):
            return "UNAUTHORIZED_ACTION"
        if op.action == self.increase and q > limits.get(f"max_{self.increase}", 0):
            return "GRANT_LIMIT_EXCEEDED"
        return None

    def _bounds(self, snap, pending):
        ids = {op_key(p) for p in pending}
        rows = [(op_key(p),
                 p.payload["quantity"] * (1 if p.action == self.increase else -1),
                 [d for d in ((x.client_id, x.operation_id) for x in p.declared_dependencies)
                  if d in ids]) for p in pending]
        return stock_bounds(snap.state["quantity"], rows)

    def evaluate(self, op, snap: Snapshot, pending, missing, evidence) -> PolicyResult:
        def answer(outcome, reason, bound="COMPLETE"):
            return PolicyResult(outcome=outcome, reason=reason, bound_status=bound)
        if "quantity" not in snap.state:
            return answer("FAIL", "UNKNOWN_RESOURCE")
        q = op.payload["quantity"]
        if op.action == self.increase:
            findings = [e["finding"] for e in evidence if e["kind"] == "CONFIRMATION"]
            if "NOT_SATISFIED" in findings:
                return answer("FAIL", "REVIEW_DECLINED")
            if q > self.review_above and "SATISFIED" not in findings:
                return answer("UNKNOWN", "REVIEW_REQUIRED")
            return answer("PASS", "OK")
        if missing:
            return answer("UNKNOWN", "EVIDENCE_MISSING", "UNBOUNDED")
        low, high, bound = self._bounds(snap, pending)
        if low >= q: return answer("PASS", "OK", bound)
        if high < q: return answer("FAIL", "BOUND_INVALID", bound)
        return answer("UNKNOWN", "BOUND_AMBIGUOUS", bound)

    def can_reorder(self, earlier, op, snap):
        if op.action != self.decrease or "quantity" not in snap.state:
            return "UNSAFE"
        if any(x.client_precondition_version is not None for x in [op, *earlier]):
            return "UNSAFE"
        low, _, _ = self._bounds(snap, earlier)
        return "SAFE" if low >= op.payload["quantity"] else "UNSAFE"

    def derive_dependencies(self, op, snap): return []
    def reviewable_reasons(self): return ["REVIEW_REQUIRED"]
