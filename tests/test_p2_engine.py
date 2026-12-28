from sqlalchemy import text
from rejoinguard import registry
from rejoinguard.contracts.ports import PolicyResult
from rejoinguard.contracts.signing import operation_digest, payload_hash
from rejoinguard.engine.decision import decide
from rejoinguard.engine.locks import lock_engine, resource_lock
from rejoinguard.worker import run_once
from tests.conftest import URL
from tests.fakes import FakeAdapter, FakePolicy
from tests.test_contracts import make

KEY = "t1/textile-wms/sku_stock/SKU-A"

def add(db, n, **changes):
    """Puts operation n straight into the queue, without Person 1's admission code."""
    env = make(operation_id=f"op-{n}", sequence=n, **changes)
    with db.begin() as c:
        c.execute(text("INSERT INTO applications VALUES ('t1','textile-wms','Textile') ON CONFLICT DO NOTHING"))
        c.execute(text("INSERT INTO clients (tenant_id, client_id, application_id)"
                       " VALUES ('t1','scanner-1','textile-wms') ON CONFLICT DO NOTHING"))
        c.execute(text("INSERT INTO client_keys (tenant_id, client_id, key_id, public_key)"
                       " VALUES ('t1','scanner-1','k1', decode(repeat('00', 32), 'hex')) ON CONFLICT DO NOTHING"))
        c.execute(text("""
            INSERT INTO operations (tenant_id, application_id, client_id, operation_id, epoch, sequence,
              envelope, operation_digest, payload_hash, prev_hash, resource_key,
              resource_queue_index, status, needs_evaluation, chain_verified_at)
            VALUES ('t1','textile-wms','scanner-1', :o, 1, :n, CAST(:e AS jsonb), :d, :p, 'x', :k,
              :n, 'VALIDATED', true, now())"""),
            {"o": env.operation_id, "n": n, "e": env.model_dump_json(),
             "d": operation_digest(env), "p": payload_hash(env), "k": KEY})

def statuses(db):
    with db.connect() as c:
        return c.execute(text("SELECT status FROM operations ORDER BY sequence")).scalars().all()

def result(outcome):
    return PolicyResult(outcome=outcome, reason=outcome, bound_status="COMPLETE")

def test_fail_beats_unknown_beats_pass():
    assert decide([result("PASS"), result("UNKNOWN"), result("FAIL")])[0] == "REJECTED"
    assert decide([result("PASS"), result("UNKNOWN")])[0] == "QUARANTINED"
    assert decide([result("PASS")])[0] == "ACCEPTED_PENDING_COMMIT"
    assert decide([])[0] == "QUARANTINED"

class SpyPolicy(FakePolicy):
    seen = None
    def evaluate(self, op, snap, pending, missing, evidence):
        self.seen[op.operation_id] = [p.operation_id for p in pending]
        return result("FAIL" if op.operation_id == "op-2" else "UNKNOWN")

def test_queue_order_and_rejected_not_pending(rg_db):
    spy = SpyPolicy(); spy.seen = {}
    registry.register("textile-wms", spy, FakeAdapter())
    for n in (1, 2, 3): add(rg_db, n)
    assert run_once(rg_db, lock_engine(URL)) == 1
    assert spy.seen == {"op-1": [], "op-2": ["op-1"], "op-3": ["op-1"]}
    assert statuses(rg_db) == ["QUARANTINED", "REJECTED", "QUARANTINED"]
    assert run_once(rg_db, lock_engine(URL)) == 0

def test_busy_resource_is_skipped(rg_db):
    registry.register("textile-wms", FakePolicy(), FakeAdapter())
    add(rg_db, 1)
    locks = lock_engine(URL)
    with resource_lock(locks, KEY) as mine:
        assert mine
        run_once(rg_db, locks)
        assert statuses(rg_db) == ["VALIDATED"]
    run_once(rg_db, locks)
    assert statuses(rg_db) == ["COMMITTED"]
