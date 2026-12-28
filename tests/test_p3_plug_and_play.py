import pytest
import yaml
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import text
from rejoinguard import registry
from rejoinguard.adapters.booking import BookingAdapter
from rejoinguard.adapters.http_remote import HttpAdapter
from rejoinguard.adapters.http_server import create_adapter_app
from rejoinguard.adapters.manifest import Manifest, ManifestAdapter, ManifestPolicy, check_database, load_manifest
from rejoinguard.adapters.textile import TextileAdapter
from rejoinguard.bootstrap import checked, register_apps
from rejoinguard.contracts.signing import operation_digest
from rejoinguard.engine.locks import lock_engine
from rejoinguard.intake.admission import submit
from rejoinguard.intake.auth import find_principal
from rejoinguard.intake.enroll import enroll_client
from rejoinguard.worker import run_once
from sdk.python.offline_client import OfflineClient
from tests.conftest import URL
from tests.test_contracts import make

FILE, SECRET = "apps/pharmacy/manifest.yaml", "test-secret-123456"

def test_new_application_from_a_yaml_file(tmp_path, rg_db, pharmacy_db):
    """Two rules in one application, with no Python written for it."""
    m = load_manifest(FILE)
    registry.register("pharmacy", ManifestPolicy(m), ManifestAdapter(pharmacy_db, m))
    d = OfflineClient(tmp_path / "d.db", "t1", "pharmacy", "tablet")
    token = enroll_client(rg_db, "t1", "pharmacy", "tablet", d.public_key(), [
        ("dispense", "medicine_stock", "*", {}), ("restock", "medicine_stock", "*", {"max_restock": 500}),
        ("register", "locker", "*", {}), ("sale", "medicine_stock", "*", {})])
    me = find_principal(rg_db, token)
    for action, kind, item, payload in [
        ("dispense", "medicine_stock", "PARA-500", {"quantity": 30}),
        ("restock", "medicine_stock", "PARA-500", {"quantity": 201}),       # needs review
        ("dispense", "medicine_stock", "PARA-500", {"quantity": 20}),       # passes it safely
        ("register", "locker", "L-1", {"holder": "Asha"}),
        ("register", "locker", "L-1", {"holder": "Ravi"}),
        ("sale", "medicine_stock", "PARA-500", {"quantity": 1})]:           # another app's word
        d.record(action, kind, item, payload)
    d.sync(lambda bodies: [submit(rg_db, me, b) for b in bodies])
    run_once(rg_db, lock_engine(URL))
    with rg_db.connect() as c:
        got = c.execute(text("SELECT reason_code FROM operations ORDER BY sequence")).scalars().all()
    assert got == ["OK", "REVIEW_REQUIRED", "OK", "OK", "ALREADY_TAKEN", "UNAUTHORIZED_ACTION"]
    with pharmacy_db.connect() as c:
        assert c.execute(text("SELECT units FROM medicines")).scalar_one() == 50

def broken(change):
    data = yaml.safe_load(open(FILE, encoding="utf-8"))
    change(data["resources"]["medicine_stock"])
    return data

@pytest.mark.parametrize("change", [
    lambda r: r.update(table='medicines"; DROP TABLE medicines; --'),
    lambda r: r.update(policy="magic"), lambda r: r.update(typo=1), lambda r: r.pop("version"),
    lambda r: r.update(version="units"), lambda r: r.update(increase="dispense")])
def test_bad_manifests_are_refused(change):
    with pytest.raises(ValidationError):
        Manifest.model_validate(broken(change))

@pytest.mark.parametrize("change,message", [
    (lambda r: r.update(value="unitz"), "medicines.unitz does not exist"),
    (lambda r: r.update(value="name"), "medicines.name must be integer"),
    (lambda r: r.update(key="name"), "must be a primary key or unique")])
def test_manifest_must_match_the_database(pharmacy_db, change, message):
    adapter = ManifestAdapter(pharmacy_db, Manifest.model_validate(broken(change)))
    with pytest.raises(ValueError, match=message):
        adapter.read_snapshot("medicine_stock", "PARA-500")

def test_receipts_table_is_required(pharmacy_db):
    with pharmacy_db.begin() as c: c.execute(text("DROP TABLE applied_operations"))
    with pytest.raises(ValueError, match="applied_operations"):
        ManifestAdapter(pharmacy_db, load_manifest(FILE)).read_snapshot("medicine_stock", "PARA-500")

