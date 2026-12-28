from concurrent.futures import ThreadPoolExecutor
from sqlalchemy import text
from rejoinguard import registry
from rejoinguard.intake.admission import submit
from rejoinguard.intake.auth import find_principal
from rejoinguard.intake.enroll import enroll_client
from rejoinguard.policies.counter import StockPolicy
from sdk.python.offline_client import OfflineClient
from tests.fakes import FakeAdapter

GRANTS = [("sale", "sku_stock", "SKU-A*", {}), ("receipt", "sku_stock", "SKU-A", {"max_receipt": 50})]

def device(tmp_path, db, name="scanner-1"):
    registry.register("textile-wms", StockPolicy(), FakeAdapter())
    d = OfflineClient(tmp_path / f"{name}.db", "t1", "textile-wms", name)
    token = enroll_client(db, "t1", "textile-wms", name, d.public_key(), GRANTS)
    return d, find_principal(db, token)

def sale(d, q=1, sku="SKU-A"):
    d.record("sale", "sku_stock", sku, {"quantity": q})
    return d.unsent()[-1]

def one(db, sql):
    with db.connect() as c:
        return c.execute(text(sql)).scalar_one()

SEQ = "SELECT last_verified_seq FROM submission_checkpoints"
ROWS = "SELECT count(*) FROM operations"

def test_admit_then_exact_retry(tmp_path, rg_db):
    d, me = device(tmp_path, rg_db)
    raw = sale(d)
    first, again = submit(rg_db, me, raw), submit(rg_db, me, raw)
    assert first["stored"] and first == again
    assert (one(rg_db, SEQ), one(rg_db, ROWS)) == (1, 1)

def test_refused_envelopes_store_nothing(tmp_path, rg_db):
    d, me = device(tmp_path, rg_db)
    raw = sale(d)
    assert submit(rg_db, me, "{}")["reason"] == "MALFORMED"
    assert submit(rg_db, me, raw.replace('"quantity":1', '"quantity":2'))["reason"] == "SIG_INVALID"
    assert submit(rg_db, me | {"client_id": "other"}, raw)["reason"] == "BINDING_INVALID"
    assert submit(rg_db, me, raw.replace("textile-wms", "booking"))["reason"] == "BINDING_INVALID"
    assert (one(rg_db, SEQ), one(rg_db, ROWS)) == (0, 0)

def test_changed_retry_conflicts(tmp_path, rg_db):
    d, me = device(tmp_path, rg_db)
    raw = sale(d)
    submit(rg_db, me, raw)
    assert submit(rg_db, me, raw.replace('"quantity":1', '"quantity":2'))["reason"] == "IDEMPOTENCY_CONFLICT"

def test_denied_operation_does_not_block_the_device(tmp_path, rg_db):
    d, me = device(tmp_path, rg_db)
    bad = sale(d, sku="SKU-B")
    d.record("receipt", "sku_stock", "SKU-A", {"quantity": 51})
    big, good = d.unsent()[-1], sale(d)
    assert submit(rg_db, me, bad)["reason"] == "UNAUTHORIZED_ACTION"
    assert submit(rg_db, me, big)["reason"] == "GRANT_LIMIT_EXCEEDED"
    assert submit(rg_db, me, good)["status"] == "VALIDATED"
    assert one(rg_db, "SELECT count(resource_queue_index) FROM operations") == 1

def test_revoked_key_but_old_retry_still_works(tmp_path, rg_db):
    d, me = device(tmp_path, rg_db)
    first, second = sale(d), sale(d)
    submit(rg_db, me, first)
    with rg_db.begin() as c:
        c.execute(text("UPDATE client_keys SET status = 'REVOKED'"))
    assert submit(rg_db, me, second)["reason"] == "KEY_REVOKED"
    assert submit(rg_db, me, first)["stored"]

def test_full_queue_defers_without_losing_place(tmp_path, rg_db):
    d, me = device(tmp_path, rg_db)
    first, second = sale(d), sale(d)
    submit(rg_db, me, first)
    with rg_db.begin() as c:
        c.execute(text("UPDATE resource_queues SET admission_limit = 1"))
    assert submit(rg_db, me, second)["reason"] == "RESOURCE_BUSY"
    assert one(rg_db, SEQ) == 1
    with rg_db.begin() as c:
        c.execute(text("UPDATE resource_queues SET admission_limit = 9"))
    assert submit(rg_db, me, second)["stored"]

def test_same_operation_sent_eight_times_at_once(tmp_path, rg_db):
    d, me = device(tmp_path, rg_db)
    raw = sale(d)
    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(lambda _: submit(rg_db, me, raw), range(8)))
    assert len({r["operation_uid"] for r in results}) == 1
    assert (one(rg_db, SEQ), one(rg_db, ROWS)) == (1, 1)

def test_two_devices_get_different_queue_places(tmp_path, rg_db):
    pairs = [device(tmp_path, rg_db, f"scanner-{i}") for i in range(6)]
    raws = [(me, sale(d)) for d, me in pairs]
    with ThreadPoolExecutor(6) as pool:
        assert all(r["stored"] for r in pool.map(lambda x: submit(rg_db, *x), raws))
    assert one(rg_db, "SELECT count(DISTINCT resource_queue_index) FROM operations") == 6
