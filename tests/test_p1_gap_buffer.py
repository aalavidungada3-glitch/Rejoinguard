from sqlalchemy import text
from rejoinguard.intake import admission
from rejoinguard.intake.admission import promote_ready, submit
from tests.test_p1_admission import SEQ, device, one, sale

def states(db):
    with db.connect() as c:
        return c.execute(text("SELECT status FROM operations ORDER BY sequence, received_at")).scalars().all()

def run(db, sql):
    with db.begin() as c:
        c.execute(text(sql))

def test_early_arrivals_wait_then_join_in_order(tmp_path, rg_db):
    d, me = device(tmp_path, rg_db)
    a, b, c = sale(d), sale(d), sale(d)
    early = submit(rg_db, me, c)
    assert (early["stored"], early["status"]) == (True, "BUFFERED_GAP")
    assert submit(rg_db, me, c) == early                        # exact retry
    submit(rg_db, me, b)
    assert one(rg_db, SEQ) == 0
    submit(rg_db, me, a)
    assert one(rg_db, SEQ) == 3
    assert states(rg_db) == ["VALIDATED"] * 3
    assert one(rg_db, "SELECT count(*) FROM operations WHERE resource_queue_index = sequence") == 3

def test_denied_operation_still_releases_the_next(tmp_path, rg_db):
    d, me = device(tmp_path, rg_db)
    denied, good = sale(d, sku="SKU-B"), sale(d)
    submit(rg_db, me, good)
    submit(rg_db, me, denied)
    assert states(rg_db) == ["REJECTED", "VALIDATED"]

def test_full_queue_never_loses_a_buffered_operation(tmp_path, rg_db):
    d, me = device(tmp_path, rg_db)
    a, b = sale(d), sale(d)
    submit(rg_db, me, b)
    run(rg_db, "INSERT INTO resource_queues (resource_key, admission_limit)"
               " VALUES ('t1/textile-wms/sku_stock/SKU-A', 1)")
    submit(rg_db, me, a)
    assert states(rg_db) == ["VALIDATED", "BUFFERED_GAP"]
    run(rg_db, "UPDATE resource_queues SET admission_limit = 9")
    promote_ready(rg_db)                                        # the worker does this every second
    assert states(rg_db) == ["VALIDATED", "VALIDATED"]

def test_crash_between_admission_and_promotion(tmp_path, rg_db, monkeypatch):
    d, me = device(tmp_path, rg_db)
    a, b = sale(d), sale(d)
    submit(rg_db, me, b)
    monkeypatch.setattr(admission, "promote_client", lambda *x: None)   # server died here
    submit(rg_db, me, a)
    monkeypatch.undo()
    assert states(rg_db) == ["VALIDATED", "BUFFERED_GAP"]
    promote_ready(rg_db)
    assert states(rg_db) == ["VALIDATED", "VALIDATED"]

def test_key_revoked_before_the_missing_one_arrives(tmp_path, rg_db):
    d, me = device(tmp_path, rg_db)
    a, b = sale(d), sale(d)
    submit(rg_db, me, b)
    run(rg_db, "UPDATE client_keys SET status = 'REVOKED'")
    assert submit(rg_db, me, a)["reason"] == "KEY_REVOKED"
    assert states(rg_db) == ["BUFFERED_GAP"]

def test_key_revoked_at_promotion(tmp_path, rg_db, monkeypatch):
    d, me = device(tmp_path, rg_db)
    a, b = sale(d), sale(d)
    submit(rg_db, me, b)
    monkeypatch.setattr(admission, "promote_client", lambda *x: None)
    submit(rg_db, me, a)
    monkeypatch.undo()
    run(rg_db, "UPDATE client_keys SET status = 'REVOKED'")
    promote_ready(rg_db)
    assert one(rg_db, "SELECT reason_code FROM operations WHERE sequence = 2") == "KEY_REVOKED_AT_PROMOTION"
    assert one(rg_db, SEQ) == 1

def test_bad_buffered_row_gives_its_place_back(tmp_path, rg_db):
    d, me = device(tmp_path, rg_db)
    a = sale(d)
    with d.db:
        d.db.execute("UPDATE state SET last_hash = 'wrong'")
    bad = sale(d)
    submit(rg_db, me, bad)
    submit(rg_db, me, a)
    assert states(rg_db) == ["VALIDATED", "REJECTED"]
    # the device repairs its chain and signs a corrected operation for the same place
    with d.db:
        d.db.execute("DELETE FROM queue WHERE sequence = 2")
        d.db.execute("UPDATE state SET sequence = 1, last_hash = ?",
                     (one(rg_db, "SELECT last_op_hash FROM submission_checkpoints"),))
    assert submit(rg_db, me, sale(d))["status"] == "VALIDATED"
    assert one(rg_db, SEQ) == 2

def test_two_operations_cannot_share_a_buffered_place(tmp_path, rg_db):
    d, me = device(tmp_path, rg_db)
    sale(d)
    b = sale(d)
    with d.db:
        d.db.execute("DELETE FROM queue WHERE sequence = 2")
        d.db.execute("UPDATE state SET sequence = 1")
    other = sale(d)
    assert submit(rg_db, me, b)["stored"]
    assert submit(rg_db, me, other)["reason"] == "REPLAY_CONFLICT"

def test_buffer_limit(tmp_path, rg_db, monkeypatch):
    monkeypatch.setattr(admission, "MAX_BUFFERED", 2)
    d, me = device(tmp_path, rg_db)
    raws = [sale(d) for _ in range(4)]
    assert submit(rg_db, me, raws[3])["reason"] == "BUFFER_FULL"
    assert submit(rg_db, me, raws[1])["stored"]
