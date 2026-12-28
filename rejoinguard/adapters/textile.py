from sqlalchemy import text
from rejoinguard.adapters.base import SqlAdapter

class TextileAdapter(SqlAdapter):
    invariant = "counter"

    def read(self, c, resource_type, resource_id, lock):
        row = c.execute(text("SELECT quantity, row_version FROM stock WHERE sku = :s"
                             + (" FOR UPDATE" if lock else "")), {"s": resource_id}).mappings().first()
        return (row["row_version"], {"quantity": row["quantity"]}) if row else (0, {})

    def change(self, c, op, version, state):
        q = op.payload["quantity"]
        left = state.get("quantity", 0) + (q if op.action == "receipt" else -q)
        if not state or left < 0:
            return None
        c.execute(text("UPDATE stock SET quantity = :q, row_version = :v WHERE sku = :s"),
                  {"q": left, "v": version + 1, "s": op.resource_id})
        return version + 1
