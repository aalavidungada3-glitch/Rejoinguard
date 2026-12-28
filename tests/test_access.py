"""The privileged-access application: rules, database protection and safe bypass."""
import random
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from rejoinguard.adapters.access import AccessAdapter
from rejoinguard.contracts.ports import Snapshot
from rejoinguard.engine.review import confirm
from rejoinguard.policies import access
from rejoinguard.policies.access import AccessPolicy, after, op_key, play
from tests.test_contracts import make

P, YES, NO = AccessPolicy(), [{"kind": "CONFIRMATION", "finding": "SATISFIED"}], [{"kind": "CONFIRMATION", "finding": "NOT_SATISFIED"}]

def op(name, action, value, **k):
    payload = {"by": value} if action == "raise_limit" else {"user": value}
    kind, item = ("access_code", "CODE-1") if action == "redeem" else ("admin_access", "PAYROLL")
    return make(application_id="access", operation_id=name, action=action, resource_type=kind, resource_id=item, payload=payload, **k)

def grant(n, u, **k): return op(n, "grant_admin", u, **k)
def remove(n, u, **k): return op(n, "revoke_admin", u, **k)
def more(n, by=5, **k): return op(n, "raise_limit", by, **k)
def snap(limit, *admins): return Snapshot(version=1, state={"limit": limit, "admins": list(admins)})
def judge(o, s, ahead=(), evidence=()):
    r = P.evaluate(o, s, list(ahead), [], list(evidence))
    return r.outcome, r.reason

@pytest.mark.parametrize("o,s,ahead,expected", [
    (grant("x", "a"), snap(2, "r"), [], ("PASS", "OK")),
    (grant("x", "r"), snap(2, "r"), [], ("FAIL", "ALREADY_ADMIN")),
    (grant("x", "a"), snap(1, "r"), [], ("FAIL", "LIMIT_REACHED")),
    (grant("x", "a"), snap(1, "r"), [more("m")], ("UNKNOWN", "BOUND_AMBIGUOUS")),       # only if the raise is approved
    (grant("x", "a"), snap(2, "r"), [grant("g", "b")], ("UNKNOWN", "BOUND_AMBIGUOUS")),
    (grant("x", "a"), snap(3, "r"), [grant("g", "b")], ("PASS", "OK")),
    (grant("x", "a"), snap(2, "r"), [grant("g", "b", declared_dependencies=[{"client_id": "z", "operation_id": "n"}])], ("UNKNOWN", "BOUND_AMBIGUOUS")),
    (remove("x", "r"), snap(3, "r"), [], ("FAIL", "LAST_ADMIN")),
    (remove("x", "a"), snap(3, "r"), [], ("FAIL", "NOT_ADMIN")),
    (remove("x", "a"), snap(3, "a", "r"), [], ("PASS", "OK")),
    (remove("x", "a"), snap(3, "a", "r"), [remove("y", "r")], ("UNKNOWN", "BOUND_AMBIGUOUS")),
    (more("x"), snap(2, "r"), [], ("UNKNOWN", "REVIEW_REQUIRED")),
    (grant("x", "a"), Snapshot(version=0, state={}), [], ("FAIL", "UNKNOWN_RESOURCE"))])
def test_decisions(o, s, ahead, expected): assert judge(o, s, ahead) == expected

def test_raising_the_limit_needs_a_second_person():
    assert judge(more("m"), snap(2, "r"), evidence=YES) == ("PASS", "OK")
    assert judge(more("m"), snap(2, "r"), evidence=NO) == ("FAIL", "REVIEW_DECLINED")

def test_one_time_code_decisions():
    s = lambda known, used: Snapshot(version=1, state={"known": known, "used": used})
    c = op("c", "redeem", "asha")
    assert judge(c, s(True, False)) == ("PASS", "OK")
    assert judge(c, s(True, True)) == ("FAIL", "CODE_ALREADY_USED")
    assert judge(c, s(False, False)) == ("FAIL", "UNKNOWN_CODE")
    assert judge(c, s(True, False), [op("d", "redeem", "ravi")])[0] == "UNKNOWN"
    assert P.can_reorder([op("d", "redeem", "ravi")], c, s(True, False)) == "UNSAFE"

