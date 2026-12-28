"""What happens to unfinished work when the key that signed it is revoked, for example because the
device was stolen. It does not commit until a reviewer has looked at it."""
from sqlalchemy import text

NEEDS_REVIEW, DECLINED = "KEY_REVOKED_REVIEW", "KEY_REVOKED_DECLINED"

def key_problem(c, uid) -> str | None:
    """None: the key is good, or a reviewer has allowed this operation since the key was revoked.
    The key's row stays locked until the transaction ends, so a revocation cannot slip in between
    this check and what the caller saves."""
    status = c.execute(text("""
        SELECT k.status FROM operations o JOIN client_keys k ON k.tenant_id = o.tenant_id
          AND k.client_id = o.client_id AND k.key_id = o.envelope ->> 'key_id'
        WHERE o.operation_uid = :u FOR SHARE OF k"""), {"u": uid}).scalars().first()
    if status == "ACTIVE":
        return None
    findings = c.execute(text("""
        SELECT finding FROM review_evidence
        WHERE operation_uid = :u AND kind = 'CONFIRMATION' AND reason_ref = :r"""),
        {"u": uid, "r": NEEDS_REVIEW}).scalars().all()
    if "NOT_SATISFIED" in findings:
        return DECLINED
    return None if findings else NEEDS_REVIEW

def must_stop(db, uid) -> bool:
    with db.begin() as c:
        return key_problem(c, uid) is not None
