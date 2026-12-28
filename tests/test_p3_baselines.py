import random
from eval.baselines import (Op, blind, differs_from_strict_order, escrow, fifo, priority_violations, rejoinguard, skip_held, stop_at_first)
from eval.run import workload

# stock 100, receipt of 450 on hold, a sale of 540 that needs it, then a sale of 40
QUEUE = [Op(450, held=True), Op(-540), Op(-40)]

def test_worked_example_by_hand():
    a, b, c, d, r = (m(100, QUEUE) for m in (stop_at_first, blind, fifo, skip_held, rejoinguard))
    assert (a.committed, a.stock) == ([], 100)
    assert b.stock == -480                                      # oversold
    assert (c.committed, c.stock, c.early) == ([0, 1], 10, 0)
    assert (d.committed, d.stock) == ([2, 0], 510)              # the big sale lost its stock
    assert (sorted(r.committed), r.stock) == ([0, 1], 10)
    assert [priority_violations(100, QUEUE, x) for x in (c, d, r)] == [0, 1, 0]

def test_escrow_by_hand():
    """It answers at once, but the small sale takes what the big one was waiting for."""
    r = escrow(100, QUEUE)
    assert (sorted(r.committed), r.stock, r.early) == ([0, 2], 510, 2)
    assert differs_from_strict_order(100, QUEUE, r) and not differs_from_strict_order(100, QUEUE, rejoinguard(100, QUEUE))
    assert escrow(100, [Op(-60), Op(-60), Op(50)]).committed == [0, 2]

def test_safe_sale_does_not_wait():
    ops = [Op(500, held=True), Op(-40)]
    assert fifo(100, ops).early == 0
    assert rejoinguard(100, ops).early == skip_held(100, ops).early == 1

def test_rejoinguard_never_oversells_or_breaks_priority():
    rng = random.Random(1)
    for _ in range(400):
        stock, ops = workload(rng, 0.5)
        r = rejoinguard(stock, ops)
        assert r.stock >= 0 and priority_violations(stock, ops, r) == 0

def test_nothing_held_means_no_difference_from_fifo():
    rng = random.Random(2)
    for _ in range(200):
        stock, ops = workload(rng, 0)
        assert rejoinguard(stock, ops).committed == fifo(stock, ops).committed

def test_same_final_result_as_strict_fifo():
    """The central claim: decided earlier, but exactly the same operations commit in the end."""
    rng = random.Random(3)
    for share in (0.05, 0.2, 0.5, 1.0):
        for _ in range(300):
            stock, ops = workload(rng, share)
            r, c = rejoinguard(stock, ops), fifo(stock, ops)
            assert sorted(r.committed) == c.committed and r.stock == c.stock and r.early >= c.early
