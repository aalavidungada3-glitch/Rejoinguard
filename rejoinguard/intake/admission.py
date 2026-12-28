import logging
from fnmatch import fnmatchcase
from sqlalchemy import text
from rejoinguard import registry
from rejoinguard.contracts.envelope import Envelope
from rejoinguard.contracts.signing import operation_digest, payload_hash
from rejoinguard.db.audit import audit
from rejoinguard.intake.checks import chain_position, parse_envelope, signature_ok
from rejoinguard.intake.placement import (
    MAX_TENANT, MAX_WAITING, Deferred, Place, find_place, resource_key, save_place, was_never_in_chain)

log = logging.getLogger("admission")
MAX_BUFFERED = 1000       # early arrivals kept per device, and how far ahead they may be

# Refusals that may mean an attack or a broken device. They are kept in the audit log.
SUSPICIOUS = ("MALFORMED", "BINDING_INVALID", "SIG_INVALID", "KEY_REVOKED", "EPOCH_CLOSED",
              "IDEMPOTENCY_CONFLICT", "CHAIN_FORK", "REPLAY_CONFLICT")

def refused(reason, operation_id=None, retry=False) -> dict:
    """Nothing was stored. retry=True means: send the exact same text again later."""
    return {"operation_id": operation_id, "operation_uid": None, "stored": False,
            "status": "DEFERRED" if retry else "REFUSED", "reason": reason}

def stored(operation_id, uid, status, reason) -> dict:
    return {"operation_id": operation_id, "operation_uid": str(uid), "stored": True,
            "status": status, "reason": reason}

def authorize(c, env, policy) -> str | None:
    if env.payload_schema_version != 1:
        return "SCHEMA_UNSUPPORTED"
    grants = c.execute(text("""
        SELECT resource_scope, limits FROM client_grants
        WHERE tenant_id = :t AND client_id = :c AND action = :a AND resource_type = :r"""),
        {"t": env.tenant_id, "c": env.client_id, "a": env.action,
         "r": env.resource_type}).mappings().all()
    reason = "UNAUTHORIZED_ACTION"
    for g in grants:
        if fnmatchcase(env.resource_id, g["resource_scope"]):
            try:
                reason = policy.authorize(env, g["limits"])
            except Exception:       # for example {"max_receipt": "1000"}: text instead of a number
                log.exception("a permission of %s cannot be used", env.client_id)
                reason = "PERMISSION_INVALID"
            if reason is None:
                return None
    return reason


LOCK_CHECKPOINT = """
    SELECT s.last_verified_seq, s.last_op_hash, s.closed_reason, k.application_id
    FROM submission_checkpoints s JOIN clients k USING (tenant_id, client_id)
    WHERE s.tenant_id = :t AND s.client_id = :c AND s.epoch = :e FOR UPDATE OF s"""

def load_key(c, env):
    return c.execute(text("""
        SELECT public_key, status FROM client_keys
        WHERE tenant_id = :t AND client_id = :c AND key_id = :k"""),
        {"t": env.tenant_id, "c": env.client_id, "k": env.key_id}).mappings().first()

def insert_operation(c, env, digest, status, reason):
    """Saves a row that is not yet part of the verified chain."""
    return c.execute(text("""
        INSERT INTO operations (tenant_id, application_id, client_id, operation_id, epoch, sequence,
          envelope, operation_digest, payload_hash, prev_hash, resource_key, status, reason_code)
        VALUES (:t, :a, :c, :o, :e, :s, CAST(:env AS jsonb), :d, :p, :prev, :k, :status, :reason)
        RETURNING operation_uid"""),
        {"t": env.tenant_id, "a": env.application_id, "c": env.client_id, "o": env.operation_id,
         "e": env.epoch, "s": env.sequence, "env": env.model_dump_json(), "d": digest,
         "p": payload_hash(env), "prev": env.previous_operation_hash, "k": resource_key(env),
         "status": status, "reason": reason}).scalar_one()

def replacement_ok(c, env) -> bool:
    """After an epoch change, one new operation may replace one that never joined the chain."""
    who = {"t": env.tenant_id, "c": env.client_id, "o": env.supersedes_operation_id}
    old = c.execute(text("""
        SELECT status, chain_verified_at FROM operations
        WHERE tenant_id = :t AND client_id = :c AND operation_id = :o"""), who).mappings().first()
    used = c.execute(text("""
        SELECT count(*) FROM operations
        WHERE tenant_id = :t AND client_id = :c AND supersedes_operation_id = :o"""), who).scalar_one()
    return old is not None and was_never_in_chain(old) and not used