@pytest.mark.parametrize("o,limits,expected", [
    (grant("x", "field-7"), {"users": "field-*"}, None), (grant("x", "ceo"), {"users": "field-*"}, "GRANT_LIMIT_EXCEEDED"),
    (remove("x", "root-admin"), {"users": "field-*"}, "GRANT_LIMIT_EXCEEDED"), (grant("x", "field-7"), {}, "GRANT_LIMIT_EXCEEDED"),
    (more("x", 2), {"max_raise": 2}, None), (more("x", 3), {"max_raise": 2}, "GRANT_LIMIT_EXCEEDED"), (more("x", 1), {}, "GRANT_LIMIT_EXCEEDED"),
    (more("x", 0), {"max_raise": 9}, "PAYLOAD_INVALID"), (more("x", 101), {"max_raise": 999}, "PAYLOAD_INVALID"),
    (grant("x", "Asha"), {"users": "*"}, "PAYLOAD_INVALID"), (grant("x", "a b"), {"users": "*"}, "PAYLOAD_INVALID"),
    (op("x", "delete_logs", "a"), {"users": "*"}, "UNAUTHORIZED_ACTION")])
def test_permissions(o, limits, expected): assert P.authorize(o, limits) == expected

def random_case(rng, most):
    users = [f"u{i}" for i in range(5)]
    admins = rng.sample(users, rng.randint(1, 4)); ops = []
    for i in range(rng.randint(1, most)):
        after_ = [{"client_id": "scanner-1", "operation_id": rng.choice(ops).operation_id}] if ops and rng.random() < .15 else []
        kind = rng.random()
        o = more(f"o{i}", rng.randint(1, 2), declared_dependencies=after_) if kind < .25 else \
            (grant if kind < .7 else remove)(f"o{i}", rng.choice(users), declared_dependencies=after_)
        ops.append(o)
    return snap(rng.randint(len(admins), 5), *admins), ops

def through_rejoinguard(s, ops, declined):
    """The same steps as engine/process.py, without the database."""
    now, waiting, done = (s.state["limit"], frozenset(s.state["admins"])), list(ops), set()
    dead, early = set(), 0
    for reviewed in (False, True):
        moved = True
        while moved:
            moved, ahead = False, []
            for o in list(waiting):
                here = Snapshot(version=1, state={"limit": now[0], "admins": sorted(now[1])})
                evidence = [] if not reviewed else NO if op_key(o) in declined else YES
                verdict = P.evaluate(o, here, ahead, [], evidence).outcome
                needs = {(d.client_id, d.operation_id) for d in o.declared_dependencies}
                if needs & dead: verdict = "FAIL"
                elif verdict == "PASS" and not needs <= done: verdict = "UNKNOWN"
                if verdict == "FAIL": waiting.remove(o); dead.add(op_key(o)); moved = True
                elif verdict == "PASS" and (not ahead or P.can_reorder(ahead, o, here) == "SAFE"):
                    now = after(*now, o); done.add(op_key(o)); waiting.remove(o); moved = True
                    break
                else: ahead.append(o)
        if not reviewed: early = len(ops) - len(waiting)
    assert not waiting
    return now, done, early

@pytest.mark.parametrize("exact", [access.EXACT, 0], ids=["exact", "long-queue rules"])
def test_same_final_result_as_strict_order(monkeypatch, exact):
    """The central claim, for a rule that is not a simple number."""
    monkeypatch.setattr(access, "EXACT", exact)
    rng, passed = random.Random(11), 0
    for _ in range(1500):
        s, ops = random_case(rng, 6)
        declined = {op_key(o) for o in ops if o.action == "raise_limit" and rng.random() < .4}
        start = (s.state["limit"], frozenset(s.state["admins"]))
        got = through_rejoinguard(s, ops, declined)
        assert got[:2] == play(start, ops, declined)
        assert 1 <= len(got[0][1]) <= got[0][0]
        passed += got[2] > next((i for i, o in enumerate(ops) if o.action == "raise_limit"), len(ops))
    assert passed > 50          # and it really does let work pass

