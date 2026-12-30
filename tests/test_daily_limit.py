"""Stage 1 of the ML plan: more than per_day requests wait for a reviewer, before they have a queue place."""
import threading
from concurrent.futures import ThreadPoolExecutor
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from rejoinguard.api import main
from rejoinguard.engine.review import ReviewError, confirm
from rejoinguard.intake import daily_limit
from rejoinguard.intake.auth import find_principal
from rejoinguard.intake.daily_limit import Usage, strictest, verdict
from rejoinguard.intake.enroll import add_staff, contain_device, replace_grants

HELD, DONE = ("WAITING_DEPENDENCY", "DAILY_LIMIT_REVIEW"), ("COMMITTED", "OK")
LINE = ("WAITING_DEPENDENCY", "CLIENT_QUOTA_WAIT")

@pytest.fixture
def room(site):
    site.sql("UPDATE systems SET admin_limit = 100 WHERE system_id = 'PAYROLL'", site.app)
    return site

def limited(site, name, *per_day):
    """A laptop with one permission to add administrators for each value. None: without a limit."""
    a = site.laptop(name)
    allow(site, a, *per_day)
    return a

def allow(site, a, *per_day):
    replace_grants(site.rg, "t1", a.name, [("revoke_admin", "admin_access", "*", {"users": "field-*"}), ("raise_limit", "admin_access", "*", {"max_raise": 10}),
        *(("grant_admin", "admin_access", "*", {"users": "field-*"} | ({} if n is None else {"per_day": n})) for n in per_day)])

def add(a, *names, system="PAYROLL"):
    ops = [a.do("grant_admin", f"field-{n}", system) for n in names]
    a.sync()
    return ops
def look(site, ops): return [site.look(o) for o in ops]
def review(site, op, allowed): confirm(site.rg, site.reviewer, site.uid(op), allowed, "test")
def later(site, hours, *devices):
    for d in devices: site.sql(f"UPDATE operations SET chain_verified_at = chain_verified_at - interval '{hours} hours' WHERE client_id = '{d.name}'")
def held_entries(site):
    with site.rg.connect() as c: return c.execute(text("SELECT target FROM audit_logs WHERE action = 'HELD_BEFORE_QUEUE' ORDER BY id")).scalars().all()

# ---- the value and the rule

def test_strictest_limit(): assert [strictest(x) for x in ([], [{}], [{"per_day": 5}, {"per_day": 3}, {}])] == [None, None, 3]

UNUSABLE = ["3", 0, -1, 2.5, None, True, [3]]
@pytest.mark.parametrize("value", UNUSABLE)
def test_unusable_limit_refuses(room, monkeypatch, value):
    with pytest.raises(ValueError): strictest([{"per_day": 3}, {"per_day": value}])
    a = room.laptop("a")
    replace_grants(room.rg, "t1", "a", [("grant_admin", "admin_access", "*", {"users": "field-*", "per_day": v}) for v in (3, value)])
    assert look(room, add(a, "x")) == [("REJECTED", "PERMISSION_INVALID")]
    monkeypatch.setattr(main, "get_db", lambda: room.rg)
    http, me = TestClient(main.app), {"Authorization": "Bearer " + add_staff(room.rg, "t1", "ADMIN")}
    grants = [{"action": "grant_admin", "resource_type": "admin_access", "resource_scope": "*", "limits": {"per_day": value}}]
    assert http.post("/api/v1/admin/clients/a/grants", json=grants, headers=me).status_code == 422
    new = {"application_id": "access", "client_id": "new", "public_key": "ab" * 32, "grants": grants}
    assert http.post("/api/v1/admin/clients", json=new, headers=me).status_code == 422
    grants[0]["limits"]["per_day"] = 1
    assert http.post("/api/v1/admin/clients/a/grants", json=grants, headers=me).status_code == 200

@pytest.mark.parametrize("committed,undecided,expected", [(3, 0, "HOLD"), (4, 2, "HOLD"), (2, 1, "WAIT"), (0, 3, "WAIT"), (2, 0, "PASS"), (0, 0, "PASS")])
def test_verdict(committed, undecided, expected): assert verdict(Usage(committed, undecided, 9), 3) == expected

