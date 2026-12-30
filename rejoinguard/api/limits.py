import os
from collections import Counter
from sqlalchemy import text

MAX_BODY = 1_000_000                                            # bytes in one request
PER_MINUTE = int(os.environ.get("REQUESTS_PER_MINUTE", "3000"))  # each operation in a sync counts as one
AT_ONCE = 6             # open requests of one login

class OpenLimit:
    """Refuses more open requests of one login, before they take a thread or a database connection.
    Without it, a flood from one device makes the API slow for everyone. Counts in this process only."""

    def __init__(self, app):
        self.app, self.open = app, Counter()

    async def __call__(self, scope, receive, send):
        login = dict(scope["headers"]).get(b"authorization") if scope["type"] == "http" else None
        if login is None:
            return await self.app(scope, receive, send)
        if self.open[login] >= AT_ONCE:
            # read and forget the rest, or the connection would break instead of giving the answer
            while (m := await receive())["type"] == "http.request" and m.get("more_body"): pass
            await send({"type": "http.response.start", "status": 429,
                        "headers": [(b"content-type", b"application/json"), (b"retry-after", b"1")]})
            return await send({"type": "http.response.body", "body": b'{"detail":"too many requests at the same time"}'})
        self.open[login] += 1
        try: await self.app(scope, receive, send)
        finally:
            self.open[login] -= 1
            if not self.open[login]: del self.open[login]

class BodyLimit:
    """Refuses large requests while they arrive, before they fill the memory."""

    def __init__(self, app, limit: int = MAX_BODY):
        self.app, self.limit = app, limit

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        parts, size, more = [], 0, True
        while more:
            message = await receive()
            if message["type"] != "http.request":
                return                      # the caller went away
            parts.append(message.get("body", b""))
            size += len(parts[-1])
            more = message.get("more_body", False)
            if size > self.limit:
                await send({"type": "http.response.start", "status": 413,
                            "headers": [(b"content-type", b"application/json"), (b"connection", b"close")]})
                await send({"type": "http.response.body", "body": b'{"detail":"request too large"}'})
                return
        sent = False
        async def replay():
            nonlocal sent
            if sent:
                return await receive()
            sent = True
            return {"type": "http.request", "body": b"".join(parts), "more_body": False}
        await self.app(scope, replay, send)

def within_rate(db, principal_id, cost: int = 1) -> bool:
    """Counts in the database, so the limit also holds with several API processes."""
    with db.begin() as c:
        used = c.execute(text("""
            INSERT INTO rate_limits AS r (principal_id, minute, used)
            VALUES (:p, date_trunc('minute', now()), :n)
            ON CONFLICT (principal_id) DO UPDATE SET minute = excluded.minute,
              used = CASE WHEN r.minute = excluded.minute THEN least(r.used, 1000000) ELSE 0 END + excluded.used
            RETURNING used"""), {"p": str(principal_id), "n": cost}).scalar_one()
    return used <= PER_MINUTE
