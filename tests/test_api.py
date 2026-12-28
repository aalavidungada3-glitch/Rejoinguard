import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from rejoinguard import registry
from rejoinguard.api import main
from rejoinguard.intake.enroll import add_staff, enroll_client
from rejoinguard.policies.counter import StockPolicy
from sdk.python.offline_client import OfflineClient
from tests.fakes import FakeAdapter

@pytest.fixture
def site(tmp_path, rg_db, monkeypatch):
    registry.register("textile-wms", StockPolicy(), FakeAdapter())
    monkeypatch.setattr(main, "get_db", lambda: rg_db)
    def join(tenant, name):
        d = OfflineClient(tmp_path / f"{tenant}{name}.db", tenant, "textile-wms", name)
        token = enroll_client(rg_db, tenant, "textile-wms", name, d.public_key(),
                              [("sale", "sku_stock", "*", {})])
        return d, {"Authorization": f"Bearer {token}"}
    return TestClient(main.app), join, rg_db

SYNC, OPS = "/api/v1/operations/sync", "/api/v1/operations"

def test_sync_and_status(site):
    http, join, _ = site
    d, me = join("t1", "a")
    d.record("sale", "sku_stock", "SKU-A", {"quantity": 5})
    r = http.post(SYNC, json={"operations": d.unsent()}, headers=me)
    assert r.status_code == 200
    result = r.json()["results"][0]
    assert result["status"] == "VALIDATED"
    assert http.get(f"{OPS}/{result['operation_uid']}", headers=me).json()["status"] == "VALIDATED"
    assert http.get("/api/v1/checkpoints/current", headers=me).json()["last_verified_seq"] == 1

def test_other_tenants_and_missing_ids_look_the_same(site):
    http, join, _ = site
    d, me = join("t1", "a")
    d.record("sale", "sku_stock", "SKU-A", {"quantity": 5})
    uid = http.post(SYNC, json={"operations": d.unsent()}, headers=me).json()["results"][0]["operation_uid"]
    for tenant, name in (("t2", "b"), ("t1", "b")):
        _, other = join(tenant, name)
        hidden = http.get(f"{OPS}/{uid}", headers=other)
        missing = http.get(f"{OPS}/00000000-0000-0000-0000-000000000000", headers=other)
        assert hidden.status_code == missing.status_code == 404
        assert hidden.json() == missing.json()

def test_login_and_roles(site):
    http, _, db = site
    body = {"operations": ["{}"]}
    assert http.post(SYNC, json=body).status_code == 401
    assert http.post(SYNC, json=body, headers={"Authorization": "Bearer no"}).status_code == 401
    staff = {"Authorization": f"Bearer {add_staff(db, 't1', 'REVIEWER')}"}
    assert http.post(SYNC, json=body, headers=staff).status_code == 403

def bearer(db, role, tenant="t1"):
    return {"Authorization": f"Bearer {add_staff(db, tenant, role)}"}

def test_admin_adds_a_device_and_opens_an_epoch(site, tmp_path):
    http, _, db = site
    admin, d = bearer(db, "ADMIN"), OfflineClient(tmp_path / "new.db", "t1", "textile-wms", "new")
    body = {"application_id": "textile-wms", "client_id": "new", "public_key": d.public_key().hex(),
            "grants": [{"action": "sale", "resource_type": "sku_stock", "resource_scope": "*"}]}
    assert http.post("/api/v1/admin/clients", json=body, headers=bearer(db, "REVIEWER")).status_code == 403
    r = http.post("/api/v1/admin/clients", json=body, headers=admin)
    me = {"Authorization": f"Bearer {r.json()['token']}"}
    assert http.post("/api/v1/admin/clients", json=body, headers=admin).status_code == 409
    d.record("sale", "sku_stock", "SKU-A", {"quantity": 5})
    assert http.post(SYNC, json={"operations": d.unsent()}, headers=me).json()["results"][0]["stored"]
    assert http.post("/api/v1/admin/clients/new/grants", json=[], headers=admin).status_code == 200
    d.record("sale", "sku_stock", "SKU-A", {"quantity": 5})
    denied = http.post(SYNC, json={"operations": d.unsent()[1:]}, headers=me).json()["results"][0]
    assert denied["reason"] == "UNAUTHORIZED_ACTION"
    epoch = "/api/v1/admin/clients/new/epoch"
    assert http.post(epoch, json={"reason": "x"}, headers=bearer(db, "ADMIN", "t2")).status_code == 404
    assert http.post(epoch, json={"reason": "x"}, headers=admin).json() == {"epoch": 2}
    assert http.get("/api/v1/checkpoints/current", headers=me).json()["epoch"] == 2
    assert http.post("/api/v1/admin/clients/new/keys/k1/revoke", json=None, headers=admin).status_code == 200

