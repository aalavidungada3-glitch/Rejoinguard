"""Module 2.7: the real middleware on PostgreSQL, with a made-up score that holds every request of laptop a."""
from datetime import timedelta
import pytest
from eval.risk.events import DataSet, Event
from eval.risk.generate import START
from eval.risk.replay import Lab, real_run, risk_hold
from eval.risk.simulate import Method, play
from rejoinguard.intake import admission, daily_limit, placement, waiting
from sdk.python import offline_client

@pytest.fixture(scope="module")
def lab():
    offline_client.SCRYPT_COST = 2**10
    Lab.start()

def day(*requests, places=20):
    events = [Event(START + timedelta(minutes=m), d, a, "s", u, "COMMITTED", evil) for m, d, a, u, evil in requests]
    return DataSet(START, events, {}, {}, {"s": (places, frozenset(["root-admin", "field-old"]))}, [])

def both(tmp_path, name, data, before, limit=None):
    """The result of the real middleware, after checking that the simulator says the same."""
    marks = {i for i, e in enumerate(data.events) if e.device == "a"}
    method = Method("", lambda d: limit, lambda e, s: e.device == "a", before)
    found = real_run(tmp_path, name, data, method, marks)
    assert found == [(r.status, r.asked) for r in play(data, method, active=lambda at: True)]
    return found

G = "grant_admin"

@pytest.mark.parametrize("before", [True, False])
def test_honest_requests_of_a_wait_and_then_take_effect(lab, tmp_path, before):
    data = day((0, "a", G, "field-1", False), (1, "b", G, "field-2", False), (2, "a", "revoke_admin", "field-old", False))
    assert both(tmp_path, f"T1-{before}", data, before) == [("COMMITTED", True), ("COMMITTED", False), ("COMMITTED", True)]

@pytest.mark.parametrize("before, b", [(True, "COMMITTED"), (False, "REJECTED")])
def test_the_last_place(lab, tmp_path, before, b):
    """One free place, and a asks first. In the queue, a keeps it. Before the queue, b gets it (section 11 of the PRD)."""
    data = day((0, "a", G, "field-1", False), (1, "b", G, "field-2", False), places=3)
    assert both(tmp_path, f"T2-{before}", data, before)[1] == (b, False)

@pytest.mark.parametrize("before", [True, False])
def test_a_thief_is_declined_and_then_refused(lab, tmp_path, before):
    data = day((0, "a", G, "field-1", True), (24 * 60 - 1, "a", G, "field-2", True))
    assert [s for s, _ in both(tmp_path, f"T3-{before}", data, before)] == ["REJECTED", "REFUSED"]

def test_with_the_real_daily_limit(lab, tmp_path):
    data = day(*[(i, "b", G, f"field-{i}", False) for i in range(4)])
    assert both(tmp_path, "T4", data, True, limit=3) == [("COMMITTED", False)] * 3 + [("COMMITTED", True)]

def test_the_middleware_is_as_before_afterwards():
    with pytest.raises(KeyError):
        with risk_hold(set()):
            assert "RISK_REVIEW" in daily_limit.HOLDS
            raise KeyError
    assert admission.find_place is waiting.find_place is placement.find_place and "RISK_REVIEW" not in daily_limit.HOLDS
