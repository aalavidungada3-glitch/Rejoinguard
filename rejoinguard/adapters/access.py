from sqlalchemy import text
from rejoinguard.adapters.base import SqlAdapter
from rejoinguard.policies.access import after

class AccessAdapter(SqlAdapter):
    """Changes who is an administrator. The database repeats the most important rules with triggers,
    so a mistake here, or in another program, still cannot break them."""
    invariant = "admin-limit"

    def read(self, c, resource_type, resource_id, lock):
        if resource_type == "access_code":
            row = c.execute(text("SELECT used_by FROM access_codes WHERE code_id = :i"
                                 + (" FOR UPDATE" if lock else "")), {"i": resource_id}).mappings().first()
            if row is None:
                return 0, {"known": False, "used": False}
            used = row["used_by"] is not None
            return (2 if used else 1), {"known": True, "used": used}
        if lock:        # lock first, then read, so that the list of administrators is current
            c.execute(text("SELECT 1 FROM systems WHERE system_id = :i FOR UPDATE"), {"i": resource_id})
        row = c.execute(text("""
            SELECT s.row_version, s.admin_limit, (SELECT coalesce(json_agg(a.username ORDER BY a.username), '[]')
              FROM system_admins a WHERE a.system_id = s.system_id) AS admins
            FROM systems s WHERE s.system_id = :i"""), {"i": resource_id}).mappings().first()
        return (row["row_version"], {"limit": row["admin_limit"], "admins": row["admins"]}) if row else (0, {})

    def change(self, c, op, version, state):
        who = {"i": op.resource_id, "u": op.payload.get("user"), "by": op.client_id}
        if op.resource_type == "access_code":
            if not state["known"] or state["used"]:
                return None
            c.execute(text("UPDATE access_codes SET used_by = :u, used_at = now() WHERE code_id = :i"),
                      {"u": who["u"], "i": who["i"]})
            return 2
        if not state or after(state["limit"], frozenset(state["admins"]), op) is None:
            return None
        if op.action == "raise_limit":
            c.execute(text("UPDATE systems SET admin_limit = admin_limit + :n WHERE system_id = :i"),
                      {"n": op.payload["by"], "i": who["i"]})
        elif op.action == "grant_admin":
            c.execute(text("INSERT INTO system_admins (system_id, username, granted_by) VALUES (:i, :u, :by)"), who)
        else:
            c.execute(text("DELETE FROM system_admins WHERE system_id = :i AND username = :u"),
                      {"i": who["i"], "u": who["u"]})
        return version + 1      # the database triggers raise the version