def admit(c, env, digest, uid=None):
    """The next operation in the chain: check permission, find its place, advance the checkpoint.
    Raises Deferred if it cannot be taken now. Then nothing at all is saved."""
    if not registry.known(env.application_id):      # removed from the configuration, perhaps by mistake
        raise Deferred("APPLICATION_UNAVAILABLE")
    policy, _ = registry.lookup(env.application_id)
    denied, replaces = authorize(c, env, policy), env.supersedes_operation_id
    if denied is None and replaces and not replacement_ok(c, env):
        denied, replaces = "SUPERSEDES_INVALID", None
    place = Place("REJECTED", denied) if denied else find_place(c, env)
    if place.status == "WAITING_DEPENDENCY":
        waiting = c.execute(text("""
            SELECT count(*) FROM operations
            WHERE tenant_id = :t AND client_id = :c AND status = 'WAITING_DEPENDENCY'"""),
            {"t": env.tenant_id, "c": env.client_id}).scalar_one()
        if waiting >= MAX_WAITING:
            raise Deferred("WAITING_FULL")
    if uid is None:
        uid = insert_operation(c, env, digest, "BUFFERED_GAP", None)
    c.execute(text("UPDATE operations SET chain_verified_at = now(), supersedes_operation_id = :r"
                   " WHERE operation_uid = :u"), {"u": uid, "r": None if denied else replaces})
    save_place(c, uid, place)
    if denied:      # a trusted signature on something this device may not do
        audit(c, env.tenant_id, env.client_id, "DENIED", env.operation_id, denied)
    for d in {(d.client_id, d.operation_id) for d in env.declared_dependencies}:
        c.execute(text("""
            INSERT INTO operation_dependencies (operation_uid, dep_client_id, dep_operation_id, kind, source)
            VALUES (:u, :c, :o, 'HARD', 'DECLARED')"""), {"u": uid, "c": d[0], "o": d[1]})
    c.execute(text("""
        UPDATE submission_checkpoints
        SET last_verified_seq = :s, last_op_hash = :d, row_version = row_version + 1
        WHERE tenant_id = :t AND client_id = :c AND epoch = :e"""),
        {"s": env.sequence, "d": digest, "t": env.tenant_id, "c": env.client_id, "e": env.epoch})
    return uid, place.status, place.reason

def submit(db, principal: dict, raw: str) -> dict:
    """Receives one operation. Everything it writes is saved in one transaction."""
    answer = _submit(db, principal, raw)
    if answer["reason"] in SUSPICIOUS and not answer["stored"]:
        with db.begin() as c:
            audit(c, principal["tenant_id"], principal["principal_id"], "SUBMIT",
                  answer["operation_id"] or "unreadable", answer["reason"])
    return answer

def _submit(db, principal: dict, raw: str) -> dict:
    try:
        env = parse_envelope(raw.encode("utf-8"))
    except ValueError:
        return refused("MALFORMED")
    if (env.tenant_id, env.client_id) != (principal["tenant_id"], principal["client_id"]):
        return refused("BINDING_INVALID", env.operation_id)
    try:
        with db.begin() as c:
            answer = receive(c, env)
    except Deferred as e:       # the transaction was undone
        return refused(e.reason, env.operation_id, retry=True)
    if answer["stored"]:
        promote_client(db, env.tenant_id, env.client_id, env.epoch)
    return answer

