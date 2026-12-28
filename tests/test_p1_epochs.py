import json
from rejoinguard.intake.epochs import open_epoch, replaceable

DONE = ("COMMITTED", "OK")

def lost_first(world):
    """Sequence 1 is lost for good. 2 and 3 are buffered, and 3 depends on 2."""
    a = world.device("a")
    a.sale(1)
    two = a.receipt(50)
    three = a.sale(120, after=[two])
    a.send(a.offline.unsent()[1:])
    for op in (two, three): a.offline.mark(op[1], "SENT")
    a.offline.mark(json.loads(a.offline.unsent()[0])["operation_id"], "LOST")
    return a, two, three

def recover(world, a, **k):
    epoch = open_epoch(world.rg, "t1", "a", "broken chain", "admin", **k)
    names = a.offline.start_epoch(epoch, replaceable(world.rg, "t1", "a"),
                                  k["new_key"][0] if k else None)
    a.sync(); world.work()
    return {old: ("a", new) for old, new in names.items()}

def test_reissued_work_keeps_its_dependencies(world):
    """Scenario 35."""
    a, two, three = lost_first(world)
    new = recover(world, a)
    assert world.look(two) == world.look(three) == ("SUPERSEDED", "EPOCH_CLOSED")
    assert world.look(new[two[1]]) == world.look(new[three[1]]) == DONE
    assert world.stock() == 30
    assert replaceable(world.rg, "t1", "a") == []

def test_other_devices_follow_the_replacement(world):
    a, two, _ = lost_first(world)
    b = world.device("b")
    sale = b.sale(5, after=[two])
    b.sync(); world.work()
    assert world.look(sale)[0] == "WAITING_DEPENDENCY"
    recover(world, a); world.work()
    assert world.look(sale) == DONE

def test_only_one_replacement(world):
    a, two, _ = lost_first(world)
    recover(world, a)
    again = a.receipt(50, supersedes_operation_id=two[1])
    nonsense = a.receipt(50, supersedes_operation_id="unknown")
    fine = a.sale(1)
    a.sync(); world.work()
    assert world.look(again) == world.look(nonsense) == ("REJECTED", "SUPERSEDES_INVALID")
    assert world.look(fine) == DONE

def test_a_different_replacement_does_not_count(world):
    a, two, three = lost_first(world)
    b = world.device("b")
    sale = b.sale(5, after=[two])
    b.sync()
    epoch = open_epoch(world.rg, "t1", "a", "broken chain", "admin")
    a.offline.start_epoch(epoch)
    a.receipt(49, supersedes_operation_id=two[1])           # 49, not 50
    a.sync(); world.work()
    assert world.look(sale) == ("REJECTED", "HARD_DEP_UNSATISFIED")

def test_new_key_after_a_leak(world):
    a, two, three = lost_first(world)
    new = recover(world, a, new_key=("k2", a.offline.prepare_key()))
    assert world.look(new[three[1]]) == DONE
    late = a.offline.db.execute("SELECT body FROM queue WHERE epoch = 1 AND sequence = 1").fetchone()[0]
    assert a.send([late])[0]["reason"] == "EPOCH_CLOSED"

def test_invalid_missing_operation_keeps_the_next_buffered(world):
    """Scenario 6."""
    a = world.device("a")
    a.sale(1); second = a.sale(2)
    one, two = a.offline.unsent()
    broken = one.replace('"quantity":1', '"quantity":9')
    results = a.send([two, broken])
    assert [r["reason"] for r in results] == ["CHAIN_GAP", "SIG_INVALID"]
    assert world.look(second) == ("BUFFERED_GAP", "CHAIN_GAP")
