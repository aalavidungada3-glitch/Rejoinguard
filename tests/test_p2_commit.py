import pytest
from sqlalchemy import text
from rejoinguard import registry
from rejoinguard.adapters.textile import TextileAdapter
from rejoinguard.engine.locks import lock_engine
from rejoinguard.policies.counter import StockPolicy
from rejoinguard.worker import run_once
from tests.conftest import URL
from tests.fakes import FakePolicy
from tests.test_p2_engine import add, statuses

class Crash(BaseException):
    """Like a killed process: 'except Exception' cannot catch it."""

class Faulty:
    """Wraps the real adapter and breaks the first call in a chosen way."""
    def __init__(self, inner, fault): self.inner, self.fault = inner, fault
    def read_snapshot(self, *a): return self.inner.read_snapshot(*a)
    def check_and_apply(self, *a):
        fault, self.fault = self.fault, None
        if fault == "crash_before": raise Crash()
        result = self.inner.check_and_apply(*a)
        if fault == "crash_after": raise Crash()
        if fault == "lost_reply": raise TimeoutError()
        return result

def setup(textile_db, fault=None, policy=None):
    registry.register("textile-wms", policy or StockPolicy(), Faulty(TextileAdapter(textile_db), fault))

def stock(db):
    with db.connect() as c:
        return c.execute(text("SELECT quantity FROM stock WHERE sku = 'SKU-A'")).scalar_one()

def run(db): return run_once(db, lock_engine(URL))

def skip_wait(db):
    with db.begin() as c:
        c.execute(text("UPDATE commit_intents SET updated_at = now() - interval '1 hour'"))

def test_sales_commit_in_order_until_stock_runs_out(rg_db, textile_db):
    setup(textile_db)
    for n in (1, 2, 3): add(rg_db, n)               # three sales of 40, stock 100
    run(rg_db)
    assert statuses(rg_db) == ["COMMITTED", "COMMITTED", "REJECTED"]
    assert stock(textile_db) == 20

@pytest.mark.parametrize("fault", ["lost_reply", "crash_before", "crash_after"])
def test_failure_during_commit_applies_once(rg_db, textile_db, fault):
    setup(textile_db, fault)
    with textile_db.begin() as c:                   # 40 left after one sale of 40 would be 10
        c.execute(text("UPDATE stock SET quantity = 50 WHERE sku = 'SKU-A'"))
    add(rg_db, 1)
    try: run(rg_db)
    except Crash: pass
    assert statuses(rg_db) == ["ACCEPTED_PENDING_COMMIT"]
    assert run(rg_db) == 0                          # waits before asking again
    skip_wait(rg_db)
    run(rg_db)
    assert statuses(rg_db) == ["COMMITTED"]
    assert stock(textile_db) == 10

def test_crash_before_the_intent_is_saved(rg_db, textile_db):
    setup(textile_db)
    add(rg_db, 1)
    with rg_db.begin() as c:
        c.execute(text("UPDATE operations SET status = 'ACCEPTED_PENDING_COMMIT', needs_evaluation = false"))
    run(rg_db)
    assert statuses(rg_db) == ["COMMITTED"]

def test_outside_change_causes_a_fresh_decision(rg_db, textile_db):
    class Meddler(StockPolicy):
        done = False
        def evaluate(self, *a):
            result = super().evaluate(*a)
            if not self.done:                       # someone sells directly in the app
                self.done = True
                with textile_db.begin() as c:
                    c.execute(text("UPDATE stock SET quantity = 10, row_version = row_version + 1"))
            return result
    setup(textile_db, policy=Meddler())
    add(rg_db, 1)
    run(rg_db)
    assert statuses(rg_db) == ["REJECTED"]
    assert stock(textile_db) == 10

def test_policy_and_database_disagree(rg_db, textile_db):
    setup(textile_db, policy=FakePolicy("PASS"))
    with textile_db.begin() as c:
        c.execute(text("UPDATE stock SET quantity = 5"))
    add(rg_db, 1)
    run(rg_db)
    assert statuses(rg_db) == ["QUARANTINED"]
    assert stock(textile_db) == 5

def test_one_broken_item_does_not_stop_others(rg_db, textile_db):
    class Always(FakePolicy): pass
    class Down:
        def read_snapshot(self, *a): raise ConnectionError()
    registry.register("textile-wms", Always(), Down())
    add(rg_db, 1)
    assert run(rg_db) == 1
    setup(textile_db)
    run(rg_db)
    assert statuses(rg_db) == ["COMMITTED"]
