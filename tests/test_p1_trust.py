import pytest
from rejoinguard.contracts.signing import genesis_hash, operation_digest
from rejoinguard.intake.checks import chain_position, parse_envelope, signature_ok
from sdk.python.offline_client import OfflineClient

def client(tmp_path):
    return OfflineClient(tmp_path / "device.db", "t1", "textile-wms", "scanner-1")

def test_offline_chain_verifies(tmp_path):
    c = client(tmp_path)
    for q in (10, 20, 30):
        c.record("sale", "sku_stock", "SKU-A", {"quantity": q})
    seq, last = 0, genesis_hash("t1", "textile-wms", "scanner-1", 1)
    for body in c.unsent():
        env = parse_envelope(body.encode())
        assert signature_ok(env, c.public_key())
        assert chain_position(env, seq, last) == "NEXT"
        seq, last = env.sequence, operation_digest(env)
    assert seq == 3

def test_restart_keeps_key_and_chain(tmp_path):
    a = client(tmp_path)
    first = a.record("sale", "sku_stock", "SKU-A", {"quantity": 1})
    a.db.close()
    b = client(tmp_path)
    second = b.record("sale", "sku_stock", "SKU-A", {"quantity": 2})
    assert second.previous_operation_hash == operation_digest(first)
    assert signature_ok(first, b.public_key())

def test_gap_fork_replay(tmp_path):
    env = client(tmp_path).record("sale", "sku_stock", "SKU-A", {"quantity": 1})
    assert chain_position(env.model_copy(update={"sequence": 3}), 0, "x") == "CHAIN_GAP"
    assert chain_position(env, 0, "wrong") == "CHAIN_FORK"
    assert chain_position(env, 1, "x") == "REPLAY_CONFLICT"

def test_bad_signature(tmp_path):
    c = client(tmp_path)
    env = c.record("sale", "sku_stock", "SKU-A", {"quantity": 1})
    assert not signature_ok(env.model_copy(update={"payload": {"quantity": 9}}), c.public_key())
    assert not signature_ok(env.model_copy(update={"signature": "not hex"}), c.public_key())

@pytest.mark.parametrize("bad", ['"quantity":1,"quantity":2', '"quantity":1.5',
                                 '"quantity":NaN', '"quantity":9007199254740993'])
def test_strict_json(tmp_path, bad):
    c = client(tmp_path)
    c.record("sale", "sku_stock", "SKU-A", {"quantity": 1})
    body = c.unsent()[0]
    parse_envelope(body.encode())
    with pytest.raises(ValueError):
        parse_envelope(body.replace('"quantity":1', bad).encode())
