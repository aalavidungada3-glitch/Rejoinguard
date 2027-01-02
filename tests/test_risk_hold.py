"""Stage 4 of the ML plan, modules 4.4, 4.5 and 4.7: scoring when a request arrives, the hold, and the order afterwards.
The model is replaced: every request for a user called field-odd... gets a high score, every other one a low score."""
import json
import logging
import random
from types import SimpleNamespace
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from rejoinguard.api import main
from rejoinguard.contracts.envelope import Envelope
from rejoinguard.engine.review import confirm
from rejoinguard.intake.enroll import add_staff, contain_device, replace_grants
from rejoinguard.policies.access import play
from rejoinguard.risk import check
from rejoinguard.risk.forest import Signals
from tests.test_risk_database import insert
from tests.test_risk_model import GOOD, write

DONE, HELD = ("COMMITTED", "OK"), ("WAITING_DEPENDENCY", "RISK_REVIEW")
LIMIT, LINE = ("WAITING_DEPENDENCY", "DAILY_LIMIT_REVIEW"), ("WAITING_DEPENDENCY", "CLIENT_QUOTA_WAIT")
MODEL = SimpleNamespace(model_id="fixed", threshold=0.5, score=lambda s: 0.9 if s.new_name else 0.1)

def fixed_signals(c, env, rkey, subject_field, now=None):
    return Signals(0, 1.0, 1, 0, 0.5, int(str(env.payload.get(subject_field)).startswith("field-odd")), 0, 1.0)

@pytest.fixture
def risky(site, monkeypatch):
    site.sql("UPDATE systems SET admin_limit = 100 WHERE system_id = 'PAYROLL'", site.app)
    monkeypatch.setattr(check, "signals", fixed_signals)
    monkeypatch.setattr(check, "forest", lambda: MODEL)
    monkeypatch.setenv("RISK_MODE", "hold")
    site.mode = lambda m: monkeypatch.setenv("RISK_MODE", m)
    return site

def add(a, *names, after=()):
    ops = [(a.name, a.offline.record("grant_admin", "admin_access", "PAYROLL", {"user": f"field-{n}"}, after).operation_id) for n in names]
    a.sync()
    return ops
def look(site, ops): return [site.look(o) for o in ops]
def review(site, op, allowed): confirm(site.rg, site.reviewer, site.uid(op), allowed, "test")
def limit(site, a, n): replace_grants(site.rg, "t1", a.name, [("grant_admin", "admin_access", "*", {"users": "field-*", "per_day": n})])
def scores(site):
    with site.rg.connect() as c:
        return [tuple(r) for r in c.execute(text("SELECT o.operation_id, r.score, r.held FROM risk_scores r JOIN operations o USING (operation_uid)"
                                                 " ORDER BY o.client_id, o.sequence"))]
def results(site):
    with site.rg.connect() as c:
        return [tuple(r) for r in c.execute(text("SELECT status, reason_code, resource_queue_index FROM operations ORDER BY client_id, sequence"))]

# ---- 4.4: scored once, saved once, and no harm if it fails

def test_off_writes_nothing(risky, monkeypatch):
    def never(*_): raise AssertionError("the model was used")
    monkeypatch.setattr(check, "forest", never)
    a = risky.laptop("a")
    for m in ("off", ""):       # Docker passes an empty text if the setting is there without a value
        risky.mode(m); ops = add(a, "odd" + m); risky.work()
        assert look(risky, ops) == [DONE]
    monkeypatch.delenv("RISK_MODE"); ops = add(a, "odd-unset"); risky.work()
    assert look(risky, ops) == [DONE] and scores(risky) == []

def test_a_wrong_mode_is_off(risky, caplog):
    risky.mode("Hold!")
    ops = add(risky.laptop("a"), "odd"); risky.work()
    assert look(risky, ops) == [DONE] and scores(risky) == [] and "RISK_MODE must be" in caplog.text

def test_shadow_mode_holds_nothing(risky):
    risky.mode("shadow")
    ops = add(risky.laptop("a"), "odd", "b"); risky.work()
    assert look(risky, ops) == [DONE] * 2
    assert scores(risky) == [(ops[0][1], 0.9, False), (ops[1][1], 0.1, False)]

