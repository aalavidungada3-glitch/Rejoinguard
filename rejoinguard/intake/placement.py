"""Decides whether a verified operation can join its item's queue now, must wait, or has failed."""
import hashlib
from dataclasses import dataclass
from urllib.parse import quote
from sqlalchemy import text
from rejoinguard.db.audit import audit
from rejoinguard.intake import daily_limit
from rejoinguard.risk import check as risk

CLIENT_QUOTA = 3          # undecided operations one device may have on one item
MAX_WAITING = 500         # waiting operations one device may have in total
MAX_DEPENDENCIES = 16
MAX_TENANT = 20_000       # unfinished operations one tenant may have

class Deferred(Exception):
    """Nothing may be saved. The device must send the same text again later."""
    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason

@dataclass
class Place:
    status: str           # VALIDATED, WAITING_DEPENDENCY or REJECTED
    reason: str | None = None
    index: int | None = None
    score: risk.Score | None = None     # new, and not saved yet

def resource_key(env) -> str:
    parts = (env.tenant_id, env.application_id, env.resource_type, env.resource_id)
    key = "/".join(quote(p, safe="") for p in parts)    # "a/b" can never look like two parts
    return key if len(key) <= 500 else "sha256:" + hashlib.sha256(key.encode()).hexdigest()

def find_operation(c, tenant_id, client_id, operation_id) -> dict | None:
    """Finds an operation. If it was replaced after an epoch change, finds its replacement."""
    replaced = None
    while True:
        row = c.execute(text("""
            SELECT operation_uid, status, resource_key, payload_hash, chain_verified_at,
                   envelope ->> 'action' AS action FROM operations
            WHERE tenant_id = :t AND client_id = :c AND operation_id = :o"""),
            {"t": tenant_id, "c": client_id, "o": operation_id}).mappings().first()
        if row is None:
            return None
        if replaced and any(row[k] != replaced[k] for k in ("action", "resource_key", "payload_hash")):
            return dict(row) | {"status": "REJECTED"}      # a different replacement does not count
        if not was_never_in_chain(row):
            return dict(row)
        successor = c.execute(text("""
            SELECT operation_id FROM operations
            WHERE tenant_id = :t AND client_id = :c AND supersedes_operation_id = :o"""),
            {"t": tenant_id, "c": client_id, "o": operation_id}).mappings().first()
        if successor is None:
            return dict(row) | {"status": "SUPERSEDED"}
        replaced, operation_id = row, successor["operation_id"]

def was_never_in_chain(row) -> bool:
    return row["status"] == "SUPERSEDED" or (
        row["status"] == "REJECTED" and row["chain_verified_at"] is None)

def dependency_problem(c, env) -> Place | None:
    """None means every prerequisite is committed or already queued ahead."""
    waiting = False
    for d in env.declared_dependencies:
        if (d.client_id, d.operation_id) == (env.client_id, env.operation_id):
            return Place("REJECTED", "DEP_CYCLE")
        row = find_operation(c, env.tenant_id, d.client_id, d.operation_id)
        if row is None or row["status"] in ("BUFFERED_GAP", "WAITING_DEPENDENCY", "SUPERSEDED"):
            waiting = True
        elif row["resource_key"] != resource_key(env):
            return Place("REJECTED", "DEP_CROSS_RESOURCE_UNSUPPORTED")
        elif row["status"] in ("REJECTED", "CLOSED"):
            return Place("REJECTED", "HARD_DEP_UNSATISFIED")
    return Place("WAITING_DEPENDENCY", "DEP_WAIT") if waiting else None