def receive(c, env) -> dict:
    op_id, digest = env.operation_id, operation_digest(env)
    who = {"t": env.tenant_id, "c": env.client_id, "e": env.epoch}
    # L1: one device's submissions are handled one at a time
    cp = c.execute(text(LOCK_CHECKPOINT), who).mappings().first()

    old = c.execute(text("""
        SELECT operation_uid, operation_digest, status, reason_code FROM operations
        WHERE tenant_id = :t AND client_id = :c AND operation_id = :o"""),
        {"t": env.tenant_id, "c": env.client_id, "o": op_id}).mappings().first()
    if old:
        if old["operation_digest"] != digest:
            return refused("IDEMPOTENCY_CONFLICT", op_id)
        return stored(op_id, old["operation_uid"], old["status"], old["reason_code"])

    if cp is None or cp["closed_reason"] is not None:
        return refused("EPOCH_CLOSED", op_id)
    if cp["application_id"] != env.application_id:
        return refused("BINDING_INVALID", op_id)
    key = load_key(c, env)
    if key is None or not signature_ok(env, bytes(key["public_key"])):
        return refused("SIG_INVALID", op_id)
    if key["status"] != "ACTIVE":
        return refused("KEY_REVOKED", op_id)

    unfinished = c.execute(text("""
        SELECT count(*) FROM (SELECT 1 FROM operations WHERE tenant_id = :t
          AND status NOT IN ('COMMITTED','REJECTED','CLOSED','SUPERSEDED') LIMIT :m) few"""),
        {"t": env.tenant_id, "m": MAX_TENANT}).scalar_one()
    if unfinished >= MAX_TENANT:
        raise Deferred("TENANT_FULL")

    position = chain_position(env, cp["last_verified_seq"], cp["last_op_hash"])
    if position in ("CHAIN_FORK", "REPLAY_CONFLICT"):
        return refused(position, op_id)
    # rows that failed before joining the chain do not hold their sequence number
    taken = c.execute(text("""
        SELECT count(*) FROM operations
        WHERE tenant_id = :t AND client_id = :c AND epoch = :e AND sequence = :s
          AND NOT (status = 'REJECTED' AND chain_verified_at IS NULL)"""),
        who | {"s": env.sequence}).scalar_one()
    if taken:
        return refused("REPLAY_CONFLICT", op_id)

    if position == "CHAIN_GAP":
        buffered = c.execute(text("""
            SELECT count(*) FROM operations
            WHERE tenant_id = :t AND client_id = :c AND status = 'BUFFERED_GAP'"""),
            {"t": env.tenant_id, "c": env.client_id}).scalar_one()
        if buffered >= MAX_BUFFERED or env.sequence > cp["last_verified_seq"] + MAX_BUFFERED:
            return refused("BUFFER_FULL", op_id, retry=True)
        uid = insert_operation(c, env, digest, "BUFFERED_GAP", "CHAIN_GAP")
        return stored(op_id, uid, "BUFFERED_GAP", "CHAIN_GAP")

    return stored(op_id, *admit(c, env, digest))

def promote_one(db, tenant_id, client_id, epoch) -> bool:
    """Moves the next buffered operation into the chain. Returns True if there may be more.
    A buffered row is never deleted: it is admitted, rejected with a reason, or left waiting."""
    who = {"t": tenant_id, "c": client_id, "e": epoch}
    with db.begin() as c:
        cp = c.execute(text(LOCK_CHECKPOINT), who).mappings().first()
        if cp is None or cp["closed_reason"] is not None:
            return False
        row = c.execute(text("""
            SELECT operation_uid, envelope, operation_digest FROM operations
            WHERE tenant_id = :t AND client_id = :c AND epoch = :e AND sequence = :s
              AND status = 'BUFFERED_GAP'"""),
            who | {"s": cp["last_verified_seq"] + 1}).mappings().first()
        if row is None:
            return False
        env = Envelope.model_validate(row["envelope"])
        problem = None
        if load_key(c, env)["status"] != "ACTIVE":
            problem = "KEY_REVOKED_AT_PROMOTION"
        elif env.previous_operation_hash != cp["last_op_hash"]:
            problem = "CHAIN_FORK"
        if problem:
            c.execute(text("UPDATE operations SET status = 'REJECTED', reason_code = :r,"
                           " updated_at = now() WHERE operation_uid = :u"),
                      {"r": problem, "u": row["operation_uid"]})
            return False
        admit(c, env, row["operation_digest"], row["operation_uid"])
        return True

def promote_client(db, tenant_id, client_id, epoch) -> None:
    try:
        while promote_one(db, tenant_id, client_id, epoch):
            pass
    except Deferred:
        pass        # it stays buffered, and the worker tries again

def promote_ready(db) -> None:
    """Safety sweep, run by the worker: covers crashes and queues that were full earlier."""
    with db.connect() as c:
        rows = c.execute(text("""
            SELECT s.tenant_id, s.client_id, s.epoch
            FROM submission_checkpoints s JOIN operations o
              ON o.tenant_id = s.tenant_id AND o.client_id = s.client_id AND o.epoch = s.epoch
             AND o.sequence = s.last_verified_seq + 1
            WHERE o.status = 'BUFFERED_GAP' AND s.closed_reason IS NULL""")).mappings().all()
    for r in rows:
        try:
            promote_client(db, r["tenant_id"], r["client_id"], r["epoch"])
        except Exception:       # one broken device must not stop the others
            log.exception("early operations of %s could not be moved; it will be retried", r["client_id"])