def test_scored_once_and_never_again(risky):
    a = risky.laptop("a")
    ops = add(a, *(f"n{i}" for i in range(4)), "odd", "late"); before = scores(risky)
    assert len(before) == 6
    for _ in range(10): risky.work()
    assert scores(risky) == before and look(risky, ops) == [DONE] * 4 + [HELD, LINE]

def test_a_request_from_before_the_check_gets_no_score_later(risky):
    """It joined the chain while the check was off. Turning it on does not change what was decided then."""
    a, b = risky.laptop("a"), risky.laptop("b")
    first = a.offline.record("grant_admin", "admin_access", "PAYROLL", {"user": "field-1"})
    risky.mode("off"); op = add(b, "odd", after=[("a", first.operation_id)])[0]
    assert risky.look(op) == ("WAITING_DEPENDENCY", "DEP_WAIT")
    risky.mode("hold"); a.sync(); risky.work(); risky.work()
    assert risky.look(op) == DONE and [s[0] for s in scores(risky)] == [first.operation_id]

def test_naming_a_prerequisite_is_no_way_around_the_score(risky):
    a, b = risky.laptop("a"), risky.laptop("b")
    first = a.offline.record("grant_admin", "admin_access", "PAYROLL", {"user": "field-1"})
    op = add(b, "odd", after=[("a", first.operation_id)])[0]
    assert risky.look(op) == ("WAITING_DEPENDENCY", "DEP_WAIT") and scores(risky) == [(op[1], 0.9, True)]
    risky.mode("off")           # the mark was made when it arrived, so it stays
    a.sync(); risky.work(); risky.work()
    assert risky.look(op) == HELD

def test_an_early_arrival_is_scored_when_it_joins(risky):
    a = risky.laptop("a")
    ops = [a.do("grant_admin", "field-1"), a.do("grant_admin", "field-odd")]
    one, two = a.offline.unsent()
    a.send([two]); assert scores(risky) == []
    a.send([one]); assert [s[2] for s in scores(risky)] == [False, True] and risky.look(ops[1]) == HELD

def broken_query(c, *_): c.execute(text("SELECT no_such_column FROM operations"))
def broken_python(*_): raise ZeroDivisionError
@pytest.mark.parametrize("name,value", [("signals", broken_query), ("signals", broken_python),
    ("forest", lambda: SimpleNamespace(model_id="x", threshold=0.5, score=broken_python)),
    ("forest", lambda: SimpleNamespace(model_id="x", threshold=0.5, score=lambda s: float("nan")))], ids=["query", "signals", "score", "nan"])
def test_broken_model_changes_nothing(risky, monkeypatch, caplog, name, value):
    monkeypatch.setattr(check, name, value)
    a = risky.laptop("a"); limit(risky, a, 1)
    ops = add(a, "odd1"); risky.work(); ops += add(a, "odd2")
    assert look(risky, ops) == [DONE, LIMIT]                # the daily limit still works
    assert [s[1:] for s in scores(risky)] == [(None, False)] * 2 and "has no risk score" in caplog.text

def test_a_score_that_cannot_be_saved_changes_nothing(risky, caplog):
    risky.sql("ALTER TABLE risk_scores ADD CHECK (score < 0)")
    ops = add(risky.laptop("a"), "b"); risky.work()
    assert look(risky, ops) == [DONE] and scores(risky) == [] and "was not saved" in caplog.text

@pytest.mark.parametrize("good_hash", [True, False])
def test_a_missing_or_changed_model_turns_the_check_off(risky, monkeypatch, tmp_path, caplog, good_hash):
    path, sha = write(tmp_path, GOOD)
    if good_hash: path.unlink()
    monkeypatch.setattr(check, "forest", lambda: check.load(path, sha if good_hash else "0" * 64))
    ops = add(risky.laptop("a"), "odd"); risky.work()
    assert look(risky, ops) == [DONE] and scores(risky) == [] and "the risk check is off" in caplog.text

