from rejoinguard.engine.review import confirm

DONE = ("COMMITTED", "OK")
FAILED = ("REJECTED", "HARD_DEP_UNSATISFIED")

def test_rejected_prerequisite_rejects_the_whole_chain(world):
    """Scenario 11, three operations deep, across three devices."""
    a, b, c = (world.device(n) for n in "abc")
    first = a.sale(500)
    second = b.sale(1, after=[first])
    third = c.sale(1, after=[second])
    free = c.sale(1)
    for d in (a, b, c): d.sync()
    world.work()
    assert world.look(first)[0] == "REJECTED"
    assert world.look(second) == world.look(third) == FAILED
    assert world.look(free) == DONE

def test_prerequisite_rejected_while_the_dependent_is_not_here_yet(world):
    a, b = world.device("a"), world.device("b")
    first = a.sale(500)
    a.sync(); world.work()
    late = b.sale(1, after=[first])
    b.sync(); world.work()
    assert world.look(late) == FAILED

def test_dependent_waits_for_the_commit_not_only_the_decision(world):
    a = world.device("a")
    receipt = a.receipt(500)
    sale = a.sale(50, after=[receipt])
    a.sync(); world.work()
    assert world.look(sale) == ("QUARANTINED", "DEP_UNRESOLVED")     # enough stock, but not allowed yet
    confirm(world.rg, world.reviewer, world.uid(receipt), True, "counted")
    world.work()
    assert world.look(sale) == DONE

def test_long_cascade_finishes(world):
    """The report's hang: a cascade must not use up the database connections."""
    devices = [world.device(f"d{i}") for i in range(20)]
    previous = devices[0].sale(500)
    chain = []
    for d in devices[1:]:
        previous = d.sale(1, after=[previous])
        chain.append(previous)
    for d in devices: d.sync()
    world.work()
    assert {world.look(o) for o in chain} == {FAILED}