def test_the_strictest_permission_that_allows_the_request_counts(room):
    a = limited(room, "a", 5, 1, None)
    ops = add(a, "one"); room.work(); ops += add(a, "two")
    assert look(room, ops) == [DONE, HELD]
    replace_grants(room.rg, "t1", "a", [("grant_admin", "admin_access", "*", {"users": "field-*"}),
        ("grant_admin", "admin_access", "*", {"users": "other-*", "per_day": 1}), ("grant_admin", "admin_access", "VPN", {"users": "field-*", "per_day": 1})])
    room.system()       # the other two permissions do not allow this request, so they do not limit it
    b = limited(room, "b", None); replace_grants(room.rg, "t1", "b", [("grant_admin", "admin_access", "*", {"users": "field-*"}),
        ("grant_admin", "admin_access", "*", {"users": "other-*", "per_day": 1})])
    ops = add(b, "b1", "b2"); room.work()
    assert look(room, ops) == [DONE, DONE]

# ---- counting

def test_the_fourth_waits_outside_the_queue(room):
    a, b = limited(room, "a", 3), limited(room, "b", 3)
    first = add(a, 1, 2, 3); room.work()
    def places():
        with room.rg.connect() as c: return c.execute(text("SELECT next_queue_index FROM resource_queues WHERE resource_key LIKE '%PAYROLL'")).scalar_one()
    before = places()
    fourth = add(a, 4)[0]
    assert room.look(fourth) == HELD and room.row(fourth)["resource_queue_index"] is None and places() == before
    other = add(b, "b"); room.work()
    assert look(room, first + other) == [DONE] * 4 and room.look(fourth) == HELD

def test_each_action_and_item_has_its_own_count(room):
    a = limited(room, "a", 1)
    room.sql("INSERT INTO systems (system_id, admin_limit) VALUES ('SECOND', 9)", room.app)
    room.sql("INSERT INTO system_admins (system_id, username, granted_by) VALUES ('SECOND', 'root-admin', 'setup')", room.app)
    ops = add(a, 1); room.work()
    ops += add(a, 1, system="SECOND"); ops += [a.do("revoke_admin", "field-1")]; a.sync(); room.work()
    assert look(room, ops) == [DONE] * 3

def test_refused_requests_do_not_count(room):
    a = limited(room, "a", 2)
    add(a, 1); room.work()
    again = add(a, 1, 1); room.work()                        # already an administrator
    assert [s for s, _ in look(room, again)] == ["REJECTED"] * 2
    good = add(a, 2); room.work()
    assert look(room, good) == [DONE]

def test_undecided_requests_make_the_next_one_wait_without_a_reviewer(room):
    a = limited(room, "a", 1)
    ops = add(a, 1, 2)
    assert room.look(ops[1]) == LINE and held_entries(room) == []
    room.work()
    assert look(room, ops) == [DONE, HELD]

def test_a_request_being_committed_counts(room):
    a = limited(room, "a", 1); op = add(a, 1)[0]
    room.sql("UPDATE operations SET status = 'ACCEPTED_PENDING_COMMIT', needs_evaluation = false")
    assert room.look(add(a, 2)[0]) == LINE and room.look(op)[0] == "ACCEPTED_PENDING_COMMIT"

def test_window_moves_on(room):
    a = limited(room, "a", 2)
    add(a, 1, 2); room.work(); later(room, 23, a)
    assert look(room, add(a, 3)) == [HELD]
    review(room, a_last(a), False); room.work()
    later(room, 2, a)
    new = add(a, 4); room.work()
    assert look(room, new) == [DONE]

def a_last(a): return a.name, a.offline.db.execute("SELECT operation_id FROM queue ORDER BY epoch DESC, sequence DESC LIMIT 1").fetchone()[0]

def test_time_alone_never_releases(room):
    a = limited(room, "a", 1)
    add(a, 1); room.work(); op = add(a, 2)[0]
    later(room, 25, a); room.work()
    assert room.look(op) == HELD
    later(room, 6 * 24, a); room.work()
    assert room.look(op) == ("CLOSED", "WAIT_TTL_EXPIRED")

def test_waiting_for_a_day_does_not_make_requests_free(room):
    """A thief fills his queue with requests that need a review, so that others wait behind them until the day is over."""
    a = limited(room, "a", 1)
    big = [a.do("raise_limit", 1) for _ in range(3)]; a.sync(); room.work()
    ops = add(a, 1, 2, 3)
    assert look(room, ops) == [LINE] * 3
    later(room, 30, a)
    for op in big: review(room, op, False)
    for _ in range(3): room.work()
    assert look(room, ops) == [DONE, HELD, HELD]

@pytest.mark.parametrize("per_day", [2, 3])
def test_five_sent_at_the_same_moment(room, per_day):
    a = limited(room, "a", per_day)
    ops = [a.do("grant_admin", f"field-{n}") for n in range(5)]
    with ThreadPoolExecutor(5) as pool: list(pool.map(lambda b: a.send([b]), a.offline.unsent()))
    for _ in range(3): room.work()
    assert sorted(look(room, ops)) == sorted([DONE] * per_day + [HELD] * (5 - per_day))

