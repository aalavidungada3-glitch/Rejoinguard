from sqlalchemy import text

def audit(c, tenant_id, actor, action, target, outcome) -> None:
    """Rows can only be added. The database refuses changes and deletions."""
    c.execute(text("INSERT INTO audit_logs (tenant_id, actor, action, target, outcome)"
                   " VALUES (:t, :a, :x, :g, :o)"),
              {"t": tenant_id, "a": str(actor), "x": action, "g": str(target)[:200], "o": str(outcome)[:200]})
