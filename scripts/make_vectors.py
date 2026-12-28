"""Writes the shared signing examples. Every SDK must reproduce them exactly.
Run only when the protocol changes on purpose:  python -m scripts.make_vectors"""
import json
from pathlib import Path
from rejoinguard.contracts.envelope import Envelope
from rejoinguard.contracts.signing import genesis_hash, operation_digest, signing_bytes

FILE = Path("tests/vectors/signing.json")
BASE = dict(protocol_version="1", payload_schema_version=1, tenant_id="t1", application_id="textile-wms",
    client_id="scanner-1", operation_id="op-1", epoch=1, sequence=1, action="sale", resource_type="sku_stock",
    resource_id="SKU-A", payload={"quantity": 40}, key_id="k1", signature="", declared_dependencies=[],
    previous_operation_hash=genesis_hash("t1", "textile-wms", "scanner-1", 1),
    supersedes_operation_id=None, client_precondition_version=None)
CASES = [
    {},
    {"payload": {"note": "caf\u00e9 \u0928\u092e\u0938\u094d\u0924\u0947 \U0001f600 \"quoted\" \\ / \n\t\u0001\u007f",
                 "b": [1, -2, 0, True, None, {"z": 1, "a": []}], "a": 9007199254740991, "\u00e9": "x", "B": ""}},
    {"declared_dependencies": [{"client_id": "b", "operation_id": "2"}, {"client_id": "a", "operation_id": "9"},
                               {"client_id": "b", "operation_id": "1"}],
     "supersedes_operation_id": "old", "client_precondition_version": 7, "sequence": 12, "epoch": 3},
]

def build() -> dict:
    out = []
    for change in CASES:
        env = Envelope.model_validate_json(json.dumps(BASE | change))
        out.append({"envelope": json.loads(env.model_dump_json()), "operation_digest": operation_digest(env),
                    "signing_bytes_hex": signing_bytes(env).hex()})
    g = dict(tenant_id="t1", application_id="textile-wms", client_id="scanner-1", epoch=2)
    return {"operations": out, "genesis": g | {"hash": genesis_hash(**g)}}

if __name__ == "__main__":
    FILE.write_text(json.dumps(build(), indent=1), encoding="utf-8")
