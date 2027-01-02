"""Stage 4 of the ML plan, modules 4.2 and 4.3: the signals from SQL, and the table of the scores."""
import json
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from eval.risk.features import table
from eval.risk.generate import generate
from rejoinguard.contracts.envelope import Envelope
from rejoinguard.intake.placement import resource_key
from rejoinguard.risk.features import signals

T = "t1"

def envelope(device, action, item, subject, n):
    return Envelope(protocol_version="1", payload_schema_version=1, tenant_id=T, application_id="access", client_id=device, operation_id=f"op{n}",
                    epoch=1, sequence=n, action=action, resource_type="admin_access", resource_id=item, previous_operation_hash="",
                    payload={"by": 2} if subject is None else {"user": subject}, key_id="k", signature="s")

def devices(c, names):
    c.execute(text("INSERT INTO applications VALUES (:t, 'access', 'access') ON CONFLICT DO NOTHING"), {"t": T})
    c.execute(text("INSERT INTO clients (tenant_id, client_id, application_id) VALUES (:t, :c, 'access')"), [{"t": T, "c": n} for n in names])

def insert(c, rows):
    """rows: (number, device, action, item, subject, status, at, decided_at). Straight into the table, without signatures."""
    c.execute(text("""
        INSERT INTO operations (tenant_id, application_id, client_id, operation_id, epoch, sequence, envelope, operation_digest, payload_hash,
          prev_hash, resource_key, resource_queue_index, status, chain_verified_at, updated_at)
        VALUES (:t, 'access', :c, :o, 1, :n, CAST(:e AS jsonb), '', '', '', :k, :n, :s, :at, :done)"""),
        [{"t": T, "c": d, "o": f"op{n}", "n": n, "e": (env := envelope(d, a, i, u, n)).model_dump_json(), "k": resource_key(env),
          "s": s, "at": at, "done": done or at} for n, d, a, i, u, s, at, done in rows])

def ask(c, device, action, item, subject, now=None):
    env = envelope(device, action, item, subject, 999_999)
    return signals(c, env, resource_key(env), "user", now)

def test_the_same_eight_numbers_as_in_the_experiments(rg_db):
    """A whole data set goes into the tables in the order of time. Now and then, both versions are asked."""
    data = generate(3)
    events, expected = data.events, table(data.events)
    special = [i for i, r in enumerate(expected) if r and (r.undoes_other or r.new_item or events[i].is_attack or events[i].subject is None)]
    chosen = sorted({*range(0, len(events), 15), *special[::3]})
    compared, done, late = 0, 0, []
    with rg_db.begin() as c:
        devices(c, data.devices)
        for i in chosen:
            now, rows = events[i].at, []
            for n in range(done, i):
                e = events[n]
                known = e.status == "COMMITTED" and e.decided_at <= now
                if e.status == "COMMITTED" and not known: late.append(n)
                rows.append((n + 1, e.device, e.action, e.item, e.subject, e.status if known or e.status == "REJECTED" else "QUARANTINED", e.at, e.decided_at))
            if rows: insert(c, rows)
            for n in [n for n in late if events[n].decided_at <= now]:
                late.remove(n)
                c.execute(text("UPDATE operations SET status = 'COMMITTED', updated_at = :d WHERE resource_queue_index = :n"), {"d": events[n].decided_at, "n": n + 1})
            done = i
            e = events[i]
            found = ask(c, e.device, e.action, e.item, e.subject, now)
            assert found == (expected[i] and pytest.approx(tuple(expected[i]))), e
            compared += found is not None
    assert compared > 150 and any(expected[i] and expected[i].undoes_other for i in chosen)

def history(c, names, n=20):
    """Each device has n committed requests on another system, one a day."""
    now = datetime.now(timezone.utc)
    devices(c, names)
    insert(c, [(100 * k + i + 1, d, "grant_admin", f"OLD-{d}", f"field-{d}{i}", "COMMITTED", now - timedelta(days=i + 1), None)
               for k, d in enumerate(names) for i in range(n)])

