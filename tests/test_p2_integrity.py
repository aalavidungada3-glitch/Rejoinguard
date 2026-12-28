import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from rejoinguard import registry
from rejoinguard.adapters.textile import TextileAdapter
from rejoinguard.engine.evaluate import save_decision, set_status
from rejoinguard.engine.review import confirm
from rejoinguard.engine.settled import advance_checkpoints
from rejoinguard.policies.counter import StockPolicy

def settled(world):
    with world.rg.connect() as c:
        r = c.execute(text("SELECT settled_seq, committed, settled_hash FROM application_checkpoints")).mappings().first()
    return (r["settled_seq"], r["committed"], r["settled_hash"]) if r else None

def test_application_checkpoint_waits_for_gaps(world):
    """Commits may happen out of order. The checkpoint moves only when nothing before it is open."""
    a = world.device("a")
    first, held, passes, denied = a.sale(10), a.receipt(500), a.sale(10), a.sale(1, sku="missing")
    a.sync(); world.work()
    assert world.look(passes)[0] == "COMMITTED"             # already done in the application
    assert settled(world) == (1, 1, world.row(first)["operation_digest"])
    confirm(world.rg, world.reviewer, world.uid(held), True, "counted")
    world.work()
    assert settled(world) == (4, 3, world.row(denied)["operation_digest"])
    assert advance_checkpoints(world.rg) == 0

def test_nothing_settled_yet(world):
    a = world.device("a"); a.receipt(500); a.sync(); world.work()
    assert settled(world) is None

def test_checkpoint_of_an_unanswered_commit_does_not_move(world):
    class Silent(TextileAdapter):
        def check_and_apply(self, *a):
            super().check_and_apply(*a)
            raise TimeoutError()
    registry.register("textile-wms", StockPolicy(), Silent(world.app))
    a = world.device("a"); a.sale(10); a.sync(); world.work()
    assert world.stock() == 90 and settled(world) is None

def test_a_final_result_never_changes(world):
    a = world.device("a"); op = a.sale(10); a.sync(); world.work()
    uid = world.row(op)["operation_uid"]
    with world.rg.begin() as c: set_status(c, uid, "QUARANTINED", "late worker")    # ignored
    with pytest.raises(RuntimeError): save_decision(world.rg, uid, {}, 1, "REJECTED", "late worker", 0)
    with pytest.raises(DBAPIError): world.sql("UPDATE operations SET status = 'REJECTED'")
    assert world.look(op) == ("COMMITTED", "OK")

@pytest.mark.parametrize("statement", ["UPDATE audit_logs SET outcome = 'x'", "DELETE FROM audit_logs"])
def test_history_cannot_be_changed(world, statement):
    world.device("a")
    with pytest.raises(DBAPIError): world.sql(statement)

def test_a_broken_policy_does_not_block_the_item_forever(world):
    class Broken(StockPolicy):
        def evaluate(self, op, *a):
            if op.payload["quantity"] == 13: raise KeyError("bug")
            return super().evaluate(op, *a)
        def can_reorder(self, *a): raise KeyError("bug")
    registry.register("textile-wms", Broken(), TextileAdapter(world.app))
    a = world.device("a"); bad, good = a.sale(13), a.sale(1)
    a.sync(); world.work()
    assert world.look(bad) == ("QUARANTINED", "MODEL_INCOMPLETE")
    assert world.look(good)[0] == "ACCEPTED_PENDING_COMMIT"         # waits, never guesses
    world.sql("UPDATE quarantine_records SET blocking_since = now() - interval '2 hours'")
    world.work()
    assert world.look(bad) == ("CLOSED", "HEAD_HOLD_EXCEEDED")
    assert world.look(good) == ("COMMITTED", "OK")
