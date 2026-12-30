"""Run by the worker every second: moves waiting operations on when they are ready."""
from sqlalchemy import text
from rejoinguard.contracts.envelope import Envelope
from rejoinguard.intake.daily_limit import HOLDS
from rejoinguard.intake.placement import Deferred, find_place, save_place

# Every operation that might be able to move. One that is held for a reviewer moves only after an answer. There is no LIMIT, so none can be starved.
READY = """
  SELECT w.operation_uid, w.tenant_id, w.client_id, w.resource_key, w.reason_code FROM operations w
  WHERE w.status = 'WAITING_DEPENDENCY'
    AND (w.reason_code IS NULL OR w.reason_code <> ALL(:holds) OR EXISTS (SELECT 1 FROM review_evidence e
      WHERE e.operation_uid = w.operation_uid AND e.kind = 'CONFIRMATION' AND e.reason_ref = w.reason_code))
    AND NOT EXISTS (
    SELECT 1 FROM operation_dependencies d LEFT JOIN operations p
      ON p.tenant_id = w.tenant_id AND p.client_id = d.dep_client_id AND p.operation_id = d.dep_operation_id
    WHERE d.operation_uid = w.operation_uid
      AND (p.operation_uid IS NULL OR p.status IN ('BUFFERED_GAP','WAITING_DEPENDENCY')
        OR ((p.status = 'SUPERSEDED' OR (p.status = 'REJECTED' AND p.chain_verified_at IS NULL))
          AND NOT EXISTS (SELECT 1 FROM operations s WHERE s.tenant_id = p.tenant_id
            AND s.client_id = p.client_id AND s.supersedes_operation_id = p.operation_id))))
  ORDER BY w.epoch, w.sequence, w.chain_verified_at"""

def release_waiting(db) -> int:
    """Returns how many operations stopped waiting."""
    moved = close_old(db) + reject_cycles(db)
    with db.connect() as c:
        ready = c.execute(text(READY), {"holds": list(HOLDS)}).mappings().all()
    over_quota = set()      # (tenant, device, item): the rest of that line cannot move either
    for r in ready:
        uid, line = r["operation_uid"], (r["tenant_id"], r["client_id"], r["resource_key"])
        if line in over_quota and r["reason_code"] == "CLIENT_QUOTA_WAIT":
            continue
        try:
            with db.begin() as c:
                row = c.execute(text("""
                    SELECT envelope FROM operations
                    WHERE operation_uid = :u AND status = 'WAITING_DEPENDENCY' FOR UPDATE"""),
                    {"u": uid}).mappings().first()
                if row is None:
                    continue        # another worker moved it
                place = find_place(c, Envelope.model_validate(row["envelope"]))
                save_place(c, uid, place)
                moved += place.status != "WAITING_DEPENDENCY"
                if place.reason == "CLIENT_QUOTA_WAIT":
                    over_quota.add(line)
        except Deferred:
            pass                    # the item is full, so try again next time
    return moved

def close_old(db) -> int:
    with db.begin() as c:
        return c.execute(text("""
            UPDATE operations SET status = 'CLOSED', reason_code = 'WAIT_TTL_EXPIRED', updated_at = now()
            WHERE status = 'WAITING_DEPENDENCY' AND chain_verified_at < now() - interval '7 days'""")).rowcount

def reject_cycles(db) -> int:
    """A waits for B and B waits for A: neither can ever run."""
    with db.connect() as c:
        rows = c.execute(text("""
            SELECT w.operation_uid AS a, p.operation_uid AS b
            FROM operations w JOIN operation_dependencies d ON d.operation_uid = w.operation_uid
            JOIN operations p ON p.tenant_id = w.tenant_id AND p.client_id = d.dep_client_id
              AND p.operation_id = d.dep_operation_id
            WHERE w.status = 'WAITING_DEPENDENCY' AND p.status = 'WAITING_DEPENDENCY'""")).mappings().all()
    stuck = in_cycles({(r["a"], r["b"]) for r in rows})
    if not stuck:
        return 0
    with db.begin() as c:
        for uid in sorted(stuck, key=str):
            c.execute(text("UPDATE operations SET status = 'REJECTED', reason_code = 'DEP_CYCLE',"
                           " updated_at = now() WHERE operation_uid = :u AND status = 'WAITING_DEPENDENCY'"),
                      {"u": uid})
    return len(stuck)

def in_cycles(edges: set[tuple]) -> set:
    """Peels away everything that only leads into or out of a cycle. The cycles remain."""
    while True:
        keep = {a for a, _ in edges} & {b for _, b in edges}
        smaller = {(a, b) for a, b in edges if a in keep and b in keep}
        if smaller == edges:
            return keep
        edges = smaller
