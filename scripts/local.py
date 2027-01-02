"""Lets tests and scripts on this computer reach the databases that Docker started."""
import os
from pathlib import Path
from sqlalchemy import create_engine

RG_TABLES = [f"rejoinguard/db/{f}.sql" for f in ("schema", "days_6_to_10", "hardening", "integrity", "risk")]

def load_env(path=".env") -> None:
    if Path(path).exists():
        for line in Path(path).read_text(encoding="utf-8").splitlines():
            name, sign, value = line.partition("=")
            if sign and not name.startswith("#"):
                os.environ.setdefault(name.strip(), value.strip())

def local_url(user: str, password_name: str, database: str) -> str:
    load_env()
    port = os.environ.get("DB_PORT", "5432")
    # 127.0.0.1, not localhost: Windows tries IPv6 first there, and waits about 2 seconds for each connection
    return f"postgresql+psycopg://{user}:{os.environ.get(password_name, 'dev')}@127.0.0.1:{port}/{database}"

def fresh_schema(url: str, name: str, *sql_files: str):
    """An empty copy of some tables, apart from the real ones. For tests and experiments."""
    admin = create_engine(url)
    with admin.begin() as c:
        c.exec_driver_sql(f"DROP SCHEMA IF EXISTS {name} CASCADE")
        c.exec_driver_sql(f"CREATE SCHEMA {name}")
    admin.dispose()
    db = create_engine(url, connect_args={"options": f"-csearch_path={name}"})
    with db.begin() as c:
        for f in sql_files:
            c.exec_driver_sql(Path(f).read_text(encoding="utf-8"))
    return db

def rejoinguard_url() -> str:
    return os.environ.get("DEMO_DB") or local_url("rejoinguard_app", "RG_PASSWORD", "rejoinguard")
