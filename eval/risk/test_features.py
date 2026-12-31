"""Module 2.2, the eight signals. Each expected value was worked out by hand:  python -m pytest eval/risk"""
from datetime import datetime, timedelta, timezone
import pytest
from eval.risk.events import Event
from eval.risk.features import SIGNALS, History, table
from eval.risk.generate import generate

NOW = datetime(2027, 3, 1, 12, tzinfo=timezone.utc)
G, R = "grant_admin", "revoke_admin"

def ev(hours_ago, device="a", action=G, item="s1", subject="x", status="COMMITTED", decided=None):
    return Event(NOW - timedelta(hours=hours_ago), device, action, item, subject, status, False,
                 None if decided is None else NOW - timedelta(hours=decided))

# 20 committed requests of device a, one a day: 15 grants and 5 removals. The oldest is 21 days old, the newest 2.
OLD = [ev(24 * d, action=R if d <= 6 else G, subject=f"old{d}") for d in range(21, 1, -1)]
NEW = ev(0, subject="x")

def look(*today, new=NEW, old=OLD): return table([*old, *today, new])[-1]

def test_the_order_of_the_signals():
    assert SIGNALS == ("same_today", "vs_usual", "items_today", "new_item",
                       "action_share", "new_name", "undoes_other", "share_today")

def test_a_quiet_day():
    # 15 grants in 21 days: (0 + 1) / (15/21 + 1) = 21/36
    assert look() == pytest.approx((0, 21 / 36, 1, 0, 15 / 20, 1, 0, 1.0))

def test_same_today_counts_this_device_action_and_item():
    others = [ev(5, device="b"), ev(4, action=R), ev(3, item="s2")]
    assert look(ev(23), *others, ev(1)).same_today == 2

def test_same_today_ends_after_24_hours():
    assert look(ev(24)).same_today == 0
    assert look(ev(23.99)).same_today == 1

def test_vs_usual():
    # 3 more grants today: 18 grants in 21 days, so (3 + 1) / (18/21 + 1) = 84/39
    assert look(ev(3), ev(2), ev(1)).vs_usual == pytest.approx(84 / 39)

def test_vs_usual_of_a_device_that_started_today():
    # 20 grants, the oldest 10 hours ago. Less than a day counts as one day: (20 + 1) / (20/1 + 1) = 1
    assert look(old=[ev(10 - i / 10) for i in range(20)]).vs_usual == pytest.approx(1)

def test_items_today_includes_this_one():
    assert look(ev(30, item="s4"), ev(5, item="s2"), ev(4, item="s2"), ev(3, item="s3"), ev(2, device="b", item="s5")).items_today == 3

def test_new_item():
    assert look(new=ev(0, item="s2")).new_item == 1
    assert look(ev(5, item="s2"), new=ev(0, item="s2")).new_item == 0
    assert look(ev(5, item="s2", status="REJECTED"), new=ev(0, item="s2")).new_item == 1       # asked, never changed
    assert look(ev(5, device="b", item="s2"), new=ev(0, item="s2")).new_item == 1

def test_action_share():
    assert look(new=ev(0, action=R, subject="x")).action_share == 5 / 20
    assert look(new=ev(0, action="raise_limit", subject=None)).action_share == 0

def test_new_name_looks_at_the_whole_company():
    assert look(new=ev(0, subject="old9")).new_name == 0
    assert look(ev(5, device="b", item="s9", subject="x")).new_name == 0
    assert look(ev(5, device="b", subject="x", status="REJECTED")).new_name == 1

def test_undoes_other():
    back = ev(0, action=R, subject="x")
    assert look(ev(5, device="b"), new=back).undoes_other == 1
    assert look(ev(5, device="b", action=R), new=NEW).undoes_other == 1         # the other way round
    assert look(ev(5), new=back).undoes_other == 0                              # his own change
    assert look(ev(24, device="b"), new=back).undoes_other == 0                 # too long ago
    assert look(ev(5, device="b", item="s2"), new=back).undoes_other == 0       # another system
    assert look(ev(5, device="b", status="REJECTED"), new=back).undoes_other == 0       # it never happened
    assert look(ev(5, device="b", action=R), new=back).undoes_other == 0        # the same change again
    assert look(ev(6, device="b"), ev(5, action=R), new=NEW).undoes_other == 0  # b added, a removed: a now undoes himself

def test_share_today():
    # a has 1 and b has 2 earlier requests on s1. With this one: 2 of 4
    assert look(ev(5), ev(4, device="b"), ev(3, device="b"), ev(2, device="b", item="s2")).share_today == 0.5