def test_change_by_another_program_raises_the_version(textile_db):
    a = TextileAdapter(textile_db)
    with textile_db.begin() as c:
        c.execute(text("UPDATE stock SET quantity = 90 WHERE sku = 'SKU-A'"))   # forgets the version
    op = make()
    assert a.check_and_apply(op, operation_digest(op), 1).outcome == "CONFLICT"

class Down:
    def post(self, *a, **k): raise OSError("no connection")

def remote(service, secret=SECRET, certified=lambda build: True):
    return HttpAdapter("https://app", secret, certified, http=service)

def test_remote_service_problems(booking_db):
    service = TestClient(create_adapter_app(BookingAdapter(booking_db), SECRET))
    op = make(action="register", resource_id="R", payload={"holder": "x"})
    stranger = remote(service, "wrong-secret-000000")
    with pytest.raises(ConnectionError): stranger.read_snapshot("booking", "R")
    assert stranger.check_and_apply(op, operation_digest(op), 0).outcome == "RETRYABLE_ERROR"
    assert remote(service).check_and_apply(op, "bad digest", 0).outcome == "RETRYABLE_ERROR"
    assert remote(Down()).cancel(op, operation_digest(op)).outcome == "RETRYABLE_ERROR"
    with booking_db.connect() as c:
        assert c.execute(text("SELECT count(*) FROM bookings")).scalar_one() == 0
    with pytest.raises(ValueError): create_adapter_app(None, "short")

def test_a_later_change_of_the_tables_is_noticed(pharmacy_db, monkeypatch):
    adapter = ManifestAdapter(pharmacy_db, load_manifest(FILE))
    adapter.read_snapshot("medicine_stock", "PARA-500")
    with pharmacy_db.begin() as c: c.execute(text("ALTER TABLE medicines DROP CONSTRAINT medicines_pkey"))
    monkeypatch.setattr("rejoinguard.adapters.manifest.CHECK_EVERY", -1)
    with pytest.raises(ValueError, match="primary key"): adapter.read_snapshot("medicine_stock", "PARA-500")

# ---- is the application really ready? Each of these was accepted before, and then commits failed for ever

R, IDS = "applied_operations", "tenant_id, client_id, operation_id"

def check(db): ManifestAdapter(db, load_manifest(FILE)).check()
def change_tables(db, sql):
    with db.begin() as c: c.exec_driver_sql(sql)

@pytest.mark.parametrize("sql,message", [
    (f"ALTER TABLE {R} DROP COLUMN payload_hash", "payload_hash"),
    (f"ALTER TABLE {R} DROP COLUMN outcome", "outcome"),
    (f"ALTER TABLE {R} ALTER operation_digest TYPE varchar(20)", "too long"),
    (f"ALTER TABLE {R} ALTER tenant_id TYPE varchar(100)", "too long"),
    (f"ALTER TABLE {R} ALTER operation_digest TYPE char(80)", "does not come back"),
    (f"ALTER TABLE {R} ALTER committed_version TYPE text", "does not come back"),
    (f"ALTER TABLE {R} ALTER committed_version TYPE integer", "out of range"),
    (f"ALTER TABLE {R} ALTER committed_version SET NOT NULL", "committed_version"),
    (f"ALTER TABLE {R} ADD branch text NOT NULL", "branch"),
    (f"ALTER TABLE {R} DROP CONSTRAINT {R}_outcome_check; ALTER TABLE {R} ADD CHECK (outcome = 'COMMITTED')", "check constraint"),
    (f"ALTER TABLE {R} ADD UNIQUE (operation_id)", "two devices"),
    (f"ALTER TABLE {R} ADD UNIQUE (client_id, operation_id)", "two devices"),
    (f"ALTER TABLE {R} DROP CONSTRAINT {R}_pkey", "no primary key"),
    (f"ALTER TABLE {R} DROP CONSTRAINT {R}_pkey; ALTER TABLE {R} ADD PRIMARY KEY ({IDS}) DEFERRABLE", "no primary key"),
    (f"ALTER TABLE {R} DROP CONSTRAINT {R}_pkey; CREATE UNIQUE INDEX ON {R} ({IDS}, lower(outcome))", "no primary key"),
    (f"ALTER TABLE {R} DROP CONSTRAINT {R}_pkey; CREATE UNIQUE INDEX ON {R} ({IDS}) WHERE outcome = 'COMMITTED'", "no primary key"),
    ("ALTER TABLE medicines ALTER units DROP NOT NULL", "units must be NOT NULL"),
    ("ALTER TABLE medicines ALTER code TYPE char(20)", "code must be text"),
    ("ALTER TABLE locker_claims ADD floor int NOT NULL", "locker_claims.floor must be filled"),
    ("ALTER TABLE locker_claims ALTER taken_by TYPE int USING 1", "taken_by must be text")])
