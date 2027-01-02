"""The daily limit of a permission: {"users": "field-*", "per_day": 3}. More requests than that wait for a
reviewer, before they get a queue place, so they hold up nobody else."""
from fnmatch import fnmatchcase
import logging
from typing import NamedTuple
from sqlalchemy import text
from rejoinguard import registry

log = logging.getLogger("daily_limit")
REVIEW = "DAILY_LIMIT_REVIEW"
RISK = "RISK_REVIEW"        # held by its risk score, see rejoinguard/risk/check.py
# why a request waits before the queue: its reason after a decline. One answer is enough, whatever it was held for
HOLDS = {REVIEW: "DAILY_LIMIT_DECLINED", RISK: "RISK_DECLINED"}

class Usage(NamedTuple):
    committed: int      # free requests that took effect
    undecided: int      # free requests that are still in the queue
    allowed: int        # requests that a reviewer allowed in the last 24 hours. They use up nothing

def check(value) -> int:
    if type(value) is not int or value < 1:     # not isinstance: True would count as 1
        raise ValueError("per_day must be a whole number of at least 1")
    return value

def strictest(limits: list[dict]) -> int | None:
    return min((check(x["per_day"]) for x in limits if "per_day" in x), default=None)

def matching(c, env) -> list[dict]:
    rows = c.execute(text("""
        SELECT resource_scope, limits FROM client_grants
        WHERE tenant_id = :t AND client_id = :c AND action = :a AND resource_type = :r"""),
        {"t": env.tenant_id, "c": env.client_id, "a": env.action, "r": env.resource_type}).mappings()
    return [r["limits"] for r in rows if fnmatchcase(env.resource_id, r["resource_scope"])]

def permissions(env, policy, limits: list[dict]) -> tuple[list[dict], str]:
    """Returns the permissions that allow this request, and why the last of the others does not."""
    allow, reason = [], "UNAUTHORIZED_ACTION"
    for x in limits:
        try:
            problem = policy.authorize(env, x)
        except Exception:       # for example {"max_receipt": "1000"}: text instead of a number
            log.exception("a permission of %s cannot be used", env.client_id)
            problem = "PERMISSION_INVALID"
        if problem is None: allow.append(x)
        else: reason = problem
    return allow, reason

def usage(c, tenant_id, client_id, rkey, action, operation_id=None) -> Usage:
    """Counts one device's requests with this action on this item. The 24 hours end when operation_id joined the
    chain, or now if it is new: otherwise requests could wait until the earlier ones are forgotten.
    One statement, so a request that is just being committed is never missed."""
    return Usage(*c.execute(text("""
        WITH mine AS (
          SELECT o.status, o.chain_verified_at AS at, EXISTS (SELECT 1 FROM review_evidence e
              WHERE e.operation_uid = o.operation_uid AND e.kind = 'CONFIRMATION' AND e.finding = 'SATISFIED'
                AND e.reason_ref = ANY(:holds)) AS allowed,
            EXISTS (SELECT 1 FROM review_evidence e
              WHERE e.operation_uid = o.operation_uid AND e.kind = 'CONFIRMATION' AND e.finding = 'SATISFIED'
                AND e.reason_ref = ANY(:holds) AND e.created_at > now() - interval '24 hours') AS allowed_today
          FROM operations o WHERE o.resource_key = :k AND o.tenant_id = :t AND o.client_id = :c
            AND o.envelope ->> 'action' = :a),
        start AS (
          SELECT coalesce((SELECT chain_verified_at FROM operations
            WHERE tenant_id = :t AND client_id = :c AND operation_id = :o), now()) - interval '24 hours' AS at)
        SELECT count(*) FILTER (WHERE NOT allowed AND mine.at > start.at AND status = 'COMMITTED'),
          count(*) FILTER (WHERE NOT allowed AND mine.at > start.at
            AND status IN ('VALIDATED','QUARANTINED','ACCEPTED_PENDING_COMMIT')),
          count(*) FILTER (WHERE allowed_today)
        FROM mine CROSS JOIN start"""),
        {"t": tenant_id, "c": client_id, "k": rkey, "a": action, "o": operation_id, "holds": list(HOLDS)}).one())

def verdict(used: Usage, per_day: int) -> str:
    if used.committed >= per_day: return "HOLD"
    # undecided requests may still fail, and nobody should need a reviewer because of them
    return "WAIT" if used.committed + used.undecided >= per_day else "PASS"

def answer(c, env) -> tuple[str, bool] | None:
    """(the reason it was held for, allowed or not), once a reviewer has answered. One decline is enough."""
    row = c.execute(text("""
        SELECT e.reason_ref, e.finding = 'SATISFIED' AS allowed FROM review_evidence e JOIN operations o USING (operation_uid)
        WHERE o.tenant_id = :t AND o.client_id = :c AND o.operation_id = :o
          AND e.kind = 'CONFIRMATION' AND e.reason_ref = ANY(:holds)
        ORDER BY allowed LIMIT 1"""),
        {"t": env.tenant_id, "c": env.client_id, "o": env.operation_id, "holds": list(HOLDS)}).first()
    return tuple(row) if row else None

def ask(c, env, rkey) -> tuple[str, str] | None:
    """None: go on. Otherwise (status, reason). Call only while the item's queue row is locked."""
    given = answer(c, env)
    if given:
        return None if given[1] else ("REJECTED", HOLDS[given[0]])
    limits = matching(c, env)
    if not any("per_day" in x for x in limits):
        return None
    try:
        per_day = strictest(permissions(env, registry.lookup(env.application_id)[0], limits)[0])
    except ValueError:
        return "REJECTED", "PERMISSION_INVALID"
    if per_day is None:
        return None
    return {"PASS": None, "WAIT": ("WAITING_DEPENDENCY", "CLIENT_QUOTA_WAIT"),
            "HOLD": ("WAITING_DEPENDENCY", REVIEW)}[
        verdict(usage(c, env.tenant_id, env.client_id, rkey, env.action, env.operation_id), per_day)]
