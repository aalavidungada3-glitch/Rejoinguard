from rejoinguard import registry
from rejoinguard.adapters.textile import TextileAdapter
from rejoinguard.engine.review import confirm
from rejoinguard.policies.counter import StockPolicy

DONE, HELD = ("COMMITTED", "OK"), ("QUARANTINED", "REVIEW_REQUIRED")

def test_safe_sale_passes_a_held_receipt(world):
    """Scenario 33, the main claim: FIFO would leave this sale waiting."""
    a, b = world.device("a"), world.device("b")
    receipt = a.receipt(500); a.sync()
    sale = b.sale(40); b.sync()
    world.work()
    assert world.look(sale) == DONE
    assert world.look(receipt) == HELD
    assert world.stock() == 60
    confirm(world.rg, world.reviewer, world.uid(receipt), True, "counted")
    world.work()
    assert world.stock() == 560

def test_a_sale_never_takes_stock_an_earlier_one_needs(world):
    """'Skip the held one and check stock at commit' gets this wrong."""
    a, b, c = (world.device(n) for n in "abc")
    receipt = a.receipt(450); a.sync()
    big = b.sale(540); b.sync()                 # possible only if the receipt is confirmed
    small = c.sale(40); c.sync()                # stock is 100, but this would break the big sale
    world.work()
    assert world.look(small) == ("QUARANTINED", "BOUND_AMBIGUOUS")
    assert world.stock() == 100
    confirm(world.rg, world.reviewer, world.uid(receipt), True, "counted")
    world.work()
    assert world.look(big) == DONE
    assert world.look(small)[0] == "REJECTED"
    assert world.stock() == 10

def test_several_sales_pass_until_it_is_no_longer_safe(world):
    a, b = world.device("a"), world.device("b")
    a.receipt(500); a.sync()
    sales = [b.sale(30) for _ in range(4)]; b.sync()
    world.work()
    assert [world.look(s)[0] for s in sales] == ["COMMITTED"] * 3 + ["QUARANTINED"]
    assert world.stock() == 10

def test_core_refuses_even_if_the_policy_says_safe(world):
    """Scenario 41b: the held operation carries a version precondition."""
    class Careless(StockPolicy):
        def can_reorder(self, *a): return "SAFE"
    registry.register("textile-wms", Careless(), TextileAdapter(world.app))
    a, b = world.device("a"), world.device("b")
    a.receipt(500, client_precondition_version=1); a.sync()
    sale = b.sale(40); b.sync()
    world.work()
    assert world.look(sale) == ("ACCEPTED_PENDING_COMMIT", "OK")
    assert world.stock() == 100

def test_unsafe_order_waits(world):
    """Scenario 26."""
    class Strict(StockPolicy):
        def can_reorder(self, *a): return "UNKNOWN"
    registry.register("textile-wms", Strict(), TextileAdapter(world.app))
    a = world.device("a")
    a.receipt(500); sale = a.sale(40)
    a.sync(); world.work()
    assert world.look(sale) == ("ACCEPTED_PENDING_COMMIT", "OK")
    assert world.stock() == 100