def test_reviewer_endpoints(site):
    http, join, db = site
    d, me = join("t1", "a")
    d.record("sale", "sku_stock", "SKU-A", {"quantity": 5})
    uid = http.post(SYNC, json={"operations": d.unsent()}, headers=me).json()["results"][0]["operation_uid"]
    assert http.get("/api/v1/quarantine", headers=me).status_code == 403
    staff, body = bearer(db, "REVIEWER"), {"kind": "CLOSURE", "justification": "test"}
    assert http.get("/api/v1/quarantine", headers=staff).json() == {"operations": []}
    assert http.post(f"/api/v1/review/{uid}", json=body, headers=me).status_code == 403
    assert http.post(f"/api/v1/review/{uid}", json=body, headers=bearer(db, "REVIEWER", "t2")).status_code == 404
    approve = {"kind": "CONFIRMATION", "satisfied": True, "justification": "test"}
    assert http.post(f"/api/v1/review/{uid}", json=approve, headers=staff).status_code == 409
    assert http.post(f"/api/v1/review/{uid}", json=body, headers=staff).status_code == 200

def log(db):
    with db.connect() as c:
        return [tuple(r.values()) for r in c.execute(text(
            "SELECT action, outcome FROM audit_logs ORDER BY id")).mappings().all()]

def test_client_login_can_be_replaced_and_stopped(site):
    http, join, db = site
    _, me = join("t1", "a")
    admin, url, check = bearer(db, "ADMIN"), "/api/v1/admin/clients/a", "/api/v1/checkpoints/current"
    new = {"Authorization": "Bearer " + http.post(url + "/token", json=None, headers=admin).json()["token"]}
    assert [http.get(check, headers=h).status_code for h in (me, new)] == [401, 200]
    assert http.post(url + "/status", json={"status": "DISABLED"}, headers=admin).status_code == 200
    assert http.get(check, headers=new).status_code == 401
    http.post(url + "/status", json={"status": "ACTIVE"}, headers=admin)
    assert http.get(check, headers=new).status_code == 200
    assert http.post("/api/v1/admin/clients/nobody/token", json=None, headers=admin).status_code == 404
    assert ("SET_CLIENT_STATUS", "DISABLED") in log(db) and ("REPLACE_TOKEN", "done") in log(db)

def test_staff_login_expires(site):
    http, _, db = site
    old = {"Authorization": f"Bearer {add_staff(db, 't1', 'REVIEWER', hours=-1)}"}
    good = {"Authorization": f"Bearer {add_staff(db, 't1', 'REVIEWER', hours=1)}"}
    assert [http.get("/api/v1/quarantine", headers=h).status_code for h in (old, good)] == [401, 200]

def test_suspicious_requests_are_logged(site):
    http, join, db = site
    d, me = join("t1", "a")
    d.record("sale", "sku_stock", "SKU-A", {"quantity": 5})
    broken = d.unsent()[0].replace('"quantity":5', '"quantity":6')
    http.post(SYNC, json={"operations": [broken]}, headers=me)
    http.get(f"{OPS}/00000000-0000-0000-0000-000000000000", headers=me)
    http.get("/api/v1/quarantine", headers=me)
    assert log(db)[-3:] == [("SUBMIT", "SIG_INVALID"), ("ACCESS", "404"), ("ACCESS", "403")]

def test_unknown_payload_version_is_denied_not_guessed(site):
    http, join, _ = site
    d, me = join("t1", "a")
    import sdk.python.offline_client as client
    real = client.Envelope
    client.Envelope = lambda **k: real(**k | {"payload_schema_version": 2})
    try: d.record("sale", "sku_stock", "SKU-A", {"quantity": 5})
    finally: client.Envelope = real
    r = http.post(SYNC, json={"operations": d.unsent()}, headers=me).json()["results"][0]
    assert (r["status"], r["reason"]) == ("REJECTED", "SCHEMA_UNSUPPORTED")

def test_ready(site, monkeypatch):
    http, _, _ = site
    assert http.get("/api/v1/ready").status_code == 200
    monkeypatch.setattr(main, "get_db", lambda: None)
    assert http.get("/api/v1/ready").status_code == 503

def test_contain_a_stolen_device_and_read_the_log(site):
    http, join, db = site
    d, me = join("t1", "a")
    d.record("sale", "sku_stock", "SKU-A", {"quantity": 5}); d.record("receipt", "sku_stock", "SKU-A", {"quantity": 5})
    http.post(SYNC, json={"operations": d.unsent()}, headers=me)
    url, admin, reviewer = "/api/v1/admin/clients/a/contain", bearer(db, "ADMIN"), bearer(db, "REVIEWER")
    assert http.post(url, json={}, headers=me).status_code == http.post(url, json={}, headers=reviewer).status_code == 403
    assert http.post(url, json={}, headers=bearer(db, "ADMIN", "t2")).status_code == 404
    assert http.post(url, json={}, headers=admin).json() == {"contained": True, "unfinished_operations": 1}
    assert http.post(SYNC, json={"operations": d.unsent()}, headers=me).status_code == 401
    assert http.get("/api/v1/admin/audit", headers=reviewer).status_code == 403
    events = [(e["actor"], e["action"], e["target"]) for e in http.get("/api/v1/admin/audit", headers=admin).json()["events"]]
    assert ("ADMIN", "CONTAIN_DEVICE", "a") in events and any(e[:2] == ("a", "DENIED") for e in events)
    other = http.get("/api/v1/admin/audit", headers=bearer(db, "ADMIN", "t2")).json()["events"]
    assert not any(e["target"] == "a" for e in other)

@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
def test_the_list_of_endpoints_is_not_public(site, path):
    assert site[0].get(path).status_code == 404