def test_requests_and_worker_at_the_same_moment(room):
    a, stop = limited(room, "a", 3), threading.Event()
    def worker():
        while not stop.is_set(): room.work()
    t = threading.Thread(target=worker); t.start()
    try:
        for round_ in range(6):
            ops = [a.do("grant_admin", f"field-{round_}-{n}") for n in range(8)]
            with ThreadPoolExecutor(8) as pool: list(pool.map(lambda b: a.send([b]), a.offline.unsent()))
            for o in ops: a.offline.mark(o[1], "SENT")
            for _ in range(100):
                if all(x in (DONE, HELD) for x in look(room, ops)): break
                threading.Event().wait(0.1)
            assert sorted(look(room, ops)) == [DONE] * 3 + [HELD] * 5
            room.sql("UPDATE operations SET status = 'CLOSED' WHERE status = 'WAITING_DEPENDENCY'"); later(room, 48, a)
    finally: stop.set(); t.join()

# ---- the reviewer's answer

def test_an_answer_is_saved_and_the_request_keeps_waiting_for_the_worker(room):
    a = limited(room, "a", 1); add(a, 1); room.work(); op = add(a, 2)[0]
    with pytest.raises(ReviewError, match="FORBIDDEN"): confirm(room.rg, a.user, room.uid(op), True, "me")
    stranger = find_principal(room.rg, add_staff(room.rg, "t2", "REVIEWER"))
    with pytest.raises(ReviewError, match="NOT_FOUND"): confirm(room.rg, stranger, room.uid(op), True, "me")
    review(room, op, True)
    with room.rg.connect() as c:
        assert c.execute(text("SELECT reason_ref, finding FROM review_evidence")).all() == [("DAILY_LIMIT_REVIEW", "SATISFIED")]
    row = room.row(op)
    assert (row["status"], row["needs_evaluation"], row["resource_queue_index"]) == ("WAITING_DEPENDENCY", False, None)

def test_other_waiting_requests_are_not_reviewable(room):
    a = limited(room, "a", 1); ops = add(a, 1, 2)
    with pytest.raises(ReviewError, match="NOT_REVIEWABLE"): review(room, ops[1], True)

def test_allow_keeps_the_devices_own_order(room):
    a = limited(room, "a", 1)
    add(a, 1); room.work()
    fourth, fifth = add(a, 2, 3)
    undo = a.do("revoke_admin", "field-2"); a.sync()
    assert look(room, [fourth, fifth, undo]) == [HELD, HELD, LINE]
    review(room, fifth, True); room.work()
    assert look(room, [fourth, fifth, undo]) == [HELD, LINE, LINE]          # allowed, but the older one comes first
    review(room, fourth, True); room.work()
    assert look(room, [fourth, fifth, undo]) == [DONE] * 3
    order = [room.row(o)["resource_queue_index"] for o in (fourth, fifth, undo)]
    assert order == sorted(order) and room.system()[1] == ["field-1", "field-3", "field-old", "root-admin"]

def test_decline(room):
    a = limited(room, "a", 1)
    add(a, 1); room.work(); second, third = add(a, 2, 3)
    review(room, second, False); room.work()
    assert look(room, [second, third]) == [("REJECTED", "DAILY_LIMIT_DECLINED"), HELD]
    assert "field-2" not in room.system()[1]

def test_a_decline_wins_over_an_allow(room):
    a = limited(room, "a", 1); add(a, 1); room.work(); op = add(a, 2)[0]
    review(room, op, True); review(room, op, False); room.work()
    assert room.look(op) == ("REJECTED", "DAILY_LIMIT_DECLINED")

def test_an_approval_is_for_one_request_only(room):
    a = limited(room, "a", 2)
    add(a, 1, 2); room.work(); op = add(a, 3)[0]
    review(room, op, True); room.work()
    assert room.look(op) == DONE and look(room, add(a, 4)) == [HELD]
    later(room, 25, a)                                       # and it does not use up a free request either
    review(room, a_last(a), False); room.work()
    x = add(a, 5)[0]; room.work(); y = add(a, 6)[0]; room.work()
    assert look(room, [x, y]) == [DONE, DONE] and look(room, add(a, 7)) == [HELD]

def test_an_allowed_request_uses_no_free_one(room):
    a = limited(room, "a", 1)
    add(a, 1); room.work(); op = add(a, 2)[0]; review(room, op, True); room.work()
    site_row = room.row(op)
    with room.rg.connect() as c:
        assert daily_limit.usage(c, "t1", "a", site_row["resource_key"], "grant_admin") == Usage(1, 0, 1)