def test_unready_tables_are_refused(pharmacy_db, sql, message):
    change_tables(pharmacy_db, sql)
    with pytest.raises(ValueError, match=message): check(pharmacy_db)

def test_all_problems_are_reported_together(pharmacy_db):
    change_tables(pharmacy_db, f"ALTER TABLE {R} DROP COLUMN payload_hash; ALTER TABLE medicines DROP COLUMN units")
    with pytest.raises(ValueError, match="units does not exist.*payload_hash.*Copy the table"): check(pharmacy_db)

@pytest.mark.parametrize("sql", [
    f"ALTER TABLE {R} ADD note text", f"ALTER TABLE {R} ADD number bigint GENERATED ALWAYS AS IDENTITY",
    f"ALTER TABLE {R} ALTER operation_digest TYPE varchar(64)", f"CREATE UNIQUE INDEX ON {R} (operation_digest, {IDS})",
    f"ALTER TABLE {R} DROP CONSTRAINT {R}_pkey; CREATE UNIQUE INDEX ON {R} ({IDS}) INCLUDE (outcome)",
    "ALTER TABLE locker_claims ADD since timestamptz NOT NULL DEFAULT now()", "ALTER TABLE medicines ALTER units TYPE integer",
    "CREATE DOMAIN amount AS bigint; ALTER TABLE medicines ALTER units TYPE amount"])
def test_harmless_differences_are_accepted(pharmacy_db, sql):
    change_tables(pharmacy_db, sql); check(pharmacy_db)

@pytest.mark.parametrize("right,table,message", [("INSERT", R, "permission denied"), ("SELECT", R, "permission denied"),
    ("UPDATE", "medicines", "units: this database user has no UPDATE"), ("SELECT", "medicines", "code: this database user has no SELECT"),
    ("INSERT", "locker_claims", "taken_by: this database user has no INSERT")])
def test_missing_permissions_are_found(pharmacy_db, right, table, message):
    """The same rights as in deploy/init.sql are enough, and each of them is needed."""
    user = "test_pharmacy_user"
    rights = f"GRANT SELECT, UPDATE ON medicines TO {user}; GRANT SELECT, INSERT ON locker_claims, {R} TO {user}"
    change_tables(pharmacy_db, f"DO $$ BEGIN CREATE ROLE {user}; EXCEPTION WHEN duplicate_object THEN NULL; END $$;"
                               f" GRANT USAGE ON SCHEMA test_pharmacy TO {user}; {rights}")
    def as_user():
        with pharmacy_db.connect() as c:
            c.execute(text(f"SET LOCAL ROLE {user}"))
            check_database(c, load_manifest(FILE))
    as_user()
    change_tables(pharmacy_db, f"REVOKE {right} ON {table} FROM {user}")
    with pytest.raises(ValueError, match=message): as_user()

def test_the_trial_leaves_nothing_behind(pharmacy_db):
    op = make(application_id="pharmacy", action="dispense", resource_type="medicine_stock", resource_id="PARA-500", payload={"quantity": 1})
    adapter = ManifestAdapter(pharmacy_db, load_manifest(FILE))
    assert adapter.check_and_apply(op, operation_digest(op), 1).outcome == "COMMITTED"      # the check runs inside this commit
    with pharmacy_db.connect() as c:
        assert c.execute(text(f"SELECT client_id FROM {R}")).scalars().all() == [op.client_id]

def test_the_worker_says_at_the_start_who_is_ready(pharmacy_db, caplog):
    caplog.set_level("INFO")
    checked(ManifestAdapter(pharmacy_db, load_manifest(FILE)))
    change_tables(pharmacy_db, f"DROP TABLE {R}")
    adapter = checked(ManifestAdapter(pharmacy_db, load_manifest(FILE)))        # does not stop the worker
    assert "pharmacy is ready" in caplog.messages[0]
    assert "pharmacy is NOT READY" in caplog.messages[1] and "applied_operations" in caplog.messages[1]
    with pytest.raises(ValueError): adapter.read_snapshot("medicine_stock", "PARA-500")

def test_two_applications_with_one_name(tmp_path, monkeypatch):
    for folder in ("one", "two"):
        (tmp_path / folder).mkdir()
        (tmp_path / folder / "manifest.yaml").write_text(open(FILE, encoding="utf-8").read(), encoding="utf-8")
    monkeypatch.setattr(registry, "_apps", {})
    with pytest.raises(ValueError, match="two applications are called pharmacy"): register_apps(str(tmp_path), decide_only=True)
