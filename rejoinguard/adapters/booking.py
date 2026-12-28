from sqlalchemy import text
from rejoinguard.adapters.base import SqlAdapter

class BookingAdapter(SqlAdapter):
    invariant = "unique"

    def read(self, c, resource_type, resource_id, lock):
        if lock:    # there is no row to lock before the first booking, so lock the ID itself
            c.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:b, 0))"), {"b": resource_id})
        row = c.execute(text("SELECT holder FROM bookings WHERE booking_id = :b"),
                        {"b": resource_id}).mappings().first()
        return (1, {"taken": True}) if row else (0, {"taken": False})

    def change(self, c, op, version, state):
        if state["taken"]:
            return None
        c.execute(text("INSERT INTO bookings (booking_id, holder) VALUES (:b, :h)"),
                  {"b": op.resource_id, "h": op.payload["holder"]})
        return 1
