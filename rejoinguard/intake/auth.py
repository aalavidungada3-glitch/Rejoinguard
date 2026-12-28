import hashlib
import secrets
from sqlalchemy import text

def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()

def new_token() -> str:
    return secrets.token_urlsafe(32)

def find_principal(db, token: str) -> dict | None:
    with db.connect() as c:
        row = c.execute(text("""
            SELECT p.principal_id, p.tenant_id, p.role, p.client_id FROM principals p
            LEFT JOIN clients c ON c.tenant_id = p.tenant_id AND c.client_id = p.client_id
            WHERE p.token_hash = :h AND (p.expires_at IS NULL OR p.expires_at > now()) AND (p.client_id IS NULL OR c.status = 'ACTIVE')"""),
            {"h": hash_token(token)}).mappings().first()
    return dict(row) if row else None