def test_an_approval_for_another_reason_still_counts(room):
    a = room.laptop("a")
    replace_grants(room.rg, "t1", "a", [("raise_limit", "admin_access", "*", {"max_raise": 10, "per_day": 1})])
    big = a.do("raise_limit", 2); a.sync(); room.work()
    review(room, big, True); room.work()                     # approved because raising needs a second person
    assert room.look(big) == DONE
    more = a.do("raise_limit", 2); a.sync()
    assert room.look(more) == HELD
    review(room, more, True); room.work()
    assert room.look(more) == ("QUARANTINED", "REVIEW_REQUIRED")         # the other review is still needed

def test_allowed_while_three_others_are_undecided(room):
    a = limited(room, "a", 1)
    add(a, 1); room.work()
    big = [a.do("raise_limit", 1) for _ in range(3)]; a.sync(); room.work()
    op = add(a, 2)[0]
    assert room.look(op) == HELD
    review(room, op, True); room.work()
    assert room.look(op) == LINE
    review(room, big[0], False)
    for _ in range(2): room.work()
    assert room.look(op) == DONE                             # without a second answer

def test_stolen_device_with_held_requests(room):
    a = limited(room, "a", 1)
    add(a, 1); room.work(); yes, no = add(a, 2, 3)
    contain_device(room.rg, "t1", "a"); room.work()
    review(room, yes, True); review(room, no, False); room.work()
    assert look(room, [yes, no]) == [("QUARANTINED", "KEY_REVOKED_REVIEW"), ("REJECTED", "DAILY_LIMIT_DECLINED")]
    assert "field-2" not in room.system()[1]

def test_removing_the_limit_does_not_release(room):
    a = limited(room, "a", 1); add(a, 1); room.work(); op = add(a, 2)[0]
    allow(room, a, None); room.work()
    assert room.look(op) == HELD

def test_one_entry_in_the_log(room):
    a = limited(room, "a", 1)
    ops = add(a, 1, 2)                                       # the worker is the first to hold the second one
    for _ in range(5): room.work()
    ops += add(a, 3)                                         # and this one is held when it arrives
    for _ in range(5): room.work()
    assert look(room, ops[1:]) == [HELD] * 2 and held_entries(room) == [ops[1][1], ops[2][1]]

def test_no_limit_changes_nothing(room):
    """Without per_day, and with one that is never reached, the same requests give the same results."""
    results = []
    for name, per_day in (("a", None), ("b", 1000)):
        a = limited(room, name, per_day)
        ops = add(a, *(f"{name}{n}" for n in range(6)))
        ops += [a.do("raise_limit", 5), a.do("grant_admin", "ceo"), a.do("revoke_admin", "field-nobody")]; a.sync()
        early = look(room, ops); room.work()
        results.append((early, look(room, ops)))
        review(room, ops[6], False); room.work()
    assert results[0] == results[1] and results[0][1] == [DONE] * 6 + [
        ("QUARANTINED", "REVIEW_REQUIRED"), ("REJECTED", "GRANT_LIMIT_EXCEEDED"), ("REJECTED", "NOT_ADMIN")]
    assert held_entries(room) == []

# ---- the list for the reviewer

def test_the_list_shows_held_requests(room, monkeypatch):
    monkeypatch.setattr(main, "get_db", lambda: room.rg)
    http = TestClient(main.app)
    def ask(tenant):
        r = http.get("/api/v1/quarantine", headers={"Authorization": "Bearer " + add_staff(room.rg, tenant, "REVIEWER")})
        assert r.status_code == 200
        return r.json()["operations"]
    a, b = limited(room, "a", 2), limited(room, "b", 1)
    add(a, 1, 2); room.work(); three = add(a, 3)[0]; review(room, three, True); room.work()
    many = add(a, *range(10, 15)); add(b, "b1"); room.work(); late = add(b, "b2")[0]
    big = b.do("raise_limit", 1); b.sync(); room.work()
    review(room, late, True); room.work(); after = add(b, "b3")[0]
    rows = ask("t1")
    assert [(r["operation_uid"], r["before_queue"]) for r in rows[:3]] == [(room.uid(big), False), (room.uid(many[0]), True), (room.uid(after), True)]
    assert len(rows) == 7 and rows[1] | {"operation_uid": None} == {"operation_uid": None, "client_id": "a", "action": "grant_admin", "resource_id": "PAYROLL",
        "payload": {"user": "field-10"}, "reason_code": "DAILY_LIMIT_REVIEW", "blocking": False, "before_queue": True, "free_used_24h": 2, "allowed_24h": 1}
    assert (rows[2]["free_used_24h"], rows[2]["allowed_24h"]) == (1, 1)
    assert ask("t2") == []
