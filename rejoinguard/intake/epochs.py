"""A new epoch gives a device a fresh chain after a broken chain or a leaked key."""
from sqlalchemy import text
from rejoinguard.contracts.signing import genesis_hash
from rejoinguard.db.audit import audit

def open_epoch(db, tenant_id, client_id, reason, actor, new_key: tuple[str, bytes] | None = None):
    """new_key: (key_id, public key). It replaces every older key. Returns the epoch, or None."""
    who = {"t": tenant_id, "c": client_id}
    with db.begin() as c:
        row = c.execute(text("""
            SELECT k.application_id, k.current_epoch FROM clients k JOIN submission_checkpoints s
              ON s.tenant_id = k.tenant_id AND s.client_id = k.client_id AND s.epoch = k.current_epoch
            WHERE k.tenant_id = :t AND k.client_id = :c FOR UPDATE"""), who).mappings().first()
        if row is None:
            return None
        epoch = row["current_epoch"] + 1
        c.execute(text("UPDATE submission_checkpoints SET closed_reason = :r"
                       " WHERE tenant_id = :t AND client_id = :c AND epoch = :e"),
                  who | {"r": reason, "e": epoch - 1})
        c.execute(text("UPDATE operations SET status = 'SUPERSEDED', reason_code = 'EPOCH_CLOSED',"
                       " updated_at = now() WHERE tenant_id = :t AND client_id = :c"
                       " AND status = 'BUFFERED_GAP'"), who)
        c.execute(text("INSERT INTO submission_checkpoints (tenant_id, client_id, epoch, last_op_hash)"
                       " VALUES (:t, :c, :e, :h)"),
                  who | {"e": epoch, "h": genesis_hash(tenant_id, row["application_id"], client_id, epoch)})
        c.execute(text("UPDATE clients SET current_epoch = :e WHERE tenant_id = :t AND client_id = :c"),
                  who | {"e": epoch})
        if new_key:
            c.execute(text("UPDATE client_keys SET status = 'REVOKED', revoked_at = now()"
                           " WHERE tenant_id = :t AND client_id = :c AND status = 'ACTIVE'"), who)
            c.execute(text("INSERT INTO client_keys (tenant_id, client_id, key_id, public_key)"
                           " VALUES (:t, :c, :k, decode(:p, 'hex'))"),
                      who | {"k": new_key[0], "p": new_key[1].hex()})
        audit(c, tenant_id, actor, "OPEN_EPOCH", client_id, reason)
    return epoch

def replaceable(db, tenant_id, client_id) -> list[str]:
    """Stored operations that never joined a chain and have not been replaced yet."""
    with db.connect() as c:
        return c.execute(text("""
            SELECT o.operation_id FROM operations o
            WHERE o.tenant_id = :t AND o.client_id = :c
              AND (o.status = 'SUPERSEDED' OR (o.status = 'REJECTED' AND o.chain_verified_at IS NULL))
              AND NOT EXISTS (SELECT 1 FROM operations s WHERE s.tenant_id = o.tenant_id
                AND s.client_id = o.client_id AND s.supersedes_operation_id = o.operation_id)
            ORDER BY o.epoch, o.sequence"""), {"t": tenant_id, "c": client_id}).scalars().all()
