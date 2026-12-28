"""Every adapter must pass this file before it may be registered."""
from concurrent.futures import ThreadPoolExecutor
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from rejoinguard.adapters.access import AccessAdapter
from rejoinguard.adapters.booking import BookingAdapter
from rejoinguard.adapters.http_remote import HttpAdapter
from rejoinguard.adapters.http_server import create_adapter_app
from rejoinguard.adapters.manifest import ManifestAdapter, load_manifest
from rejoinguard.adapters.textile import TextileAdapter
from rejoinguard.contracts.signing import operation_digest
from tests.test_contracts import make

SECRET = "test-secret-123456"

KINDS = ["access-admin", "access-code", "textile", "booking", "booking-http", "manifest-counter", "manifest-unique"]

@pytest.fixture(params=KINDS)
def app(request):
    """Gives (database, adapter, make a valid operation, break the rule in the database)."""
    kind = request.param
    db = request.getfixturevalue({"a": "access_db", "t": "textile_db", "b": "booking_db", "m": "pharmacy_db"}[kind[0]])
    fields = {"access-admin": dict(application_id="access", action="grant_admin",
                resource_type="admin_access", resource_id="PAYROLL", payload={"user": "field-a"}),
              "access-code": dict(application_id="access", action="redeem",
                resource_type="access_code", resource_id="CODE-1001", payload={"user": "field-a"}),
              "textile": {}, "manifest-counter": dict(application_id="pharmacy", action="dispense",
                resource_type="medicine_stock", resource_id="PARA-500"),
              "manifest-unique": dict(application_id="pharmacy", action="register",
                resource_type="locker", resource_id="L-1", payload={"holder": "x"})}.get(kind)
    if fields is None:
        fields = dict(application_id="booking", action="register", resource_type="booking",
                      resource_id="ROOM-1", payload={"holder": "x"})
    adapter = {"a": AccessAdapter, "t": TextileAdapter, "b": BookingAdapter,
               "m": lambda d: ManifestAdapter(d, load_manifest("apps/pharmacy/manifest.yaml"))}[kind[0]](db)
    if kind == "booking-http":
        adapter = HttpAdapter("https://app", SECRET, lambda build: True,
                              http=TestClient(create_adapter_app(adapter, SECRET)))
    spoil = {"access-admin": "INSERT INTO system_admins VALUES ('PAYROLL', 'x', 'y'), ('PAYROLL', 'z', 'y')",
             "access-code": "UPDATE access_codes SET used_by = 'x', used_at = now()",
             "textile": "UPDATE stock SET quantity = 0", "manifest-counter": "UPDATE medicines SET units = 0",
             "manifest-unique": "INSERT INTO locker_claims VALUES ('L-1', 'someone')"
             }.get(kind, "INSERT INTO bookings VALUES ('ROOM-1', 'someone')")
    return db, adapter, lambda name, **k: make(operation_id=name, **fields, **k), spoil

def send(adapter, op, version=None):
    if version is None:
        version = look(adapter, op).version
    return adapter.check_and_apply(op, operation_digest(op), version).outcome

def look(adapter, op): return adapter.read_snapshot(op.resource_type, op.resource_id)

def receipts(db):
    with db.connect() as c:
        return c.execute(text("SELECT count(*) FROM applied_operations")).scalar_one()

def test_commits_once_and_raises_the_version(app):
    db, a, new, _ = app
    op = new("x"); before = look(a, op)
    assert send(a, op, before.version) == "COMMITTED"
    assert send(a, op, before.version) == "ALREADY_COMMITTED"
    assert look(a, op).version == before.version + 1
    assert receipts(db) == 1

def test_same_id_with_other_content(app):
    _, a, new, _ = app
    send(a, new("x"))
    other = new("x", key_id="k2")
    assert send(a, other) == "IDEMPOTENCY_CONFLICT"

@pytest.mark.parametrize("version,extra,expected", [
    (99, {}, "CONFLICT"), (None, {"client_precondition_version": 99}, "PRECONDITION_FAILED")])
def test_wrong_versions_change_nothing(app, version, extra, expected):
    db, a, new, _ = app
    op = new("x", **extra); before = look(a, op)
    assert send(a, op, version) == expected
    assert look(a, op) == before and receipts(db) == 0

def test_broken_rule_changes_nothing(app):
    db, a, new, spoil = app
    with db.begin() as c: c.execute(text(spoil))
    op = new("x"); before = look(a, op)
    assert send(a, op) == "INVALID"
    assert look(a, op) == before and receipts(db) == 0

def test_no_receipt_means_no_effect(app):
    db, a, new, _ = app
    op = new("x"); before = look(a, op)
    with db.begin() as c:       # make writing the receipt fail
        c.execute(text("ALTER TABLE applied_operations ADD CHECK (outcome = 'CANCELLED')"))
    assert send(a, op) == "RETRYABLE_ERROR"
    assert look(a, op) == before

def test_cancelled_operation_can_never_commit(app):
    db, a, new, _ = app
    op = new("x"); before = look(a, op)
    assert a.cancel(op, operation_digest(op)).outcome == "CANCELLED"
    assert send(a, op) == "CANCELLED"
    assert look(a, op) == before

def test_cannot_cancel_after_commit(app):
    _, a, new, _ = app
    op = new("x"); send(a, op)
    assert a.cancel(op, operation_digest(op)).outcome == "ALREADY_COMMITTED"

def test_eight_at_once_apply_one(app):
    db, a, new, _ = app
    ops = [new("same")] * 4 + [new(f"o{i}") for i in range(4)]
    version = look(a, ops[0]).version
    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(lambda o: send(a, o, version), ops))
    assert results.count("COMMITTED") == 1
    assert receipts(db) == 1

def test_cancel_racing_with_commit_has_one_winner(app):
    db, a, new, _ = app
    op = new("x"); version = look(a, op).version
    with ThreadPoolExecutor(2) as pool:
        commit = pool.submit(send, a, op, version)
        cancel = pool.submit(a.cancel, op, operation_digest(op))
        commit, cancel = commit.result(), cancel.result().outcome
    changed = look(a, op).version == version + 1
    assert (cancel == "ALREADY_COMMITTED") == changed
    assert changed == (commit == "COMMITTED")
