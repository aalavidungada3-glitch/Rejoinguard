import pytest
from sqlalchemy import text
from rejoinguard import registry
from rejoinguard.adapters.booking import BookingAdapter
from rejoinguard.contracts.ports import Snapshot
from rejoinguard.engine.locks import lock_engine
from rejoinguard.intake.admission import submit
from rejoinguard.intake.auth import find_principal
from rejoinguard.intake.enroll import enroll_client
from rejoinguard.policies.unique import UniquePolicy
from rejoinguard.worker import run_once
from sdk.python.offline_client import OfflineClient
from tests.conftest import URL
from tests.test_contracts import make

FREE, TAKEN = Snapshot(version=0, state={"taken": False}), Snapshot(version=1, state={"taken": True})

def claim(rid="ROOM-1", **k):
    return make(**(dict(action="register", resource_type="booking", resource_id=rid,
                        payload={"holder": "Asha"}) | k))

@pytest.mark.parametrize("snap,pending,expected", [
    (FREE, [], "PASS"), (TAKEN, [], "FAIL"), (FREE, [claim()], "UNKNOWN")])
def test_unique_rule(snap, pending, expected):
    assert UniquePolicy().evaluate(claim(), snap, pending, [], []).outcome == expected

def test_one_spelling_per_id():
    p = UniquePolicy()
    assert p.authorize(claim(), {}) is None
    assert p.authorize(claim("room-1"), {}) == "PAYLOAD_INVALID"
    assert p.authorize(claim(payload={"holder": ""}), {}) == "PAYLOAD_INVALID"

def test_two_offline_devices_book_the_same_room(tmp_path, rg_db, booking_db):
    """Scenario 25, with the same core code as the textile application."""
    registry.register("booking", UniquePolicy(), BookingAdapter(booking_db))
    results = []
    for name in ("desk-1", "desk-2"):
        d = OfflineClient(tmp_path / name, "t1", "booking", name)
        token = enroll_client(rg_db, "t1", "booking", name, d.public_key(),
                              [("register", "booking", "*", {})])
        me = find_principal(rg_db, token)
        d.record("register", "booking", "ROOM-1", {"holder": name})
        results += d.sync(lambda bodies: [submit(rg_db, me, b) for b in bodies])
    assert all(r["stored"] for r in results)
    run_once(rg_db, lock_engine(URL))
    with rg_db.connect() as c:
        rows = c.execute(text("SELECT client_id, status, reason_code FROM operations"
                              " ORDER BY resource_queue_index")).mappings().all()
    assert [r["status"] for r in rows] == ["COMMITTED", "REJECTED"]
    assert rows[1]["reason_code"] == "ALREADY_TAKEN"