def test_quick_rules_never_contradict_the_exact_ones(monkeypatch):
    rng = random.Random(5)
    for _ in range(1500):
        s, ops = random_case(rng, 6)
        *ahead, last = ops
        exact, safe = judge(last, s, ahead)[0], P.can_reorder(ahead, last, s)
        monkeypatch.setattr(access, "EXACT", -1)
        quick, quick_safe = judge(last, s, ahead)[0], P.can_reorder(ahead, last, s)
        monkeypatch.undo()
        assert quick in (exact, "UNKNOWN") and quick_safe in (safe, "UNSAFE")

@pytest.mark.parametrize("statement", [
    "INSERT INTO system_admins VALUES ('PAYROLL', 'a', 'x'), ('PAYROLL', 'b', 'x'), ('PAYROLL', 'c', 'x')",
    "DELETE FROM system_admins WHERE system_id = 'VPN'", "UPDATE systems SET admin_limit = 1 WHERE system_id = 'PAYROLL'",
    "UPDATE system_admins SET username = 'mallory'"])
def test_the_database_itself_refuses_to_break_the_rules(access_db, statement):
    with pytest.raises(DBAPIError):
        with access_db.begin() as c: c.execute(text(statement))

def test_every_change_raises_the_version(access_db):
    a = AccessAdapter(access_db); seen = [a.read_snapshot("admin_access", "PAYROLL").version]
    for s in ("INSERT INTO system_admins VALUES ('PAYROLL', 'a', 'x')", "DELETE FROM system_admins WHERE username = 'a'",
              "UPDATE systems SET admin_limit = 9 WHERE system_id = 'PAYROLL'"):
        with access_db.begin() as c: c.execute(text(s))
        seen.append(a.read_snapshot("admin_access", "PAYROLL").version)
    assert seen == [seen[0] + i for i in range(4)]

# ---- through the whole middleware

def test_valid_request_passes_a_held_one(site):
    """A stolen laptop asks for a higher limit. Other people's valid work goes on."""
    a, b = site.laptop("a"), site.laptop("b")
    held = a.do("raise_limit", 5); a.sync()
    good, gone = b.do("grant_admin", "field-new"), b.do("revoke_admin", "field-old"); b.sync()
    site.work()
    assert site.look(held) == ("QUARANTINED", "REVIEW_REQUIRED")
    assert site.look(good) == site.look(gone) == ("COMMITTED", "OK")
    assert site.system() == (4, ["field-new", "root-admin"])
    confirm(site.rg, site.reviewer, site.uid(held), False, "nobody asked for this"); site.work()
    assert site.look(held) == ("REJECTED", "REVIEW_DECLINED") and site.system()[0] == 4

def test_a_request_that_needs_the_raise_waits(site):
    a, b = site.laptop("a"), site.laptop("b")
    held = a.do("raise_limit", 1); a.sync()
    ops = [b.do("grant_admin", f"field-{i}") for i in range(3)]; b.sync(); site.work()
    assert [site.look(o)[0] for o in ops] == ["COMMITTED", "COMMITTED", "QUARANTINED"]
    confirm(site.rg, site.reviewer, site.uid(held), True, "asked by phone"); site.work()
    assert site.look(ops[2]) == ("COMMITTED", "OK") and site.system()[0] == 5

def test_two_laptops_use_the_same_code(site):
    a, b = site.laptop("a"), site.laptop("b")
    first, second = a.redeem("CODE-1001", "asha"), b.redeem("CODE-1001", "mallory")
    a.sync(); b.sync(); site.work()
    assert site.look(first) == ("COMMITTED", "OK") and site.look(second) == ("REJECTED", "CODE_ALREADY_USED")

def test_permissions_limit_a_stolen_laptop(site):
    a = site.laptop("a")
    ops = [a.do("revoke_admin", "root-admin"), a.do("grant_admin", "mallory"), a.do("raise_limit", 50)]
    a.sync(); site.work()
    assert {site.look(o) for o in ops} == {("REJECTED", "GRANT_LIMIT_EXCEEDED")}
    assert site.system() == (4, ["field-old", "root-admin"])
