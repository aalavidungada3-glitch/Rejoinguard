import pytest
from sqlalchemy import text
from rejoinguard import registry
from rejoinguard.adapters.textile import TextileAdapter
from rejoinguard.engine.review import ReviewError, close
from rejoinguard.policies.counter import StockPolicy

def age(world, column, hours):
    world.sql(f"UPDATE quarantine_records SET {column} = now() - interval '{hours} hours'"
              f" WHERE {column} IS NOT NULL")

def blocking(world):
    with world.rg.connect() as c:
        return c.execute(text("SELECT count(blocking_since) FROM quarantine_records")).scalar_one()

def test_hold_clock_runs_only_while_blocking(world):
    """Scenario 36."""
    a, b = world.device("a"), world.device("b")
    receipt = a.receipt(500); a.sync(); world.work()
    assert blocking(world) == 0
    sale = b.sale(300); b.sync(); world.work()
    assert blocking(world) == 1                     # only the first one has a clock
    age(world, "blocking_since", 23); world.work()
    assert world.look(receipt)[0] == "QUARANTINED"
    age(world, "blocking_since", 25); world.work()
    assert world.look(receipt) == ("CLOSED", "HEAD_HOLD_EXCEEDED")
    assert world.look(sale)[0] == "REJECTED"

def test_a_sale_that_can_pass_does_not_start_the_clock(world):
    a = world.device("a")
    a.receipt(500); a.sale(40)
    a.sync(); world.work()
    assert blocking(world) == 0

def test_reviewer_closes_a_held_operation(world):
    a = world.device("a")
    receipt = a.receipt(500); sale = a.sale(300)
    a.sync(); world.work()
    close(world.rg, world.reviewer, world.uid(receipt), "typing mistake")
    world.work()
    assert world.look(receipt) == ("CLOSED", "REVIEWER_CLOSED")
    assert world.look(sale)[0] == "REJECTED"
    with pytest.raises(ReviewError):
        close(world.rg, world.reviewer, world.uid(receipt), "again")

def test_reviewer_closes_a_waiting_operation(world):
    a = world.device("a")
    op = a.sale(1, after=[("b", "never")])
    a.sync()
    close(world.rg, world.reviewer, world.uid(op), "not needed")
    assert world.look(op) == ("CLOSED", "REVIEWER_CLOSED")

@pytest.mark.parametrize("reached_app", [True, False])
def test_closing_while_the_commit_has_no_answer(world, reached_app):
    """The report's bug: an operation must never be CLOSED here and committed there."""
    class Silent(TextileAdapter):
        broken = True
        def check_and_apply(self, *a):
            if not self.broken: return super().check_and_apply(*a)
            if reached_app: super().check_and_apply(*a)
            raise TimeoutError()
    adapter = Silent(world.app)
    registry.register("textile-wms", StockPolicy(), adapter)
    a = world.device("a")
    op = a.sale(40); a.sync(); world.work()
    assert world.look(op)[0] == "ACCEPTED_PENDING_COMMIT"
    close(world.rg, world.reviewer, world.uid(op), "stop it")
    assert world.look(op)[0] == "ACCEPTED_PENDING_COMMIT"       # still unknown, so not closed yet
    world.sql("UPDATE commit_intents SET updated_at = now() - interval '1 hour'")
    world.work()
    if reached_app:
        assert (world.look(op), world.stock()) == (("COMMITTED", "OK"), 60)
    else:
        assert (world.look(op), world.stock()) == (("CLOSED", "REVIEWER_CLOSED"), 100)
        from rejoinguard.contracts.envelope import Envelope     # the lost call arrives very late
        adapter.broken = False
        row = world.row(op)
        late = adapter.check_and_apply(Envelope.model_validate(row["envelope"]), row["operation_digest"], 1)
        assert late.outcome == "CANCELLED" and world.stock() == 100

def test_disagreement_stops_trust_in_later_decisions(world):
    """Scenario 40."""
    class Wrong(TextileAdapter):
        def change(self, c, op, version, state):
            return None if op.payload["quantity"] == 7 else super().change(c, op, version, state)
    registry.register("textile-wms", StockPolicy(), Wrong(world.app))
    a = world.device("a")
    odd, later = a.sale(7), a.sale(1)
    a.sync(); world.work()
    assert world.look(odd) == ("QUARANTINED", "POLICY_ADAPTER_MISMATCH")
    assert world.look(later) == ("QUARANTINED", "MODEL_INCOMPLETE")
    close(world.rg, world.reviewer, world.uid(odd), "investigated")
    world.work()
    assert world.look(later) == ("COMMITTED", "OK")
