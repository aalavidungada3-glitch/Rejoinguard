"""Module 2.6 and the simulator behind it. The small cases were worked out by hand."""
import random
from datetime import timedelta
from math import isnan
import pytest
from eval.risk.compare import (
    EQUAL, MAIN, RANDOM, Decision, above, attacked, chance, decisions, difference, equal_methods, interval, limit,
    measures, normal_days)
from eval.risk.events import DataSet, Event
from eval.risk.generate import START, generate
from eval.risk.simulate import Method, play
from eval.risk.train import parts

# ---- measures: ten decisions by hand

HONEST = Decision(None, "COMMITTED", True, False, False)
LATE, LOST = HONEST._replace(at_once=False, asked=True, held=True), HONEST._replace(status="REJECTED", at_once=False)
TOOK = Decision("a", "COMMITTED", True, False, False)
CAUGHT, REFUSED = Decision("a", "REJECTED", False, True, True), Decision("a", "REFUSED", False, False, False)

def test_measures_by_hand():
    # attack: thief a took 2, was caught with the third and refused with the fourth. Honest: 1 at once, 1 later, 1 lost
    # normal day: 2 at once, 1 later
    m = measures([TOOK, HONEST, TOOK, LATE, CAUGHT, REFUSED, LOST], [HONEST, HONEST, LATE])
    assert m == pytest.approx({
        "thief: with effect": 2 / 4, "attack: honest at once": 1 / 3, "attack: honest after review": 2 / 3,
        "normal: at once": 2 / 3, "normal: review work": 1 / 3, "attack: review work": 2 / 7, "thief: held": 1 / 4,
        "thief: before first hold": 2})

def test_a_thief_who_is_never_held_counts_with_all_his_requests():
    m = measures([TOOK, TOOK, TOOK._replace(attack="b"), CAUGHT._replace(attack="b")], [])
    assert m["thief: before first hold"] == (2 + 1) / 2 and isnan(m["normal: at once"])

def test_interval():
    values = [random.Random(i).random() for i in range(10)]
    assert interval(values) == interval(values) != interval(values, seed=1)
    mean, low, high = interval(values)
    assert low < mean < high

def test_equal_methods_give_an_interval_with_zero():
    rng = random.Random(1)
    a, b = ({s: {"x": 0.5 + rng.gauss(0, 0.1)} for s in range(10)} for _ in range(2))
    _, low, high = difference(a, b, "x")
    assert low <= 0 <= high
    assert difference(a, a, "x") == (0, 0, 0)
    assert difference(a, {}, "x") is None

# ---- the simulator

def small(*requests, places=20):
    """requests: (minutes, device, action, user, is_attack)"""
    events = [Event(START + timedelta(minutes=m), d, a, "s", u, "COMMITTED", evil) for m, d, a, u, evil in requests]
    return DataSet(START, events, {}, {}, {"s": (places, frozenset(["root-admin"]))}, [])

def run(data, **method): return play(data, Method("", **method), active=lambda at: True)
def grants(device, n, first=0, evil=False): return [(first + i, device, "grant_admin", f"{device}{i}", evil) for i in range(n)]
def look(rows): return [(r.status, r.decided_at == r.at, r.asked) for r in rows]
AT_ONCE, AFTER = ("COMMITTED", True, False), ("COMMITTED", False, True)

def test_the_fourth_waits_for_the_reviewer_and_blocks_nobody():
    rows = run(small(*grants("a", 5), (10, "b", "grant_admin", "x", False)), limit=limit(3))
    assert look(rows) == [AT_ONCE] * 3 + [AFTER] * 2 + [AT_ONCE]

def test_an_allowed_request_does_not_count():
    """The fourth is allowed. A day later the three free ones are forgotten, so three more are free again (D15)."""
    rows = run(small(*grants("a", 4), *[(24 * 60 + 10 + i, "a", "grant_admin", f"y{i}", False) for i in range(4)]), limit=limit(3))
    assert look(rows) == ([AT_ONCE] * 3 + [AFTER]) * 2

def test_later_requests_wait_behind_a_held_one_only_before_the_queue():
    marks = lambda e, s: e.subject == "a0"
    waits, passes = (run(small(*grants("a", 1), (1, "a", "revoke_admin", "root", False), *grants("a", 2, 2)[1:]), marks=marks, before_queue=b) for b in (True, False))
    assert look(waits)[2] == ("COMMITTED", False, False)
    assert look(passes)[2] == AT_ONCE

def test_the_thief_is_reported_with_the_first_answer():
    rows = run(small(*grants("t", 5, evil=True), *grants("t", 1, 24 * 60, True)), limit=limit(3))
    assert [r.status for r in rows] == ["COMMITTED"] * 3 + ["REJECTED"] * 2 + ["REFUSED"]

def test_without_holds_the_outcomes_are_those_of_the_generator():
    data = generate(1, attacks=False)
    assert [r.status for r in play(data, Method(""))] == [e.status for e in data.events]

def test_holds_begin_in_week_five():
    data = generate(1, attacks=False)
    rows = play(data, Method("", limit(1)))
    assert not any(r.held for r in rows if r.at < START + timedelta(weeks=4)) and any(r.held for r in rows)

# ---- which requests count

def test_the_window_of_an_attack():
    data = small((0, "a", "grant_admin", "u", False), (10, "t", "grant_admin", "v", True), (20, "a", "grant_admin", "w", False),
                 (10 + 24 * 60, "a", "grant_admin", "x", False), (11 + 24 * 60, "a", "grant_admin", "y", False))
    assert attacked(data) == {1, 2, 3}

# ---- equal review work

class NoForest:     # any score will do here
    def risk(self, s): return s.vs_usual * 0.01 + s.share_today

@pytest.fixture(scope="module")
def equal():
    data = generate(3, attacks=False)
    return data, equal_methods(data, 3, NoForest())

def test_every_method_needs_the_same_review_work(equal):
    """Measured on the devices where it was set. A held request that is allowed uses up no free one, so the played
    result can differ a little from the threshold's own count, which must be within half a point."""
    data, methods = equal
    assert [m.name for m in methods[MAIN]] == list(EQUAL)
    chosen = normal_days(data, parts(data.devices)[1])
    for m in methods[MAIN]:
        rows = decisions(play(data, m), chosen)
        found = sum(r.asked for r in rows) / len(rows)
        assert abs(found - MAIN) < (0.03 if m.name == EQUAL[0] else 0.012), (m.name, found)

def test_random_marks_do_not_read_a_signal(equal):
    data, methods = equal
    marks = next(m for m in methods[MAIN] if m.name == RANDOM).marks
    seen = set()
    class Watch:
        def __getattr__(self, name): seen.add(name); return 0
        def __getitem__(self, i): seen.add(i); return 0
    found = [marks(e, Watch()) for e in data.events]
    assert not seen and 0.02 < sum(found) / len(found) < 0.12

def test_a_missing_score_never_holds():
    assert not above(lambda e, s: 1, 0)(None, None)
    assert chance(1, "x") == chance(1, "x") != chance(2, "x")
