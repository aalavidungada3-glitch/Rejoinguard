from rejoinguard.intake import admission
from rejoinguard.intake.waiting import in_cycles

WAIT, DONE = "WAITING_DEPENDENCY", ("COMMITTED", "OK")

def test_prerequisite_from_another_device_arrives_later(world):
    """Scenario 29."""
    a, b = world.device("a"), world.device("b")
    receipt = a.receipt(50)
    sale = b.sale(120, after=[receipt])
    assert b.sync()[0]["status"] == WAIT
    world.work()
    assert world.look(sale) == (WAIT, "DEP_WAIT")
    a.sync()
    world.work()
    assert world.look(receipt) == world.look(sale) == DONE
    assert world.row(sale)["resource_queue_index"] > world.row(receipt)["resource_queue_index"]
    assert world.stock() == 30

def test_waiting_operation_blocks_nobody_and_expires(world):
    """Scenario 34."""
    a, b = world.device("a"), world.device("b")
    never = a.sale(1, after=[("b", "never-sent")])
    a.sync()
    other = b.sale(40)
    b.sync(); world.work()
    assert world.look(other) == DONE
    world.sql("UPDATE operations SET chain_verified_at = now() - interval '8 days'")
    world.work()
    assert world.look(never) == ("CLOSED", "WAIT_TTL_EXPIRED")

def test_cycle_between_two_devices(world):
    """Scenario 17: a's sale needs b's, b's needs a's, and c depends on both."""
    a, b, c = (world.device(n) for n in "abc")
    second = b.offline.record("sale", "sku_stock", "SKU-A", {"quantity": 1}, [("a", "PLACEHOLDER")])
    first = a.sale(1, after=[("b", second.operation_id)])
    # sign b's operation again, now that a's ID is known
    with b.offline.db:
        b.offline.db.execute("DELETE FROM queue")
        b.offline.db.execute("UPDATE state SET sequence = 0, last_hash = ?", (b.offline._genesis(1),))
    import uuid
    old, uuid.uuid4 = uuid.uuid4, lambda: second.operation_id
    try: back = b.sale(1, after=[first])
    finally: uuid.uuid4 = old
    after = c.sale(1, after=[first])
    for d in (a, b, c): d.sync()
    world.work()
    assert world.look(first) == world.look(back) == ("REJECTED", "DEP_CYCLE")
    assert world.look(after) == ("REJECTED", "HARD_DEP_UNSATISFIED")

def test_cycle_finder():
    assert in_cycles({(1, 2), (2, 3), (3, 1), (4, 1), (3, 5)}) == {1, 2, 3}
    assert in_cycles({(1, 2), (2, 3)}) == set()

def test_dependency_rules(world):
    a = world.device("a")
    other_item = a.receipt(5, sku="SKU-B")
    crossing = a.sale(1, after=[other_item])
    too_many = a.sale(1, after=[("a", f"x{i}") for i in range(17)])
    fine = a.sale(1)
    a.sync(); world.work()
    assert world.look(crossing) == ("REJECTED", "DEP_CROSS_RESOURCE_UNSUPPORTED")
    assert world.look(too_many) == ("REJECTED", "DEP_LIMIT")
    assert world.look(fine) == DONE

def test_quota_on_one_item_does_not_stall_the_device(world):
    """Scenario 39, corrected in V3.8. SKU-A is stuck, SKU-B is not."""
    a = world.device("a")
    held = [a.receipt(500) for _ in range(3)]
    fourth, fifth = a.receipt(500), a.receipt(500)
    free = a.sale(10, sku="SKU-B")
    a.sync(); world.work()
    assert world.look(fourth) == world.look(fifth) == (WAIT, "CLIENT_QUOTA_WAIT")
    assert world.look(free) == DONE
    from rejoinguard.engine.review import confirm
    confirm(world.rg, world.reviewer, world.uid(held[0]), True, "counted")
    world.work()
    assert world.look(held[0]) == DONE
    assert world.look(fourth) == ("QUARANTINED", "REVIEW_REQUIRED")
    assert world.look(fifth) == (WAIT, "CLIENT_QUOTA_WAIT")

def test_forty_waiting_operations_are_all_released(world):
    """The release limit bug: an operation behind many older waiting ones must still move."""
    a, b = world.device("a"), world.device("b")
    receipt = a.receipt(50)
    stuck = [b.sale(1, after=[("a", f"never-{i}")]) for i in range(40)]
    ready = b.sale(1, after=[receipt])
    b.sync(); a.sync(); world.work()
    assert world.look(ready) == DONE
    assert {world.look(s) for s in stuck} == {(WAIT, "DEP_WAIT")}

def test_many_operations_from_one_device_finish_in_one_round(world):
    a = world.device("a")
    ops = [a.sale(1) for _ in range(30)]
    a.sync(); world.work()
    assert {world.look(o) for o in ops} == {DONE}
    assert world.stock() == 70

def test_buffered_operation_behind_a_waiting_one(world):
    """The stuck device bug."""
    a = world.device("a")
    waits, next_one = a.sale(1, after=[("b", "later")]), a.sale(2)
    first, second = a.offline.unsent()
    a.send([second, first])
    world.work()
    assert world.look(waits)[0] == WAIT
    assert world.look(next_one) == DONE

def test_waiting_limit(world, monkeypatch):
    monkeypatch.setattr(admission, "MAX_WAITING", 1)
    a = world.device("a")
    a.sale(1, after=[("b", "x")]); a.sale(1, after=[("b", "y")])
    results = a.sync()
    assert [r["status"] for r in results] == [WAIT, "DEFERRED"]
    assert results[1]["reason"] == "WAITING_FULL"
    assert len(a.offline.unsent()) == 1

def test_a_long_line_is_not_checked_again_and_again(world, monkeypatch):
    from rejoinguard.intake import waiting
    a = world.device("a")
    for _ in range(50): a.receipt(500)
    a.sync(); world.work()
    calls, real = [], waiting.find_place
    monkeypatch.setattr(waiting, "find_place", lambda c, env: calls.append(1) or real(c, env))
    assert waiting.release_waiting(world.rg) == 0
    assert len(calls) == 1