def test_the_real_signals_reach_the_score(site, monkeypatch):
    """Only the forest is replaced. A device needs 20 committed requests before it gets a score."""
    from datetime import datetime, timedelta, timezone
    monkeypatch.setattr(check, "forest", lambda: MODEL); monkeypatch.setenv("RISK_MODE", "hold")
    a, b = site.laptop("a"), site.laptop("b")
    now = datetime.now(timezone.utc)
    with site.rg.begin() as c:
        insert(c, [(1000 + i, "a", "grant_admin", "OLD", f"field-{i}", "COMMITTED", now - timedelta(days=i + 1), None) for i in range(20)])
    known, new, young = add(a, "3")[0], add(a, "secret")[0], add(b, "secret2")[0]
    assert scores(site) == [(known[1], 0.1, False), (new[1], 0.9, True), (young[1], None, False)]
    with site.rg.connect() as c: saved = json.dumps(c.execute(text("SELECT features FROM risk_scores")).scalars().all())
    assert "secret" not in saved and '"new_item": 1' in saved

# ---- 4.5: the hold, and the reviewer's answer

def test_a_high_score_waits_outside_the_queue(risky):
    a, b = risky.laptop("a"), risky.laptop("b")
    op, behind = add(a, "odd", "a2"); other = add(b, "b1")[0]; risky.work()
    assert look(risky, [op, behind, other]) == [HELD, LINE, DONE]       # the device keeps its own order, others go on
    assert risky.row(op)["resource_queue_index"] is None
    review(risky, op, True); risky.work()
    assert look(risky, [op, behind]) == [DONE] * 2
    with risky.rg.connect() as c:
        assert c.execute(text("SELECT target, outcome FROM audit_logs WHERE action = 'HELD_BEFORE_QUEUE'")).all() == [(op[1], "RISK_REVIEW")]

def test_decline_and_time(risky):
    no, never = add(risky.laptop("a"), "odd1", "odd2")
    review(risky, no, False); risky.work()
    assert look(risky, [no, never]) == [("REJECTED", "RISK_DECLINED"), HELD]
    risky.sql("UPDATE operations SET chain_verified_at = chain_verified_at - interval '2 days'"); risky.work()
    assert risky.look(never) == HELD
    risky.sql("UPDATE operations SET chain_verified_at = chain_verified_at - interval '6 days'"); risky.work()
    assert risky.look(never) == ("CLOSED", "WAIT_TTL_EXPIRED")
    assert not any("odd" in x for x in risky.system()[1])

@pytest.mark.parametrize("allowed,end", [(True, DONE), (False, ("REJECTED", "DAILY_LIMIT_DECLINED"))])
def test_held_by_both_needs_one_answer(risky, allowed, end):
    a = risky.laptop("a"); limit(risky, a, 1)
    add(a, 1); risky.work(); op = add(a, "odd")[0]
    assert risky.look(op) == LIMIT
    review(risky, op, allowed); risky.work()
    assert risky.look(op) == end

def test_an_answer_about_the_score_covers_the_limit_too(risky):
    a = risky.laptop("a"); limit(risky, a, 1)
    first, op = add(a, 1, "odd")            # the first one is not decided yet, so the limit does not hold the second one
    assert risky.look(op) == HELD
    risky.work(); review(risky, op, True); risky.work()
    assert look(risky, [first, op]) == [DONE] * 2

def test_a_low_score_never_helps(risky):
    a = risky.laptop("a"); limit(risky, a, 1)
    add(a, 1); risky.work()
    big = add(a, 2)[0]
    wrong = a.do("grant_admin", "ceo"); a.sync(); risky.work()
    assert look(risky, [big, wrong]) == [LIMIT, ("REJECTED", "GRANT_LIMIT_EXCEEDED")]

def test_an_allowed_request_is_still_checked(risky):
    """The answer covers the score only. The application's rule and a stolen key count as always."""
    a = risky.laptop("a")
    twice = add(a, "1", "odd1"); risky.work(); risky.sql("UPDATE systems SET admin_limit = 3 WHERE system_id = 'PAYROLL'", risky.app)
    review(risky, twice[1], True); risky.work()
    assert risky.look(twice[1]) == ("REJECTED", "LIMIT_REACHED")
    risky.sql("UPDATE systems SET admin_limit = 100 WHERE system_id = 'PAYROLL'", risky.app)
    op = add(a, "odd2")[0]; contain_device(risky.rg, "t1", "a"); review(risky, op, True); risky.work()
    assert risky.look(op) == ("QUARANTINED", "KEY_REVOKED_REVIEW")

