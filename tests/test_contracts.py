import json
import pytest
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from pydantic import ValidationError
from rejoinguard import registry
from rejoinguard.contracts.envelope import Envelope
from rejoinguard.contracts.signing import genesis_hash, operation_digest, signing_bytes
from tests.fakes import FakeAdapter, FakePolicy

def make(**changes):
    data = dict(protocol_version="1", payload_schema_version=1, tenant_id="t1",
        application_id="textile-wms", client_id="scanner-1", operation_id="op-1",
        epoch=1, sequence=1, action="sale", resource_type="sku_stock",
        resource_id="SKU-A", payload={"quantity": 40},
        previous_operation_hash=genesis_hash("t1", "textile-wms", "scanner-1", 1),
        key_id="k1", signature="")
    return Envelope.model_validate_json(json.dumps(data | changes))

def test_signature_detects_change():
    key = Ed25519PrivateKey.generate()
    sig = key.sign(signing_bytes(make()))
    key.public_key().verify(sig, signing_bytes(make()))
    with pytest.raises(InvalidSignature):
        key.public_key().verify(sig, signing_bytes(make(payload={"quantity": 41})))

def test_digest_ignores_signature_only():
    assert operation_digest(make()) == operation_digest(make(signature="abc"))
    assert operation_digest(make()) != operation_digest(make(application_id="booking"))

def test_strict_envelope():
    with pytest.raises(ValidationError): make(sequence="1")
    with pytest.raises(ValidationError): make(idempotency_key="x")

def test_fake_commit_happens_once():
    registry.register("textile-wms", FakePolicy(), FakeAdapter())
    policy, adapter = registry.lookup("textile-wms")
    op, d = make(), operation_digest(make())
    snap = adapter.read_snapshot("sku_stock", "SKU-A")
    assert policy.evaluate(op, snap, [], [], []).outcome == "PASS"
    assert adapter.check_and_apply(op, d, snap.version).outcome == "COMMITTED"
    assert adapter.check_and_apply(op, d, snap.version).outcome == "ALREADY_COMMITTED"