def test_signals_are_read_after_the_lock(rg_db):
    """Six devices at the same moment. Each one sees all requests that got the lock before it: 0, 1, 2, 3, 4 and 5."""
    names = [f"d{i}" for i in range(6)]
    with rg_db.begin() as c:
        history(c, names)
        c.execute(text("INSERT INTO resource_queues (resource_key) VALUES ('t1/access/admin_access/S')"))
    start = threading.Barrier(6)
    def one(i):
        start.wait()
        with rg_db.begin() as c:
            c.execute(text("SELECT 1 FROM resource_queues WHERE resource_key = 't1/access/admin_access/S' FOR UPDATE"))
            at = c.execute(text("SELECT clock_timestamp()")).scalar_one()
            s = ask(c, names[i], "grant_admin", "S", f"field-x{i}", at)
            insert(c, [(5000 + i, names[i], "grant_admin", "S", f"field-x{i}", "VALIDATED", at, None)])
            return round(1 / s.share_today) - 1
    with ThreadPoolExecutor(6) as pool:
        assert sorted(pool.map(one, range(6))) == [0, 1, 2, 3, 4, 5]

def test_only_numbers_and_no_names(rg_db):
    with rg_db.begin() as c:
        history(c, ["a"])
        found = ask(c, "a", "grant_admin", "S", "field-secret")
        empty = ask(c, "a", "raise_limit", "S", None)
    assert all(type(v) in (int, float) for v in found) and found.new_name == 1
    assert (empty.new_name, empty.undoes_other) == (None, None)
    assert "secret" not in json.dumps(found._asdict())

def test_too_little_history_and_other_tenants(rg_db):
    with rg_db.begin() as c:
        history(c, ["a"], n=19)
        assert ask(c, "a", "grant_admin", "S", "field-x") is None
        insert(c, [(50, "a", "grant_admin", "S", "field-x", "COMMITTED", datetime.now(timezone.utc) - timedelta(hours=1), None)])
        mine = ask(c, "a", "grant_admin", "S", "field-x")
        assert (mine.same_today, mine.new_item, mine.new_name) == (1, 0, 0)
        c.execute(text("INSERT INTO applications VALUES ('t2', 'access', 'x')"))
        c.execute(text("INSERT INTO clients (tenant_id, client_id, application_id) VALUES ('t2', 'a', 'access')"))
        other = envelope("a", "grant_admin", "S", "field-x", 1).model_copy(update={"tenant_id": "t2"})
        assert signals(c, other, resource_key(other), "user") is None       # the same device name in another company

def test_a_strange_name_is_only_text(rg_db):
    with rg_db.begin() as c:
        history(c, ["a"])
        assert ask(c, "a", "grant_admin", "S", "x\"}' OR true --").new_name == 1

# ---- the table

def save(c, uid, **change):
    row = {"u": uid, "m": "abc", "s": 0.7, "th": 0.6, "h": True, "f": "{}"} | change
    c.execute(text("INSERT INTO risk_scores (operation_uid, model_id, score, threshold, held, features) VALUES (:u, :m, :s, :th, :h, CAST(:f AS jsonb))"), row)

def test_a_score_is_saved_once_and_never_changed(rg_db):
    with rg_db.begin() as c:
        history(c, ["a"], n=3)
        a, b, d = c.execute(text("SELECT operation_uid FROM operations")).scalars().all()
        save(c, a)
        save(c, b, s=None, h=False)
    def fails(statement, match):
        with pytest.raises(DBAPIError, match=match):
            with rg_db.begin() as c: statement(c)
    fails(lambda c: c.execute(text("UPDATE risk_scores SET held = false")), "risk_scores can only be added to")
    fails(lambda c: c.execute(text("DELETE FROM risk_scores")), "risk_scores can only be added to")
    fails(lambda c: save(c, a), "duplicate key")
    fails(lambda c: save(c, d, s=None), "check constraint")         # held, but without a score
    fails(lambda c: save(c, str(uuid.uuid4())), "foreign key")
