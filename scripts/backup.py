"""Saves all databases while the system runs, and restores them:
  python -m scripts.backup                       saves them in backups/<time>
  python -m scripts.backup --check [folder]      restores into a temporary database and compares every table
  python -m scripts.backup --restore <folder>    restores into the real database, only if it is still empty
Without a folder, --check takes the newest one. Keep a copy of backups/ and of .env on another computer."""
import json
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
import yaml
from sqlalchemy import create_engine, make_url, text
from scripts.local import local_url

# RejoinGuard must be first. An application saved later may know more than RejoinGuard, which its receipts
# make harmless. The other way round, a finished operation could be missing in the application.
DATABASES = ("rejoinguard", "access", "textile", "booking", "pharmacy")
FOLDER = Path("backups")
REAL = ("docker", "compose", "exec", "-T", "db")

def url(database, port=None):
    u = make_url(local_url("postgres", "POSTGRES_PASSWORD", database))
    return u.set(port=port) if port else u

def tables(c) -> dict:
    """For each table: the number of rows, and a sum that changes when any value changes."""
    c.execute(text("SET LOCAL TimeZone = 'UTC'"))
    names = c.execute(text("""
        SELECT format('%I.%I', n.nspname, r.relname) FROM pg_class r JOIN pg_namespace n ON n.oid = r.relnamespace
        WHERE r.relkind = 'r' AND n.nspname NOT LIKE 'pg\\_%' AND n.nspname <> 'information_schema' ORDER BY 1""")).scalars()
    return {name: [str(v) for v in c.execute(text(
        f"SELECT count(*), coalesce(sum(hashtextextended(t::text, 0)), 0) FROM {name} t")).one()] for name in names.all()}

def read(database, port=None) -> dict:
    db = create_engine(url(database, port))
    try:
        with db.begin() as c: return tables(c)
    finally: db.dispose()

def save() -> Path:
    folder = FOLDER / f"{datetime.now(timezone.utc):%Y-%m-%d_%H-%M-%S}"
    partial = folder.with_suffix(".partial")        # an interrupted backup never looks like a complete one
    partial.mkdir(parents=True)
    content = {}
    for name in DATABASES:
        db = create_engine(url(name), isolation_level="REPEATABLE READ")
        try:
            with db.begin() as c, open(partial / f"{name}.dump", "wb") as out:
                # the file and the sums describe exactly the same moment
                snapshot = c.execute(text("SELECT pg_export_snapshot()")).scalar_one()
                subprocess.run([*REAL, "pg_dump", "-U", "postgres", "-Fc", f"--snapshot={snapshot}", name],
                               stdout=out, check=True)
                content[name] = tables(c)
        finally: db.dispose()
    (partial / "tables.json").write_text(json.dumps(content, indent=1), encoding="utf-8")
    partial.rename(folder)
    return folder

def restore(folder: Path, inside, port=None) -> bool:
    """Fills new databases, made by deploy/init.sql. Says whether every table is equal to the saved one."""
    if read("rejoinguard", port):
        raise SystemExit("This database is not empty, so nothing was changed. See README.md, Backups.")
    expected, equal = json.loads((folder / "tables.json").read_text(encoding="utf-8")), True
    for name in DATABASES:
        with open(folder / f"{name}.dump", "rb") as saved:
            subprocess.run([*inside, "pg_restore", "-U", "postgres", "-d", name, "--clean", "--if-exists",
                            "--single-transaction", "--exit-on-error"], stdin=saved, check=True)
        found = read(name, port)
        same = found == expected[name]
        equal = equal and same
        print("PASS" if same else "FAIL", f"{name}: {len(found)} tables, {sum(int(n) for n, _ in found.values())} rows")
    return equal

def check(folder: Path) -> bool:
    """The real database is not touched: this one has its own container and is deleted afterwards."""
    image = yaml.safe_load(Path("docker-compose.yml").read_text(encoding="utf-8"))["services"]["db"]["image"]
    box = f"rejoinguard-restore-{uuid.uuid4().hex[:8]}"
    subprocess.run(["docker", "run", "-d", "--rm", "--name", box, "--env-file", ".env", "-p", "127.0.0.1::5432",
                    "-v", f"{Path('deploy/init.sql').resolve()}:/docker-entrypoint-initdb.d/init.sql:ro",
                    "-v", f"{Path('apps').resolve()}:/apps:ro", image], check=True, stdout=subprocess.DEVNULL)
    try:
        for _ in range(60):
            if subprocess.run(["docker", "exec", box, "pg_isready", "-q", "-h", "127.0.0.1", "-U", "postgres"],
                              capture_output=True).returncode == 0: break
            time.sleep(1)
        else: raise SystemExit("The temporary database did not start.")
        port = subprocess.run(["docker", "port", box, "5432/tcp"], check=True, capture_output=True, text=True).stdout
        return restore(folder, ("docker", "exec", "-i", box), int(port.split()[0].rsplit(":", 1)[1]))
    finally: subprocess.run(["docker", "rm", "-f", "-v", box], stdout=subprocess.DEVNULL)

def main(args) -> int:
    if not args:
        print("Saved", save())
        return 0
    if args[0] == "--check" and len(args) <= 2:
        done = sorted(p.parent for p in FOLDER.glob("*/tables.json") if p.parent.suffix != ".partial")
        if len(args) == 1 and not done:
            print("There is no backup yet.")
            return 1
        ok = check(Path(args[1]) if len(args) == 2 else done[-1])
    elif args[0] == "--restore" and len(args) == 2:
        ok = restore(Path(args[1]), REAL)
    else:
        print(__doc__)
        return 2
    print("Every table is equal to the saved one." if ok else "The restored data is DIFFERENT.")
    return 0 if ok else 1

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
