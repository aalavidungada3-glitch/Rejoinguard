"""Rules for the privileged-access application.

A system always has at least one administrator, and never more than its limit.
A one-time code works once."""
import re
from fnmatch import fnmatchcase
from itertools import combinations
from rejoinguard.contracts.envelope import Envelope
from rejoinguard.contracts.ports import PolicyResult, Snapshot

USER = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")      # one spelling for each user name
MAX_RAISE = 100         # the most that one request may ask for
EXACT = 8               # up to this many operations ahead, every possible future is tried

def op_key(op: Envelope): return (op.client_id, op.operation_id)

def after(limit: int, admins: frozenset, op: Envelope):
    """The next (limit, admins), or None if the application must refuse the operation."""
    if op.action == "raise_limit":
        return limit + op.payload["by"], admins
    user = op.payload["user"]
    if op.action == "grant_admin":
        return (limit, admins | {user}) if user not in admins and len(admins) < limit else None
    return (limit, admins - {user}) if user in admins and len(admins) > 1 else None

def refusal(limit, admins, op) -> str:
    """Why `after` said None."""
    if op.action == "grant_admin":
        return "ALREADY_ADMIN" if op.payload["user"] in admins else "LIMIT_REACHED"
    return "LAST_ADMIN" if op.payload["user"] in admins else "NOT_ADMIN"

def play(start, ops, stopped=frozenset()):
    """Runs ops in order. Returns the final state and which of them took effect.
    stopped: those that a reviewer or a time limit ends before their turn."""
    state, done, here = start, set(), {op_key(o) for o in ops}
    for op in ops:
        needs = {(d.client_id, d.operation_id) for d in op.declared_dependencies} & here
        new = after(*state, op) if op_key(op) not in stopped and needs <= done else None
        if new is not None:
            state = new
            done.add(op_key(op))
    return state, done

def futures(ops):
    """Every way in which operations that are still waiting can end."""
    keys = [op_key(o) for o in ops]
    for n in range(len(keys) + 1):
        yield from map(frozenset, combinations(keys, n))

