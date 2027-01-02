"""Measures speed on this computer:  python -m eval.speed 1000
What the risk score adds to each request (target M9, less than 5 ms for 95 of 100):  python -m eval.speed 1000 --risk
That one is meant to run inside Docker, next to the database, like the API. From Windows, each question to the database takes
about 2.5 ms more, which Docker Desktop needs and the score does not.
Report the computer together with the numbers. There is no network in this test, and one worker."""
import os
import platform
import random
import statistics
import sys
import tempfile
import time
from datetime import date
from pathlib import Path
from sqlalchemy import text
from eval.attacks import TENANT, Laptop, Middleware
from rejoinguard.policies.access import AccessPolicy
from rejoinguard.risk import check
from rejoinguard.risk.forest import Forest, Signals
from sdk.python import offline_client

SYSTEMS = 25

def random_forest(trees=100, depth=8) -> Forest:
    """As big as a trained one with 256 examples for each tree. Its scores mean nothing: only the time counts here."""
    rng, inner, nodes = random.Random(1), 2**depth - 1, 2**(depth + 1) - 1
    def one():
        return {"left": [2*i + 1 if i < inner else -1 for i in range(nodes)], "right": [2*i + 2 if i < inner else -1 for i in range(nodes)],
                "signal": [rng.randrange(8) for _ in range(nodes)], "cut": [rng.random() * 3 for _ in range(nodes)], "depth": [depth] * nodes}
    return Forest({"signals": list(Signals._fields), "threshold": 0.6, "scale": 10.0, "trees": [one() for _ in range(trees)]}, "speed-only")

def add_history(db, names, others=200, each=250):
    """28 days of earlier requests: 40 for each laptop here, and many from other devices on the same systems."""
    with db.begin() as c:
        c.execute(text("INSERT INTO clients (tenant_id, client_id, application_id) SELECT :t, 'old-' || n, 'access' FROM generate_series(1, :n) n"), {"t": TENANT, "n": others})
        for who, n in [(x, 40) for x in names] + [(f"old-{i + 1}", each) for i in range(others)]:
            c.execute(text("""
                INSERT INTO operations (tenant_id, application_id, client_id, operation_id, epoch, sequence, envelope, operation_digest, payload_hash,
                  prev_hash, resource_key, resource_queue_index, status, chain_verified_at, updated_at)
                SELECT :t, 'access', :c, 'h' || i, 0, i, jsonb_build_object('action', 'grant_admin', 'payload', jsonb_build_object('user', 'field-' || :c || i)),
                  '', '', '', :k || (i % :s), nextval('history'), 'COMMITTED', now() - i * interval '28 days' / :n, now() - i * interval '28 days' / :n
                FROM generate_series(1, :n - 1) i"""), {"t": TENANT, "c": who, "n": n, "s": SYSTEMS, "k": f"{TENANT}/access/admin_access/P"})
    with db.connect().execution_options(isolation_level="AUTOCOMMIT") as c: c.execute(text("ANALYZE operations"))

def main(count=1000, risk=False):
    offline_client.SCRYPT_COST = 2**10
    Middleware.start()
    added = []
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        labs, work = [], []
        for i in range(SYSTEMS):
            lab = Middleware(Path(folder), f"P{i}", 10_000, ["root-admin"], AccessPolicy())
            laptop = Laptop(lab, "a")
            labs.append(lab)
            for n in range(count // SYSTEMS):
                laptop.offline.record("grant_admin", "admin_access", lab.system, {"user": f"field-{n}"})
            work += [(lab, laptop, body) for body in laptop.offline.unsent()]
        if risk:
            with Middleware.rg.begin() as c: c.execute(text("CREATE SEQUENCE history START 1000000"))
            add_history(Middleware.rg, [laptop.offline.ids["client_id"] for _, laptop, _ in work[::count // SYSTEMS]])
            os.environ["RISK_MODE"], forest = "shadow", random_forest()
            check.forest = lambda: forest
            def timed(real):
                def call(*args):
                    t = time.perf_counter(); result = real(*args); added[-1] += 1000 * (time.perf_counter() - t)
                    return result
                return call
            check.assess, check.save = timed(check.assess), timed(check.save)
        times, start = [], time.perf_counter()
        for lab, laptop, body in work:
            added.append(0.0); t = time.perf_counter(); lab.send(laptop, body); times.append(1000 * (time.perf_counter() - t))
        if risk: return risk_report(added, times)
        received, start = time.perf_counter() - start, time.perf_counter()
        labs[0].work()
        decided = time.perf_counter() - start
        finished = sum(len(lab.look()[1]) - 1 for lab in labs)
    cuts = statistics.quantiles(times, n=100)
    lines = ["# Speed", "", f"- {date.today()}, {platform.platform()}, {os.cpu_count()} processors, Python {platform.python_version()}",
             f"- {len(work)} signed requests, {SYSTEMS} systems, one process, no network. All {finished} were committed.", "",
             "| Step | Result |", "|---|---|",
             f"| Check and save one request, median | {cuts[49]:.1f} ms |", f"| 95 of 100 are faster than | {cuts[94]:.1f} ms |",
             f"| 99 of 100 are faster than | {cuts[98]:.1f} ms |", f"| Requests received per second | {len(work) / received:.0f} |",
             f"| Requests decided and committed per second | {len(work) / decided:.0f} |"]
    (Path(__file__).parent / "speed.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 0 if finished == len(work) else 1

def risk_report(added, times) -> int:
    with Middleware.rg.connect() as c:
        scored = c.execute(text("SELECT count(score) FROM risk_scores")).scalar_one()
        stored = c.execute(text("SELECT count(*) FROM operations")).scalar_one()
    cuts, whole = statistics.quantiles(added, n=100), statistics.quantiles(times, n=100)
    good = scored == len(added) and cuts[94] < 5
    lines = ["# Speed of the risk score", "", f"- {date.today()}, {platform.platform()}, {os.cpu_count()} processors, Python {platform.python_version()}",
             f"- {len(added)} requests, {scored} of them with a score. {stored} requests in the table, 100 trees with random cuts.",
             "- It covers the signals from the database, the score and saving it.", "", "| Time | Added by the score | Whole request |", "|---|---|---|",
             *(f"| {name} | {cuts[i]:.1f} ms | {whole[i]:.1f} ms |" for name, i in (("Median", 49), ("95 of 100 are faster than", 94), ("99 of 100 are faster than", 98))), "",
             f"Target M9, less than 5 ms for 95 of 100: **{'met' if good else 'NOT met'}**."]
    (Path(__file__).parent / "speed_risk.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 0 if good else 1

if __name__ == "__main__":
    numbers = [a for a in sys.argv[1:] if a != "--risk"]
    sys.exit(main(int(numbers[0]) if numbers else 1000, "--risk" in sys.argv))
