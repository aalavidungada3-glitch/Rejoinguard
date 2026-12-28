from sqlalchemy import create_engine

def connect(url: str):
    """A connection pool that survives a database restart and never waits forever."""
    return create_engine(url, pool_pre_ping=True, pool_size=20, max_overflow=20, pool_timeout=10,
                         connect_args={"connect_timeout": 5, "options": "-c statement_timeout=15000"})
