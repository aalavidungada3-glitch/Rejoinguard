import json
import logging
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from rejoinguard.contracts.signing import genesis_hash
from rejoinguard.db.audit import audit
from rejoinguard.intake.auth import hash_token, new_token

def enroll_client(db, tenant_id, application_id, client_id, public_key: bytes, grants, key_id="k1",
                  actor="setup") -> str:
    """grants: (action, resource_type, scope, limits). Returns the login token, shown only once."""
    token, who = new_token(), {"t": tenant_id, "a": application_id, "c": client_id}
    with db.begin() as c:
        c.execute(text("INSERT INTO applications VALUES (:t, :a, :a) ON CONFLICT DO NOTHING"), who)
        c.execute(text("INSERT INTO clients (tenant_id, client_id, application_id)"
                       " VALUES (:t, :c, :a)"), who)
        c.execute(text("INSERT INTO client_keys (tenant_id, client_id, key_id, public_key)"
                       " VALUES (:t, :c, :k, decode(:p, 'hex'))"),
                  who | {"k": key_id, "p": public_key.hex()})
        c.execute(text("INSERT INTO submission_checkpoints (tenant_id, client_id, epoch, last_op_hash)"
                       " VALUES (:t, :c, 1, :h)"),
                  who | {"h": genesis_hash(tenant_id, application_id, client_id, 1)})
        add_grants(c, tenant_id, client_id, grants)
        c.execute(text("INSERT INTO principals (tenant_id, role, client_id, token_hash)"
                       " VALUES (:t, 'CLIENT', :c, :h)"), who | {"h": hash_token(token)})
        audit(c, tenant_id, actor, "ADD_CLIENT", client_id, application_id)
    return token

def add_staff(db, tenant_id: str, role: str, hours: int | None = None) -> str:
    """role: REVIEWER or ADMIN. Returns the login token, shown only once.
    hours: how long it works. None means until it is removed."""
    token = new_token()
    with db.begin() as c:
        c.execute(text("INSERT INTO principals (tenant_id, role, token_hash, expires_at)"
                       " VALUES (:t, :r, :h, now() + make_interval(hours => CAST(:e AS int)))"),
                  {"t": tenant_id, "r": role, "h": hash_token(token), "e": hours})
        audit(c, tenant_id, "setup", "ADD_STAFF", role, f"hours={hours}")
    return token

def add_grants(c, tenant_id, client_id, grants) -> None:
    for action, rtype, scope, limits in grants:
        c.execute(text("INSERT INTO client_grants (tenant_id, client_id, action, resource_type,"
                       " resource_scope, limits) VALUES (:t, :c, :act, :r, :s, CAST(:l AS jsonb))"),
                  {"t": tenant_id, "c": client_id, "act": action, "r": rtype, "s": scope,
                   "l": json.dumps(limits)})

def replace_grants(db, tenant_id, client_id, grants, actor="setup") -> bool:
    """Applies to operations admitted from now on. Returns False if the client is unknown."""
    who = {"t": tenant_id, "c": client_id}
    with db.begin() as c:
        known = c.execute(text("SELECT 1 FROM clients WHERE tenant_id = :t AND client_id = :c FOR UPDATE"),
                          who).mappings().first()
        if known:
            c.execute(text("DELETE FROM client_grants WHERE tenant_id = :t AND client_id = :c"), who)
            add_grants(c, tenant_id, client_id, grants)
            audit(c, tenant_id, actor, "SET_GRANTS", client_id, f"{len(grants)} grants")
    return known is not None

def revoke_key(db, tenant_id, client_id, key_id, actor="setup") -> bool:
    """From now on, nothing that this key signed starts to commit until a reviewer has allowed it."""
    found = change(db, tenant_id, client_id, actor, "REVOKE_KEY", key_id,
                   "UPDATE client_keys SET status = 'REVOKED', revoked_at = coalesce(revoked_at, now())"
                   " WHERE tenant_id = :t AND client_id = :c AND key_id = :x")
    if found:
        look_again(db, tenant_id, client_id)
    return found

def contain_device(db, tenant_id, client_id, actor="setup") -> int | None:
    """For a stolen or hacked device: stops its login and revokes all its keys in one step.
    Returns how many of its operations are unfinished, or None if the device is unknown."""
    who = {"t": tenant_id, "c": client_id}
    with db.begin() as c:
        if not c.execute(text("UPDATE clients SET status = 'DISABLED' WHERE tenant_id = :t AND client_id = :c"),
                         who).rowcount:
            return None
        c.execute(text("UPDATE client_keys SET status = 'REVOKED', revoked_at = coalesce(revoked_at, now())"
                       " WHERE tenant_id = :t AND client_id = :c"), who)
        audit(c, tenant_id, actor, "CONTAIN_DEVICE", client_id, "login stopped, keys revoked")
    look_again(db, tenant_id, client_id)
    with db.connect() as c:
        return c.execute(text("""
            SELECT count(*) FROM operations WHERE tenant_id = :t AND client_id = :c
              AND status NOT IN ('COMMITTED','REJECTED','CLOSED','SUPERSEDED')"""), who).scalar_one()

def look_again(db, tenant_id, client_id) -> None:
    """Shows the device's unfinished work to reviewers soon. Safety does not depend on this step:
    the engine checks the key again before every commit."""
    try:
        with db.begin() as c:
            c.execute(text("""
                UPDATE operations SET needs_evaluation = true WHERE tenant_id = :t AND client_id = :c
                  AND status IN ('VALIDATED','QUARANTINED','ACCEPTED_PENDING_COMMIT')"""),
                {"t": tenant_id, "c": client_id})
    except DBAPIError:      # for example a deadlock with the worker
        logging.getLogger("enroll").warning("unfinished work of %s will be checked later", client_id)

def set_client_status(db, tenant_id, client_id, status, actor="setup") -> bool:
    """DISABLED stops the login at once. Operations that were already accepted continue.
    For a stolen device, use contain_device."""
    return change(db, tenant_id, client_id, actor, "SET_CLIENT_STATUS", status,
                  "UPDATE clients SET status = :x WHERE tenant_id = :t AND client_id = :c")

def replace_token(db, tenant_id, client_id, actor="setup") -> str | None:
    """Gives the device a new login token. The old one stops working at once."""
    token = new_token()
    found = change(db, tenant_id, client_id, actor, "REPLACE_TOKEN", hash_token(token),
                   "UPDATE principals SET token_hash = :x"
                   " WHERE tenant_id = :t AND client_id = :c AND role = 'CLIENT'")
    return token if found else None

def change(db, tenant_id, client_id, actor, action, value, statement) -> bool:
    with db.begin() as c:
        found = c.execute(text(statement), {"t": tenant_id, "c": client_id, "x": value}).rowcount == 1
        if found:
            audit(c, tenant_id, actor, action, client_id, "done" if action == "REPLACE_TOKEN" else value)
    return found