def test_the_reviewer_sees_words_and_no_score(risky, monkeypatch):
    monkeypatch.setattr(main, "get_db", lambda: risky.rg)
    a = risky.laptop("a"); add(a, "odd"); b = risky.laptop("b"); limit(risky, b, 1); add(b, 1); risky.work(); add(b, 2)
    r = TestClient(main.app).get("/api/v1/quarantine", headers={"Authorization": "Bearer " + add_staff(risky.rg, "t1", "REVIEWER")})
    odd, limited = r.json()["operations"]
    assert odd["reason_code"] == "RISK_REVIEW" and odd["unusual"] == ["This user name was never used in a completed request before."]
    assert not {"score", "features", "threshold", "application_id"} & set(odd) and "unusual" not in limited

# ---- 4.7: the same end as strict queue order

@pytest.mark.parametrize("seed", range(8))
def test_same_result_as_strict_order_with_holds(risky, seed):
    """Random requests, holds and answers on PostgreSQL. What got a place, played in queue order, gives the same end."""
    rng = random.Random(seed)
    risky.sql(f"UPDATE systems SET admin_limit = {rng.randint(3, 6)} WHERE system_id = 'PAYROLL'", risky.app)
    limit_, admins = risky.system(); start = (limit_, frozenset(admins))
    laptops = [risky.laptop(n) for n in "abc"]
    if seed % 2: replace_grants(risky.rg, "t1", "a", [("grant_admin", "admin_access", "*", {"users": "field-*", "per_day": 2}),
        ("revoke_admin", "admin_access", "*", {"users": "field-*"}), ("raise_limit", "admin_access", "*", {"max_raise": 10})])
    users, declined, held = [f"field-{x}" for x in ("1", "2", "3", "odd1", "odd2", "odd3")], set(), 0
    def answers(chance):
        nonlocal held
        with risky.rg.connect() as c:
            rows = c.execute(text("SELECT operation_uid, client_id, operation_id, status FROM operations WHERE reason_code IN ('RISK_REVIEW', 'DAILY_LIMIT_REVIEW', 'REVIEW_REQUIRED')"
                                  " AND status IN ('WAITING_DEPENDENCY', 'QUARANTINED') ORDER BY client_id, sequence")).all()
        for r in rows:
            if rng.random() < chance:
                yes = rng.random() < 0.6
                confirm(risky.rg, risky.reviewer, str(r.operation_uid), yes, "test")
                held += r.status == "WAITING_DEPENDENCY"
                if not yes and r.status == "QUARANTINED": declined.add((r.client_id, r.operation_id))
    for _ in range(30):
        a, kind = rng.choice(laptops), rng.random()
        if kind < 0.1: a.do("raise_limit", 1)
        else: a.do("grant_admin" if kind < 0.65 else "revoke_admin", rng.choice(users))
        if rng.random() < 0.6: a.sync()
        if rng.random() < 0.5: risky.work()
        if rng.random() < 0.3: answers(0.4)
    for a in laptops: a.sync()
    for _ in range(60):
        risky.work(); answers(1)
        if all(s in ("COMMITTED", "REJECTED") for s, *_ in results(risky)): break
    else: raise AssertionError(results(risky))
    with risky.rg.connect() as c:
        rows = c.execute(text("SELECT client_id, operation_id, status, envelope FROM operations WHERE resource_queue_index IS NOT NULL ORDER BY resource_queue_index")).all()
    state, done = play(start, [Envelope.model_validate(r.envelope) for r in rows], frozenset(declined))
    end = risky.system()
    assert state == (end[0], frozenset(end[1])) and done == {(r.client_id, r.operation_id) for r in rows if r.status == "COMMITTED"}
    assert 1 <= len(end[1]) <= end[0] and held > 0
