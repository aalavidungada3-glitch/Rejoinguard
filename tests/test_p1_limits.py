import asyncio
import json
import pytest
from rejoinguard.api import limits
from rejoinguard.contracts.canonical import canonical
from rejoinguard.intake import admission
from rejoinguard.intake.placement import resource_key
from sdk.python.offline_client import OfflineClient
from tests.test_api import SYNC, site
from tests.test_contracts import make

def deep(n):
    value = 1
    for _ in range(n): value = [value]
    return value

BAD = [{"x": "a\0b"}, {"x": deep(40)}, {"x": deep(5000)}, {"x": "a" * 20_001}, {"x": 2**53}, {"x": 1.5}, {"x": "\ud800"}]

@pytest.mark.parametrize("payload", BAD, ids=range(len(BAD)))
def test_hostile_content_is_refused_and_never_crashes(world, payload):
    a = world.device("a")
    text = make(client_id="a").model_dump_json().replace('{"quantity":40}', "PAYLOAD")
    body = "[" * 5000 + "]" * 5000 if payload is BAD[2] else json.dumps(payload["x"])
    raw = text.replace("PAYLOAD", '{"x":' + body + "}")
    assert a.send([raw])[0]["reason"] == "MALFORMED"
    with pytest.raises((ValueError, RecursionError)):
        a.offline.record("sale", "sku_stock", "SKU-A", payload)
    a.sale(1)                                       # the device's chain is still usable
    assert a.sync()[0]["stored"]

def test_long_names(world):
    a = world.device("a")
    with pytest.raises(ValueError): a.sale(1, sku="x" * 201)
    op = a.sale(1, sku="\u0928" * 200)               # allowed, but long once it is encoded
    assert a.sync()[0]["stored"]
    assert resource_key(make(resource_id="\u0928" * 200)).startswith("sha256:")

def test_key_order_follows_the_standard():
    assert canonical({"\ue000": 1, "\U0001f600": 2, "a": 3}) == '{"a":3,"\U0001f600":2,"\ue000":1}'

def test_tenant_limit(world, monkeypatch):
    monkeypatch.setattr(admission, "MAX_TENANT", 2)
    a = world.device("a")
    for _ in range(3): a.receipt(500)
    results = a.sync()
    assert [r["stored"] for r in results] == [True, True, False]
    assert results[2]["reason"] == "TENANT_FULL"
    assert a.send([json.dumps(json.loads(a.offline.db.execute(
        "SELECT body FROM queue WHERE sequence = 1").fetchone()[0]))])[0]["stored"]      # retries still work

def test_rate_limit(site, monkeypatch):
    http, join, _ = site
    monkeypatch.setattr(limits, "PER_MINUTE", 5)
    d, me = join("t1", "a")
    _, other = join("t1", "b")
    for _ in range(6): d.record("sale", "sku_stock", "SKU-A", {"quantity": 1})
    assert http.post(SYNC, json={"operations": d.unsent()}, headers=me).status_code == 429
    assert http.get("/api/v1/checkpoints/current", headers=me).status_code == 429
    assert http.get("/api/v1/checkpoints/current", headers=other).status_code == 200

def test_operation_size_limit(site):
    http, join, _ = site
    _, me = join("t1", "a")
    assert http.post(SYNC, json={"operations": ["x" * 20_001]}, headers=me).status_code == 422

def ask(chunks):
    """Runs BodyLimit(limit=10) and returns (status, what the application received)."""
    seen, sent, parts = [], [], [
        {"type": "http.request", "body": c, "more_body": i < len(chunks) - 1} for i, c in enumerate(chunks)]
    async def app(scope, receive, send):
        seen.append((await receive())["body"])
        await send({"type": "http.response.start", "status": 200, "headers": []})
    async def receive(): return parts.pop(0)
    async def send(m): sent.append(m)
    asyncio.run(limits.BodyLimit(app, 10)({"type": "http"}, receive, send))
    return sent[0]["status"], seen

def test_body_limit():
    assert ask([b"12345", b"67890"]) == (200, [b"1234567890"])
    assert ask([b"12345", b"67890", b"1"]) == (413, [])

def open_device(path, password): return OfflineClient(path, "t1", "textile-wms", "a", password=password)

def test_private_key_is_encrypted(tmp_path):
    path = tmp_path / "d.db"
    c = open_device(path, "correct horse")
    assert c.key.private_bytes_raw() not in path.read_bytes()
    public = c.public_key(); c.db.close()
    with pytest.raises(PermissionError, match="wrong key password"): open_device(path, "wrong password")
    assert open_device(path, "correct horse").public_key() == public

def test_password_is_required(tmp_path, monkeypatch):
    monkeypatch.delenv("REJOINGUARD_KEY_PASSWORD")
    for bad in (None, "short"):
        with pytest.raises(ValueError): open_device(tmp_path / "d.db", bad)

def test_old_unencrypted_key_is_upgraded(tmp_path):
    path = tmp_path / "d.db"
    c = open_device(path, "correct horse")
    raw, public = c.key.private_bytes_raw(), c.public_key()
    with c.db: c.db.execute("UPDATE state SET private_key = ?", (raw,))
    c.db.close()
    assert raw in path.read_bytes()
    c = open_device(path, "correct horse"); c.db.close()
    assert c.public_key() == public and raw not in path.read_bytes()

def test_new_key_is_encrypted_too(tmp_path):
    path = tmp_path / "d.db"
    c = open_device(path, "correct horse"); old = c.key.private_bytes_raw()
    c.prepare_key(); c.start_epoch(2, new_key_id="k2")
    new = c.key.private_bytes_raw(); c.db.close()
    assert old != new and new not in path.read_bytes()
    assert open_device(path, "correct horse").key_id == "k2"

def test_large_work_is_sent_in_parts(tmp_path):
    c = open_device(tmp_path / "d.db", "correct horse")
    for _ in range(20): c.record("sale", "s", "x", {"x": "a" * 19_000})
    sizes = []
    def send(bodies): sizes.append(len(bodies)); return [{"stored": True}] * len(bodies)
    c.sync(send); c.sync(send)
    assert sizes == [15, 5]