def quota_full(c, env, rkey) -> bool:
    """True if this device already has enough undecided work here, or older work still waiting."""
    who = {"t": env.tenant_id, "c": env.client_id, "k": rkey, "e": env.epoch, "s": env.sequence,
           "line": ["CLIENT_QUOTA_WAIT", *daily_limit.HOLDS]}
    undecided = c.execute(text("""
        SELECT count(*) FROM operations WHERE resource_key = :k AND tenant_id = :t AND client_id = :c
          AND status IN ('VALIDATED','QUARANTINED')"""), who).scalar_one()
    older = c.execute(text("""
        SELECT count(*) FROM operations WHERE resource_key = :k AND tenant_id = :t AND client_id = :c
          AND status = 'WAITING_DEPENDENCY' AND reason_code = ANY(:line)
          AND (epoch, sequence) < (:e, :s)"""), who).scalar_one()
    return undecided >= CLIENT_QUOTA or older > 0

def find_place(c, env) -> Place:
    """Takes L2, the short lock on the item's queue row, before looking at anything."""
    if len(env.declared_dependencies) > MAX_DEPENDENCIES:
        return Place("REJECTED", "DEP_LIMIT")
    rkey = resource_key(env)
    c.execute(text("INSERT INTO resource_queues (resource_key) VALUES (:k) ON CONFLICT DO NOTHING"),
              {"k": rkey})
    queue = c.execute(text("""
        SELECT next_queue_index, admission_limit, (
            SELECT CASE WHEN coalesce(r.held, false) THEN 'MARKED' ELSE 'JOINED' END
            FROM operations o LEFT JOIN risk_scores r USING (operation_uid)
            WHERE o.tenant_id = :t AND o.client_id = :c AND o.operation_id = :o AND o.chain_verified_at IS NOT NULL) AS earlier
        FROM resource_queues WHERE resource_key = :k FOR UPDATE"""),
        {"k": rkey, "t": env.tenant_id, "c": env.client_id, "o": env.operation_id}).mappings().one()
    # before anything can return, so that naming a prerequisite is no way around the score
    # a request that joined the chain earlier keeps its saved result, and never gets a new score
    score = None if queue["earlier"] else risk.assess(c, env, rkey)
    place = place_in(c, env, rkey, queue, queue["earlier"] == "MARKED" or bool(score and score.held))
    place.score = score
    return place

def place_in(c, env, rkey, queue, marked) -> Place:
    """marked: its risk score asks for a reviewer."""
    problem = dependency_problem(c, env)
    if problem:
        return problem
    stop = daily_limit.ask(c, env, rkey)
    # a marked request needs the answer in any case, so the reviewer sees it now and not after a wait for the quota
    if marked and (stop is None or stop[1] == "CLIENT_QUOTA_WAIT") and not daily_limit.answer(c, env):
        stop = ("WAITING_DEPENDENCY", daily_limit.RISK)
    if stop:
        return Place(*stop)
    if quota_full(c, env, rkey):
        return Place("WAITING_DEPENDENCY", "CLIENT_QUOTA_WAIT")
    pending = c.execute(text("""
        SELECT count(*) FROM operations WHERE resource_key = :k AND status IN
          ('VALIDATED','QUARANTINED','ACCEPTED_PENDING_COMMIT')"""), {"k": rkey}).scalar_one()
    if pending >= queue["admission_limit"]:
        raise Deferred("RESOURCE_BUSY")
    c.execute(text("UPDATE resource_queues SET next_queue_index = next_queue_index + 1"
                   " WHERE resource_key = :k"), {"k": rkey})
    return Place("VALIDATED", None, queue["next_queue_index"])

def save_place(c, uid, place: Place) -> None:
    c.execute(text("""
        UPDATE operations SET status = :s, reason_code = :r, resource_queue_index = :i,
          needs_evaluation = :work, updated_at = now()
        WHERE operation_uid = :u"""),
        {"s": place.status, "r": place.reason, "i": place.index,
         "work": place.status == "VALIDATED", "u": uid})
    if place.reason in daily_limit.HOLDS:       # happens once: from here only a reviewer's answer or time moves it
        who = c.execute(text("SELECT tenant_id, client_id, operation_id FROM operations WHERE operation_uid = :u"), {"u": uid}).one()
        audit(c, who.tenant_id, who.client_id, "HELD_BEFORE_QUEUE", who.operation_id, place.reason)
