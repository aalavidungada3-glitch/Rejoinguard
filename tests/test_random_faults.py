"""Many devices, mixed-up order, lost replies, crashes and two workers. Checks what must always hold."""
import random
import threading
import pytest
from sqlalchemy import text
from rejoinguard import registry
from rejoinguard.adapters.textile import TextileAdapter
from rejoinguard.engine.locks import lock_engine
from rejoinguard.engine.review import ReviewError, close, confirm
from rejoinguard.policies.counter import StockPolicy
from rejoinguard.worker import run_once
from tests.conftest import URL

class Crash(BaseException):
    """Like a killed process: 'except Exception' cannot catch it."""

class Unreliable(TextileAdapter):
    def __init__(self, db, dice):
        super().__init__(db)
        self.dice = dice
    def check_and_apply(self, *a): return self._maybe(super().check_and_apply, *a)
    def cancel(self, *a): return self._maybe(super().cancel, *a)
    def _maybe(self, action, *a):
        roll = self.dice.random()
        if roll < 0.08: raise Crash()
        if roll < 0.16: raise TimeoutError()
        result = action(*a)
        if roll < 0.24: raise Crash()
        if roll < 0.32: raise TimeoutError()
        return result

FINAL = {"COMMITTED", "REJECTED", "CLOSED"}

@pytest.mark.parametrize("seed", range(4))
def test_nothing_is_lost_or_applied_twice(world, seed):
    dice = random.Random(seed)
    registry.register("textile-wms", StockPolicy(), Unreliable(world.app, random.Random(seed + 100)))
    devices, everything = [world.device(f"d{i}") for i in range(4)], []
    for _ in range(40):
        d = dice.choice(devices)
        after = [dice.choice(everything)[0]] if everything and dice.random() < 0.3 else []
        sku = dict(everything)[after[0]] if after else dice.choice(["SKU-A", "SKU-B"])
        q = dice.randint(1, 60)
        op = d.sale(q, after, sku) if dice.random() < 0.65 else d.receipt(500 if q > 50 else q, after, sku)
        everything.append((op, sku))
    errors, stop = [], threading.Event()

    def send_all(d, bodies):
        try:
            for b in bodies: assert d.send([b])[0]["stored"]
        except Exception as e: errors.append(e)

    def worker():
        locks = lock_engine(URL)
        while not stop.is_set():
            try: run_once(world.rg, locks)
            except Crash: pass
            stop.wait(0.01)

    senders = []
    for d in devices:
        bodies = d.offline.unsent()
        dice.shuffle(bodies)
        senders.append(threading.Thread(target=send_all, args=(d, bodies + bodies[:3])))
    workers = [threading.Thread(target=worker) for _ in range(2)]
    for t in senders + workers: t.start()
    for t in senders: t.join()

    for _ in range(500):
        world.sql("UPDATE commit_intents SET updated_at = now() - interval '1 hour' WHERE state = 'SENT'")
        with world.rg.connect() as c:
            rows = c.execute(text("SELECT operation_uid, status, reason_code FROM operations")).mappings().all()
        if {r["status"] for r in rows} <= FINAL: break
        for r in rows:
            try:
                if r["reason_code"] == "REVIEW_REQUIRED":
                    confirm(world.rg, world.reviewer, str(r["operation_uid"]), dice.random() < 0.6, "x")
                elif r["status"] == "ACCEPTED_PENDING_COMMIT" and dice.random() < 0.02:
                    close(world.rg, world.reviewer, str(r["operation_uid"]), "x")
            except ReviewError: pass
        stop.wait(0.02)
    stop.set()
    for t in workers: t.join()

    assert not errors
    with world.rg.connect() as c:
        rows = c.execute(text("SELECT * FROM operations")).mappings().all()
        intents = c.execute(text("SELECT count(*) FROM commit_intents WHERE state = 'SENT'")).scalar_one()
    assert len(rows) == 40 and {r["status"] for r in rows} <= FINAL and intents == 0
    committed = {(r["client_id"], r["operation_id"]): r["envelope"] for r in rows if r["status"] == "COMMITTED"}
    with world.app.connect() as c:
        applied = {(r["client_id"], r["operation_id"]) for r in c.execute(text(
            "SELECT client_id, operation_id FROM applied_operations WHERE outcome = 'COMMITTED'")).mappings().all()}
    assert applied == set(committed)
    for env in committed.values():
        assert all((d["client_id"], d["operation_id"]) in committed for d in env["declared_dependencies"])
    for sku in ("SKU-A", "SKU-B"):
        change = sum(e["payload"]["quantity"] * (1 if e["action"] == "receipt" else -1)
                     for e in committed.values() if e["resource_id"] == sku)
        assert world.stock(sku) == 100 + change >= 0
