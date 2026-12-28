from concurrent.futures import ThreadPoolExecutor
import pytest
from sqlalchemy import text
from rejoinguard.adapters.textile import TextileAdapter
from rejoinguard.contracts.ports import Snapshot
from rejoinguard.contracts.signing import operation_digest
from rejoinguard.policies.counter import StockPolicy
from tests.test_contracts import make

SNAP = Snapshot(version=1, state={"quantity": 100})

def op(name, action, q, deps=()):
    return make(operation_id=name, action=action, payload={"quantity": q},
        declared_dependencies=[{"client_id": "scanner-1", "operation_id": d} for d in deps])

R, S = "receipt", "sale"

@pytest.mark.parametrize("scenario,pending,q,expected", [
    (7,  [op("r", R, 80)], 200, "FAIL"),
    (8,  [op("r", R, 120)], 200, "UNKNOWN"),
    (9,  [], 40, "PASS"),
    (10, [op("s", S, 80)], 40, "UNKNOWN"),
    (12, [], 120, "FAIL"),
    (13, [op("r", R, 50)], 120, "UNKNOWN"),
    (14, [op("r", R, 50), op("s", S, 80, ["r"])], 60, "PASS"),
])
def test_prd_scenarios(scenario, pending, q, expected):
    assert StockPolicy().evaluate(op("x", S, q), SNAP, pending, [], []).outcome == expected

def test_large_receipt_needs_review():
    p, big = StockPolicy(), op("r", R, 500)
    ok = [{"kind": "CONFIRMATION", "finding": "SATISFIED"}]
    no = [{"kind": "CONFIRMATION", "finding": "NOT_SATISFIED"}]
    assert p.evaluate(big, SNAP, [], [], []).reason == "REVIEW_REQUIRED"
    assert p.evaluate(big, SNAP, [], [], ok).outcome == "PASS"
    assert p.evaluate(big, SNAP, [], [], no).outcome == "FAIL"
    assert p.can_reorder([big], op("s", S, 40), SNAP) == "SAFE"
    assert p.can_reorder([big], op("s", S, 140), SNAP) == "UNSAFE"

def test_authorize():
    p = StockPolicy()
    assert p.authorize(op("r", R, 60), {"max_receipt": 50}) == "GRANT_LIMIT_EXCEEDED"
    assert p.authorize(op("s", S, -5), {}) == "PAYLOAD_INVALID"
    assert p.authorize(op("s", S, 5), {}) is None

def apply(a, o, version): return a.check_and_apply(o, operation_digest(o), version).outcome

def test_commit_once_then_retry(textile_db):
    a, sale = TextileAdapter(textile_db), op("s1", S, 40)
    assert apply(a, sale, 1) == "COMMITTED"
    assert apply(a, sale, 1) == "ALREADY_COMMITTED"
    assert a.check_and_apply(sale, "other", 2).outcome == "IDEMPOTENCY_CONFLICT"
    assert a.read_snapshot("sku_stock", "SKU-A") == Snapshot(version=2, state={"quantity": 60})

def test_refusals_change_nothing(textile_db):
    a = TextileAdapter(textile_db)
    assert apply(a, op("s1", S, 40), 9) == "CONFLICT"
    assert apply(a, op("s2", S, 101), 1) == "INVALID"
    assert apply(a, make(operation_id="s3", client_precondition_version=7), 1) == "PRECONDITION_FAILED"
    assert a.read_snapshot("sku_stock", "SKU-A") == SNAP
    with textile_db.connect() as c:
        assert c.execute(text("SELECT count(*) FROM applied_operations")).scalar_one() == 0

def test_cancel_blocks_late_commit(textile_db):
    a, late, done = TextileAdapter(textile_db), op("s1", S, 40), op("s2", S, 10)
    assert a.cancel(late, operation_digest(late)).outcome == "CANCELLED"
    assert apply(a, late, 1) == "CANCELLED"
    assert apply(a, done, 1) == "COMMITTED"
    assert a.cancel(done, operation_digest(done)).outcome == "ALREADY_COMMITTED"

def test_parallel_commits_apply_once(textile_db):
    a = TextileAdapter(textile_db)
    ops = [op("same", S, 60)] * 4 + [op(f"s{i}", S, 60) for i in range(4)]
    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(lambda o: apply(a, o, 1), ops))
    assert results.count("COMMITTED") == 1
    assert a.read_snapshot("sku_stock", "SKU-A").state["quantity"] == 40
