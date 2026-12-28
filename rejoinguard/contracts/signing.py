import hashlib
from rejoinguard.contracts.canonical import canonical_bytes

def payload_hash(env) -> str:
    return hashlib.sha256(canonical_bytes(env.payload)).hexdigest()

def _signed_fields(env):
    d = env.model_dump(exclude={"signature", "payload"})
    d["declared_dependencies"] = sorted(d["declared_dependencies"], key=lambda x: (x["client_id"], x["operation_id"]))
    d["payload_hash"] = payload_hash(env)
    return canonical_bytes(d)
def operation_digest(env): return hashlib.sha256(b"rejoinguard/v1/digest\x00" + _signed_fields(env)).hexdigest()
def signing_bytes(env): return b"rejoinguard/v1/signature\x00" + _signed_fields(env)


def genesis_hash(tenant_id: str, application_id: str, client_id: str, epoch: int) -> str:
    fields = {"tenant_id": tenant_id, "application_id": application_id,
              "client_id": client_id, "epoch": epoch}
    return hashlib.sha256(b"rejoinguard/v1/genesis\x00" + canonical_bytes(fields)).hexdigest()
