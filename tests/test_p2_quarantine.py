import pytest
from sqlalchemy import text
from rejoinguard.engine.review import ReviewError, confirm
from rejoinguard.intake.auth import find_principal
from rejoinguard.intake.enroll import add_staff
from rejoinguard.policies.counter import StockPolicy
from tests.test_p2_commit import run, setup, stock
from tests.test_p2_engine import add, statuses

BIG = dict(action="receipt", payload={"quantity": 500})

def uid(db, n):
    with db.connect() as c:
        return str(c.execute(text("SELECT operation_uid FROM operations WHERE sequence = :n"),
                             {"n": n}).scalar_one())

def reviewer(db, tenant="t1", role="REVIEWER"):
    return find_principal(db, add_staff(db, tenant, role))

@pytest.fixture
def held(rg_db, textile_db):
    """Stock 100. A receipt of 500 waits for a reviewer, with a sale of 200 behind it."""
    setup(textile_db)
    add(rg_db, 1, **BIG)
    add(rg_db, 2, payload={"quantity": 200})
    run(rg_db)
    assert statuses(rg_db) == ["QUARANTINED", "QUARANTINED"]
    return rg_db, textile_db

def test_confirmed_receipt_releases_the_sale(held):
    db, app = held
    confirm(db, reviewer(db), uid(db, 1), True, "counted by hand")
    run(db)
    assert statuses(db) == ["COMMITTED", "COMMITTED"]
    assert stock(app) == 400

def test_declined_receipt_rejects_the_sale_too(held):
    db, app = held
    confirm(db, reviewer(db), uid(db, 1), False, "goods never arrived")
    run(db)
    assert statuses(db) == ["REJECTED", "REJECTED"]
    assert stock(app) == 100

def test_reviewer_limits(held):
    db, _ = held
    for who, target, code in [
        (reviewer(db, role="ADMIN"), uid(db, 1), "FORBIDDEN"),
        (reviewer(db, tenant="t2"), uid(db, 1), "NOT_FOUND"),
        (reviewer(db), uid(db, 2), "NOT_REVIEWABLE"),          # stock doubt cannot be waved through
    ]:
        with pytest.raises(ReviewError) as e:
            confirm(db, who, target, True, "please")
        assert e.value.code == code
    assert run(db) == 0

def test_evidence_added_during_a_decision_is_not_missed(rg_db, textile_db):
    class SlowPolicy(StockPolicy):
        hook = None
        def evaluate(self, *a):
            result = super().evaluate(*a)
            hook, self.hook = self.hook, None
            if hook: hook()
            return result
    policy = SlowPolicy()
    setup(textile_db, policy=policy)
    add(rg_db, 1, **BIG)
    run(rg_db)
    policy.hook = lambda: confirm(rg_db, reviewer(rg_db), uid(rg_db, 1), True, "ok")
    with rg_db.begin() as c:
        c.execute(text("UPDATE operations SET needs_evaluation = true"))
    run(rg_db)
    run(rg_db)
    assert statuses(rg_db) == ["COMMITTED"]

def test_expired_quarantine_closes_and_unblocks(held):
    db, app = held
    with db.begin() as c:
        c.execute(text("UPDATE quarantine_records SET expires_at = now() WHERE operation_uid = :u"),
                  {"u": uid(db, 1)})
    run(db)
    assert statuses(db) == ["CLOSED", "REJECTED"]
    assert stock(app) == 100

@pytest.mark.parametrize("wanted,expected", [(1, "COMMITTED"), (7, "REJECTED"), (0, "REJECTED")])
def test_client_precondition(rg_db, textile_db, wanted, expected):
    setup(textile_db)
    add(rg_db, 1, client_precondition_version=wanted)
    run(rg_db)
    assert statuses(rg_db) == [expected]

def test_precondition_waits_for_earlier_operations(rg_db, textile_db):
    setup(textile_db)
    add(rg_db, 1, **BIG)
    add(rg_db, 2, client_precondition_version=1)
    run(rg_db)
    assert statuses(rg_db) == ["QUARANTINED", "QUARANTINED"]