@pytest.mark.parametrize("status", ["VALIDATED", "QUARANTINED", "WAITING_DEPENDENCY", "REJECTED", "CLOSED"])
def test_today_counts_every_request_but_history_only_committed_ones(status):
    row = look(ev(2, item="s2", status=status), new=ev(0, item="s2"))
    assert (row.same_today, row.items_today, row.share_today) == (1, 1, 1.0)
    assert (row.new_item, row.new_name, row.action_share) == (1, 1, 15 / 20)

def test_fewer_than_20_committed_requests_gives_no_score():
    assert look(old=OLD[1:]) is None
    assert look(ev(2, status="REJECTED"), old=OLD[1:]) is None
    assert look(ev(2, device="b"), old=OLD[1:]) is None
    assert look(ev(2), old=OLD[1:]) is not None

def test_history_ends_after_28_days():
    assert look(old=[ev(24 * 28), *OLD[1:]]) is None
    assert look(old=[ev(24 * 28 - 1), *OLD[1:]]) is not None

def test_never_means_never():
    """Longer ago than 28 days, this device changed s7 and somebody added this user."""
    row = look(old=[ev(24 * 40, item="s7", subject="y"), *OLD], new=ev(0, item="s7", subject="y"))
    assert (row.new_item, row.new_name, row.action_share) == (0, 0, 15 / 20)

def test_without_a_user_name_two_signals_are_empty():
    row = look(ev(2, device="b", subject=None), new=ev(0, subject=None))
    assert (row.new_name, row.undoes_other) == (None, None)
    assert None not in row[:5] and row.share_today == 0.5

def test_a_later_decision_is_not_known_before():
    """b's request arrives 5 hours ago, and a reviewer allows it 2 hours ago."""
    slow = ev(5, device="b", subject="x", decided=2)
    early, late = ev(3, action=R), ev(1, action=R)
    rows = table([*OLD, slow, early._replace(status="REJECTED"), late])
    assert [(r.new_name, r.undoes_other) for r in rows[-2:]] == [(1, 0), (0, 1)]

def test_requests_at_the_same_moment_see_the_ones_before_them():
    rows = table([*OLD, *[NEW] * 6])
    assert [r.same_today for r in rows[-6:]] == [0, 1, 2, 3, 4, 5]

def test_wrong_order_is_refused():
    h = History()
    h.add(ev(1))
    with pytest.raises(ValueError): h.add(ev(2))

# ---- on real data of set A

@pytest.fixture(scope="module")
def events(): return generate(3).events
@pytest.fixture(scope="module")
def rows(events): return table(events)

def test_features_use_only_the_past(events, rows):
    """Cuts the list at some moments, and takes back every decision that came later: nothing changes."""
    for cut in range(200, len(events), 700):
        now = events[cut].at
        known = [e if e.decided_at <= now else e._replace(status="QUARANTINED", decided_at=None) for e in events[:cut + 1]]
        assert table(known) == rows[:cut + 1]

def test_labels_are_not_read(events, rows):
    assert table([e._replace(is_attack=not e.is_attack) for e in events]) == rows

def slow(events, i):
    """The definitions once more, written without any memory. Slow, but easy to check by reading."""
    e, day = events[i], timedelta(days=1)
    done = [x for x in events[:i] if x.status == "COMMITTED" and x.decided_at <= e.at]
    today = [x for x in events[:i] if x.at > e.at - day]
    past = [x for x in done if x.device == e.device and x.at > e.at - 28 * day]
    if len(past) < 20: return None
    same = len([x for x in today if (x.device, x.action, x.item) == (e.device, e.action, e.item)])
    usual = len([x for x in past if x.action == e.action]) / max((e.at - min(x.at for x in past)) / day, 1)
    here = [x.device for x in today if x.item == e.item] + [e.device]
    changes = sorted((x for x in done if (x.item, x.subject) == (e.item, e.subject)), key=lambda x: x.decided_at)
    last = changes[-1] if changes else None
    undoes = last and last.device != e.device and last.action != e.action and last.at > e.at - day
    named = e.subject is not None
    return (same, (same + 1) / (usual + 1), len({x.item for x in today if x.device == e.device} | {e.item}),
            int(not any((x.device, x.item) == (e.device, e.item) for x in done)),
            len([x for x in past if x.action == e.action]) / len(past),
            int(not any(x.subject == e.subject for x in done)) if named else None,
            int(bool(undoes)) if named else None, here.count(e.device) / len(here))

def test_same_as_the_slow_definition(events, rows):
    chosen = {*range(0, len(events), 9), *(i for i, e in enumerate(events) if e.is_attack or e.subject is None)}
    assert sum(rows[i] is not None and rows[i].undoes_other == 1 for i in chosen) > 0
    for i in chosen:
        expected = slow(events, i)
        assert rows[i] == (expected and pytest.approx(expected, nan_ok=False)), events[i]
