"""The eight signals of a request, from RejoinGuard's own tables. They must be the same numbers as in
eval/risk/features.py, because the model was trained with those. tests/test_risk_database.py compares both.

Call only while the item's row in resource_queues is locked. Otherwise requests that arrive at the same moment do not
see each other. The request itself must not be in the chain yet."""
from sqlalchemy import text
from rejoinguard.contracts.canonical import canonical
from rejoinguard.risk.forest import Signals

ENOUGH = 20         # with fewer committed requests in 28 days, a device gets no score

# One statement, because every round trip to the database takes time while the item is locked.
# MATERIALIZED makes the database find the few requests with this name through the index. Otherwise it may read the whole table.
# A committed row is never changed again, so updated_at says when it took effect.
QUERY = """
  WITH at AS MATERIALIZED (SELECT coalesce(CAST(:now AS timestamptz), now()) AS now),
  past AS MATERIALIZED (
    SELECT count(*) AS n, count(*) FILTER (WHERE envelope ->> 'action' = :a) AS same,
      extract(epoch FROM (SELECT now FROM at) - min(chain_verified_at)) / 86400 AS days
    FROM operations WHERE tenant_id = :t AND client_id = :c AND status = 'COMMITTED'
      AND chain_verified_at > (SELECT now FROM at) - interval '28 days'),
  named AS MATERIALIZED (
    SELECT resource_key, client_id, envelope ->> 'action' AS action, chain_verified_at, updated_at, resource_queue_index
    FROM operations WHERE status = 'COMMITTED' AND envelope -> 'payload' @> CAST(:name AS jsonb)
      AND tenant_id = :t AND application_id = :app)
  SELECT past.n, past.same AS past_same, past.days,
    (SELECT count(*) FROM operations WHERE tenant_id = :t AND client_id = :c AND resource_key = :k
      AND envelope ->> 'action' = :a AND chain_verified_at > (SELECT now FROM at) - interval '24 hours') AS same,
    (SELECT count(DISTINCT resource_key) FROM operations WHERE tenant_id = :t AND client_id = :c AND resource_key <> :k
      AND chain_verified_at > (SELECT now FROM at) - interval '24 hours') AS other_items,
    (SELECT count(*) FROM operations WHERE resource_key = :k
      AND chain_verified_at > (SELECT now FROM at) - interval '24 hours') AS here,
    (SELECT count(*) FROM operations WHERE tenant_id = :t AND client_id = :c AND resource_key = :k
      AND chain_verified_at > (SELECT now FROM at) - interval '24 hours') AS mine_here,
    EXISTS (SELECT 1 FROM operations WHERE tenant_id = :t AND client_id = :c AND resource_key = :k
      AND status = 'COMMITTED') AS changed_before,
    EXISTS (SELECT 1 FROM named) AS known_name,
    coalesce((SELECT client_id <> :c AND action <> :a AND chain_verified_at > (SELECT now FROM at) - interval '24 hours'
      FROM named WHERE resource_key = :k ORDER BY updated_at DESC, resource_queue_index DESC LIMIT 1), false) AS undoes_other
  FROM past"""

def signals(c, env, rkey, subject_field: str | None, now=None) -> Signals | None:
    """subject_field: which part of the payload is the user name, or None. now: only for tests. Returns None for a device
    with too little history."""
    name = env.payload.get(subject_field) if subject_field else None
    r = c.execute(text(QUERY), {
        "t": env.tenant_id, "c": env.client_id, "a": env.action, "k": rkey, "app": env.application_id, "now": now,
        "name": None if name is None else canonical({subject_field: name})}).one()      # nothing contains NULL
    if r.n < ENOUGH:
        return None
    usual = r.past_same / min(max(float(r.days), 1), 28)
    return Signals(same_today=r.same, vs_usual=(r.same + 1) / (usual + 1), items_today=r.other_items + 1,
                   new_item=int(not r.changed_before), action_share=r.past_same / r.n,
                   new_name=None if name is None else int(not r.known_name),
                   undoes_other=None if name is None else int(r.undoes_other), share_today=(r.mine_here + 1) / (r.here + 1))