class AccessPolicy:
    def authorize(self, op, limits):
        """Limits on a permission: {"users": "field-*"} or {"max_raise": 2}. Missing means none."""
        if op.resource_type == "access_code":
            if op.action != "redeem":
                return "UNAUTHORIZED_ACTION"
            return None if self._user(op) else "PAYLOAD_INVALID"
        if op.resource_type != "admin_access" or op.action not in ("grant_admin", "revoke_admin", "raise_limit"):
            return "UNAUTHORIZED_ACTION"
        if op.action == "raise_limit":
            by = op.payload.get("by")
            if set(op.payload) != {"by"} or type(by) is not int or not 1 <= by <= MAX_RAISE:
                return "PAYLOAD_INVALID"
            return None if by <= limits.get("max_raise", 0) else "GRANT_LIMIT_EXCEEDED"
        user = self._user(op)
        if user is None:
            return "PAYLOAD_INVALID"
        return None if fnmatchcase(user, limits.get("users", "")) else "GRANT_LIMIT_EXCEEDED"

    def _user(self, op):
        user = op.payload.get("user")
        ok = set(op.payload) == {"user"} and type(user) is str and USER.fullmatch(user)
        return user if ok else None

    def evaluate(self, op, snap: Snapshot, pending, missing, evidence) -> PolicyResult:
        def answer(outcome, reason="OK", bound="COMPLETE"):
            return PolicyResult(outcome=outcome, reason=reason, bound_status=bound)
        if op.resource_type == "access_code":
            if not snap.state["known"]: return answer("FAIL", "UNKNOWN_CODE")
            if snap.state["used"]: return answer("FAIL", "CODE_ALREADY_USED")
            if missing: return answer("UNKNOWN", "EVIDENCE_MISSING", "UNBOUNDED")
            return answer("UNKNOWN", "BOUND_AMBIGUOUS") if pending else answer("PASS")
        if "limit" not in snap.state:
            return answer("FAIL", "UNKNOWN_RESOURCE")
        if op.action == "raise_limit":      # more administrators always need a second person
            findings = [e["finding"] for e in evidence if e["kind"] == "CONFIRMATION"]
            if "NOT_SATISFIED" in findings: return answer("FAIL", "REVIEW_DECLINED")
            return answer("PASS") if "SATISFIED" in findings else answer("UNKNOWN", "REVIEW_REQUIRED")
        if missing:
            return answer("UNKNOWN", "EVIDENCE_MISSING", "UNBOUNDED")
        now = self._now(snap)
        if len(pending) <= EXACT:
            results = {after(*play(now, pending, s)[0], op) is not None for s in futures(pending)}
            bound = "COMPLETE"
        else:
            results, bound = self._estimate(now, pending, op), "CONSERVATIVE"
        if results == {True}: return answer("PASS", bound=bound)
        if results == {False}:
            why = refusal(*now, op) if after(*now, op) is None else "BOUND_INVALID"
            return answer("FAIL", why, bound)
        return answer("UNKNOWN", "BOUND_AMBIGUOUS", bound)

    def can_reorder(self, earlier, op, snap):
        """SAFE only if going first changes nothing: in every possible future, the same operations
        take effect and the final state is the same as in strict queue order."""
        if op.action not in ("grant_admin", "revoke_admin") or "limit" not in snap.state:
            return "UNSAFE"
        if any(x.client_precondition_version is not None for x in [op, *earlier]):
            return "UNSAFE"
        if {(d.client_id, d.operation_id) for d in op.declared_dependencies} & {op_key(e) for e in earlier}:
            return "UNSAFE"
        now = self._now(snap)
        if len(earlier) > EXACT:
            return "SAFE" if self._room_for_all(now, earlier, op) else "UNSAFE"
        same = all(play(now, [*earlier, op], s) == play(now, [op, *earlier], s) for s in futures(earlier))
        return "SAFE" if same else "UNSAFE"

    def _now(self, snap):
        return snap.state["limit"], frozenset(snap.state["admins"])

    # ---- long queues: quick bounds that may say "unsure" too often, but are never wrong

    def _counts(self, now, ops, op):
        limit, admins = now
        adds = sum(o.action == "grant_admin" for o in ops)
        removes = sum(o.action == "revoke_admin" for o in ops)
        raised = sum(o.payload["by"] for o in ops if o.action == "raise_limit")
        touched = any(o.payload.get("user") == op.payload["user"] for o in ops)
        return limit, len(admins), adds, removes, raised, touched, op.payload["user"] in admins

    def _estimate(self, now, ops, op) -> set[bool]:
        limit, count, adds, removes, raised, touched, is_admin = self._counts(now, ops, op)
        if touched:
            return {True, False}
        if op.action == "grant_admin":
            always = not is_admin and count + adds < limit
            never = is_admin or max(count - removes, 1) >= limit + raised
        else:
            always = is_admin and count - removes > 1
            never = not is_admin or count + adds <= 1
        return {True} if always else {False} if never else {True, False}

    def _room_for_all(self, now, ops, op) -> bool:
        """Everything ahead would work with or without op, so its place does not matter."""
        limit, count, adds, removes, _, touched, _ = self._counts(now, ops, op)
        return (self._estimate(now, ops, op) == {True} and not touched
                and count + adds <= limit and count - removes >= 1)

    def derive_dependencies(self, op, snap): return []
    def reviewable_reasons(self): return ["REVIEW_REQUIRED"]

    # ---- optional, for the risk check. Nothing here is part of a decision

    words = {"grant_admin": ("new administrator", "new administrators"), "revoke_admin": ("removed administrator", "removed administrators"),
             "raise_limit": ("higher limit", "higher limits")}
    subject_field = "user"      # where a request names a person
