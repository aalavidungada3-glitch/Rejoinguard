"""Module 2.1, data set A. Needs no database:  python -m pytest eval/risk"""
import os
import subprocess
import sys
from collections import Counter
from datetime import timedelta
import pytest
from eval.risk.events import Event, check
from eval.risk.generate import (
    BLOCK, HABITS, RAISE_BY, START, SYSTEMS, WEEKS, WEEKS_BEFORE_ATTACKS, Replay, Request, generate, over_limit)

WEEK = timedelta(weeks=1)

@pytest.fixture(scope="module")
def data(): return generate(1)
@pytest.fixture(scope="module")
def normal(): return generate(1, attacks=False)

def test_same_seed_same_data(data):
    assert generate(1) == data
    assert generate(2).events != data.events

def test_same_data_in_another_process():
    """Python orders sets of text differently in each process. The data must not depend on that."""
    code = "import hashlib; from eval.risk.generate import generate; print(hashlib.sha256(repr(generate(1).events).encode()).hexdigest())"
    out = {subprocess.run([sys.executable, "-c", code], env=os.environ | {"PYTHONHASHSEED": s}, check=True,
                          capture_output=True, text=True).stdout for s in ("1", "2")}
    assert len(out) == 1

def test_devices_weeks_and_roles(data, normal):
    assert len(data.devices) == 60 and len(data.systems) == SYSTEMS
    assert {e.device for e in normal.events} == set(data.devices)
    weeks = {(e.at - START) // WEEK for e in normal.events}
    assert weeks >= set(range(WEEKS)) and max(weeks) <= WEEKS      # an offline device may arrive a little later
    roles = [*data.devices.values()]
    for part in (roles[:40], roles[40:50], roles[50:]):
        assert Counter(part) == Counter(BLOCK * (len(part) // len(BLOCK)))

def test_admission_order_and_format(data, normal):
    for events in (data.events, normal.events):
        check(events)
        assert all(e.status in ("COMMITTED", "REJECTED") and e.decided_at for e in events)

@pytest.mark.parametrize("change, problem", [
    ({"at": START - WEEK}, "admission order"), ({"status": "committed"}, "unknown status"),
    ({"decided_at": START - WEEK}, "decided before"), ({"is_attack": 1}, "is_attack")])
def test_check_finds_a_wrong_list(change, problem):
    good = Event(START, "a", "grant_admin", "s", "u", "COMMITTED", False)
    with pytest.raises(ValueError, match=problem): check([good, good._replace(**change)])

def test_all_five_habits_on_the_last_ten_devices(data, normal):
    assert Counter(a.habit for a in data.attacks) == {h: 2 for h in HABITS}
    assert {a.device for a in data.attacks} == set([*data.devices][-10:])
    assert not any(e.is_attack for e in normal.events)
    for a in data.attacks:
        assert START + WEEKS_BEFORE_ATTACKS * WEEK <= a.at
        mine = [e for e in data.events if e.device == a.device]
        assert any(e.is_attack for e in mine)
        assert all(e.is_attack == (e.at >= a.at) for e in mine)     # the owner stops, the thief starts

@pytest.mark.parametrize("seed", range(3))
def test_each_habit_does_what_its_name_says(seed):
    data = generate(seed)
    for a in data.attacks:
        evil = [e for e in data.events if e.device == a.device and e.is_attack]
        own = {e.subject for e in data.events if e.device == a.device and not e.is_attack}
        actions, took = [e.action for e in evil], evil[-1].at - evil[0].at
        if a.habit == "fast filling":
            assert actions[0] == "raise_limit" and set(actions[1:]) == {"grant_admin"}
            assert len({e.item for e in evil}) == 1 and took < timedelta(minutes=10)
        elif a.habit == "one or two a day":
            assert max(Counter((e.at - a.at) // timedelta(days=1) for e in evil).values()) <= 2
            assert took > timedelta(days=5)
        elif a.habit == "copies the owner":
            week = [(e.at + WEEK, e.item) for e in data.events if e.device == a.device and a.at - WEEK <= e.at < a.at]
            assert [(e.at, e.item) for e in evil] == week
            assert sum(e.subject in own for e in evil) >= len(evil) / 2
        elif a.habit == "remove then add":
            assert actions == ["revoke_admin", "grant_admin"] * (len(evil) // 2)
        else:
            assert len({e.item for e in evil}) >= 5
            assert max(Counter(e.item for e in evil).values()) <= 2

def test_only_permitted_systems(data):
    assert all(e.item in data.allowed[e.device] for e in data.events)

def test_same_honest_requests_without_thieves(data, normal):
    first = min(a.at for a in data.attacks)
    assert [e for e in data.events if e.at < first and e.decided_at < first] == \
           [e for e in normal.events if e.at < first and e.decided_at < first]
    what = lambda events: {e[:5] for e in events if not e.is_attack}
    assert what(data.events) <= what(normal.events)

def test_committed_requests_never_break_the_rule(data):
    """Plays only the committed requests in the order of their commits: every one must be possible."""
    state = {s: (limit, set(admins)) for s, (limit, admins) in data.systems.items()}
    for e in sorted((e for e in data.events if e.status == "COMMITTED"), key=lambda e: e.decided_at):
        limit, admins = state[e.item]
        if e.action == "raise_limit": state[e.item] = limit + RAISE_BY, admins
        elif e.action == "grant_admin":
            assert e.subject not in admins
            admins.add(e.subject)
        else: admins.remove(e.subject)
        assert 1 <= len(admins) <= state[e.item][0]

def test_a_full_system_waits_for_the_reviewer():
    """One place. The raise is answered after an hour, so the second person waits, and then gets in."""
    def play(is_attack):
        world, hour = Replay({"s": (2, frozenset(["root-admin"]))}), timedelta(hours=1)
        world.submit(START, Request(START, "a", "raise_limit", "s", None, hour), is_attack)
        for user in ("one", "two"): world.submit(START, Request(START, "b", "grant_admin", "s", user))
        world.run()
        return [(e.status, e.decided_at - START) for e in world.events()]
    hour, now = timedelta(hours=1), timedelta(0)
    assert play(False) == [("COMMITTED", hour), ("COMMITTED", now), ("COMMITTED", hour)]
    assert play(True) == [("REJECTED", hour), ("COMMITTED", now), ("REJECTED", hour)]      # the thief's raise is declined

def test_over_limit():
    """Four in one hour with a limit of 3: only the fourth. A fifth the next day is free again."""
    at = [timedelta(minutes=m) for m in (0, 10, 20, 30, 24 * 60 + 5)]
    events = [Event(START + t, "a", "grant_admin", "s", f"u{i}", "COMMITTED", False) for i, t in enumerate(at)]
    assert over_limit(events) == {3}
