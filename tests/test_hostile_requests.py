"""Unusual input must get a clear answer. It must never crash the server or stop other devices."""
import json
import pytest
from fastapi.testclient import TestClient
from rejoinguard import registry
from rejoinguard.intake import admission
from rejoinguard.policies.access import AccessPolicy
from sdk.python.offline_client import OfflineClient
from tests.test_api import SYNC, bearer, site as server
from tests.world import Device

KEY, CLIENTS = "0" * 64, "/api/v1/admin/clients"
GRANT = {"action": "sale", "resource_type": "sku_stock", "resource_scope": "*"}

@pytest.fixture
def http(server):
    client, _, db = server
    registry.register("access", AccessPolicy(), None)
    return TestClient(client.app, raise_server_exceptions=False), bearer(db, "ADMIN"), bearer(db, "REVIEWER"), db

@pytest.mark.parametrize("change", [{"application_id": "\0"}, {"grants": [GRANT | {"action": "a\0"}]}, {"grants": [GRANT | {"resource_type": "\0"}]},
    {"grants": [GRANT | {"resource_scope": "\0"}]}, {"grants": [GRANT | {"limits": {"users": "a\0b"}}]}, {"grants": [GRANT | {"limits": {"x": [{"\0": 1}]}}]},
    {"client_id": "\0"}, {"client_id": "ok\n"}, {"application_id": "no-such-application"}])
def test_a_new_device_with_unusable_fields(http, change):
    web, admin, _, _ = http
    body = {"application_id": "access", "client_id": "new", "public_key": KEY, "grants": []} | change
    assert web.post(CLIENTS, json=body, headers=admin).status_code == 422

@pytest.mark.parametrize("path,body", [("a%00/contain", {}), ("a%00/token", {}), ("a%00/keys/k1/revoke", {}), ("a/keys/%00/revoke", {}),
    ("a%00/status", {"status": "ACTIVE"}), ("a%00/grants", []), ("a%00/epoch", {"reason": "x"}), ("a/epoch", {"reason": "\0"}),
    ("a/epoch", {"reason": "x", "key_id": "\0", "public_key": KEY})])
def test_the_nul_character_in_an_administrator_request(http, path, body):
    web, admin, _, _ = http
    assert web.post(f"{CLIENTS}/{path}", json=body, headers=admin).status_code == 422

def test_the_nul_character_in_a_review(http):
    web, _, reviewer, _ = http
    body = {"kind": "CLOSURE", "justification": "\0"}
    assert web.post("/api/v1/review/00000000-0000-0000-0000-000000000000", json=body, headers=reviewer).status_code == 422

@pytest.mark.parametrize("action,payload,limits", [("raise_limit", {"by": 1}, {"max_raise": "5"}), ("raise_limit", {"by": 1}, {"max_raise": None}),
    ("grant_admin", {"user": "a"}, {"users": 5}), ("grant_admin", {"user": "a"}, {"users": ["a"]})])
def test_a_wrong_permission_refuses_instead_of_crashing(http, tmp_path, action, payload, limits):
    web, admin, _, db = http
    d = OfflineClient(tmp_path / "x.db", "t1", "access", "x")
    grant = {"action": action, "resource_type": "admin_access", "resource_scope": "*", "limits": limits}
    token = web.post(CLIENTS, headers=admin, json={"application_id": "access", "client_id": "x", "public_key": d.public_key().hex(), "grants": [grant]}).json()["token"]
    d.record(action, "admin_access", "PAYROLL", payload)
    r = web.post(SYNC, json={"operations": d.unsent()}, headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200 and r.json()["results"][0]["reason"] == "PERMISSION_INVALID"
    events = web.get("/api/v1/admin/audit", headers=admin).json()["events"]
    assert any(e["action"] == "DENIED" and e["outcome"] == "PERMISSION_INVALID" for e in events)

def test_an_application_that_was_switched_off(world, monkeypatch):
    """The device keeps its work and sends it again later."""
    a = world.device("a"); op = a.sale(1)
    monkeypatch.setattr(registry, "_apps", {})
    assert (a.sync()[0]["stored"], a.sync()[0]["reason"]) == (False, "APPLICATION_UNAVAILABLE")
    monkeypatch.undo(); a.sync(); world.work()
    assert world.look(op) == ("COMMITTED", "OK")

def expired(world):
    a = world.device("a"); lost = a.sale(1, after=[("nobody", "never")]); a.sync(); world.work()
    world.sql("UPDATE operations SET chain_verified_at = now() - interval '8 days' WHERE client_id = 'a'")
    return lost

def test_one_broken_device_does_not_stop_the_others(world, monkeypatch):
    real = admission.promote_client
    def broken(db, tenant, client, epoch):
        if client == "bad": raise RuntimeError("bug")
        real(db, tenant, client, epoch)
    lost, bad, good = expired(world), world.device("bad"), world.device("good")
    late = {}
    for d in (bad, good):       # number 2 arrives first; the sender's own attempt to move it fails
        d.sale(1); late[d.name] = d.sale(2)
        one, two = d.offline.unsent()
        with monkeypatch.context() as m:
            m.setattr(admission, "promote_client", lambda *a: None)
            d.send([two, one])
    monkeypatch.setattr(admission, "promote_client", broken)
    world.work()
    assert world.look(late["good"])[0] == "COMMITTED" and world.look(late["bad"])[0] == "BUFFERED_GAP"
    assert world.look(lost) == ("CLOSED", "WAIT_TTL_EXPIRED")

def test_a_failing_step_does_not_stop_the_next_one(world, monkeypatch):
    lost = expired(world)
    def promote_ready(db): raise RuntimeError("bug")
    monkeypatch.setattr("rejoinguard.worker.promote_ready", promote_ready)
    world.work()
    assert world.look(lost) == ("CLOSED", "WAIT_TTL_EXPIRED")
