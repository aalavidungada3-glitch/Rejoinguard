from contextlib import contextmanager
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

def lock_engine(url: str, **kwargs):
    # NullPool: closing the connection really ends the session, so the lock cannot leak
    return create_engine(url, poolclass=NullPool, **kwargs)

@contextmanager
def resource_lock(locks, resource_key: str):
    """Yields True if this worker holds the resource, False if another worker does."""
    with locks.connect() as conn:
        got = conn.execute(text("SELECT pg_try_advisory_lock(hashtextextended(:k, 0))"),
                           {"k": resource_key}).scalar_one()
        conn.commit()   # ends the transaction; the session keeps the lock
        yield got
