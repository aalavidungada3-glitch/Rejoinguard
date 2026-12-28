import json
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from rejoinguard.contracts.canonical import MAX_INT, MAX_OPERATION, canonical
from rejoinguard.contracts.envelope import Envelope
from rejoinguard.contracts.signing import signing_bytes

def _no_duplicates(pairs):
    keys = [k for k, _ in pairs]
    if len(keys) != len(set(keys)):
        raise ValueError("duplicate key")
    return dict(pairs)

def _safe_int(text):
    value = int(text)
    if abs(value) > MAX_INT:
        raise ValueError("integer too large")
    return value

def _refuse(text):
    raise ValueError("only whole numbers are allowed")

def parse_envelope(raw: bytes) -> Envelope:
    """Raises ValueError for anything malformed. Pydantic's error is a ValueError too."""
    text = raw.decode("utf-8")
    if len(text) > MAX_OPERATION:
        raise ValueError("operation too large")
    try:
        canonical(json.loads(text, object_pairs_hook=_no_duplicates, parse_int=_safe_int,
                             parse_float=_refuse, parse_constant=_refuse))
    except RecursionError:
        raise ValueError("nested too deeply") from None
    return Envelope.model_validate_json(text)

def signature_ok(env: Envelope, public_key: bytes) -> bool:
    try:
        Ed25519PublicKey.from_public_bytes(public_key).verify(
            bytes.fromhex(env.signature), signing_bytes(env))
        return True
    except (InvalidSignature, ValueError):
        return False

def chain_position(env: Envelope, last_seq: int, last_hash: str) -> str:
    if env.sequence <= last_seq:
        return "REPLAY_CONFLICT"      # exact retries are handled before this check
    if env.sequence > last_seq + 1:
        return "CHAIN_GAP"
    return "NEXT" if env.previous_operation_hash == last_hash else "CHAIN_FORK"
