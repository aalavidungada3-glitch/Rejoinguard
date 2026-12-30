"""One device floods the running system while another one works normally:  python -m eval.load
Needs Docker, takes about a minute, and writes eval/load.md. It uses its own system, not PAYROLL."""
import collections
import itertools
import json
import multiprocessing
import os
import platform
import statistics
import sys
import threading
import time
import uuid
from datetime import date
from pathlib import Path
import httpx
from sqlalchemy import create_engine, text
from rejoinguard.intake.admission import MAX_BUFFERED
from rejoinguard.intake.enroll import add_staff, enroll_client
from rejoinguard.intake.placement import CLIENT_QUOTA, MAX_WAITING
from scripts.local import local_url, rejoinguard_url
from sdk.python import offline_client

API = os.environ.get("API", "http://127.0.0.1:8000/api/v1")
QUIET, FLOOD, EVERY = 12, 30, 0.5             # seconds
THREADS, SIGNED = int(os.environ.get("CONNECTIONS", "48")), 1500

class Device:
    def __init__(self, db, folder, system, name):
        self.name, self.system = f"{name}-{uuid.uuid4().hex[:6]}", system
        self.offline = offline_client.OfflineClient(Path(folder) / f"{name}.db", "t1", "access", self.name, password="only-for-tests")
        grants = [(a, "admin_access", system, {"users": "field-*"} if a == "grant_admin" else {"max_raise": 5})
                  for a in ("grant_admin", "raise_limit")]
        self.token = enroll_client(db, "t1", "access", self.name, self.offline.public_key(), grants)
        self.http = httpx.Client(timeout=30, headers={"Authorization": f"Bearer {self.token}"})

    def sign(self, action, payload): self.offline.record(action, "admin_access", self.system, payload)
    def post(self, bodies): return self.http.post(f"{API}/operations/sync", json={"operations": bodies})

def work_normally(device, seconds, label, times, problems):
    """Adds one administrator every half second, and notes how long each answer takes."""
    end = time.monotonic() + seconds
    for n in itertools.count():
        if time.monotonic() >= end: return
        device.sign("grant_admin", {"user": f"field-{label}-{n}"})
        def send(bodies):
            start = time.perf_counter()
            r = device.post(bodies)
            times.append(1000 * (time.perf_counter() - start))
            r.raise_for_status()
            return r.json()["results"]
        try: problems += [r["reason"] for r in device.offline.sync(send) if not r["stored"]]
        except httpx.HTTPError as e: problems.append(repr(e))
        time.sleep(EVERY)

def flood(token, bodies, seconds, out):
    """Runs in its own process, so that it does not slow down the measurement of the honest device.
    Connections of three kinds: new signed work, batches of the same old request, and cheap questions."""
    # the server closes idle connections after 5 seconds, so this must stop using them sooner
    http = httpx.Client(timeout=60, headers={"Authorization": f"Bearer {token}"}, limits=httpx.Limits(max_connections=THREADS, keepalive_expiry=2))
    answers, results = collections.Counter(), collections.Counter()
    line, lock, old = itertools.cycle(bodies), threading.Lock(), [bodies[0]] * 100
    out.put("ready")
    end = time.monotonic() + seconds
    def one(kind):
        while time.monotonic() < end:
            with lock: batch = [next(line)] if kind == 0 else old
            try:
                r = http.get(f"{API}/checkpoints/current") if kind == 2 else http.post(f"{API}/operations/sync", json={"operations": batch})
                answers[str(r.status_code)] += 1
                if kind < 2 and r.status_code == 200:
                    for x in r.json()["results"]: results["saved, or saved before" if x["stored"] else x["reason"]] += 1
            except (httpx.HTTPError, ValueError) as e: answers[f"{type(e).__name__}: {e}"] += 1
    threads = [threading.Thread(target=one, args=(n % 3,)) for n in range(THREADS)]
    for t in threads: t.start()
    for t in threads: t.join()
    out.put((answers, results))

def counts(db, name):
    with db.connect() as c:
        return dict(c.execute(text("SELECT status, count(*) FROM operations WHERE client_id = :c GROUP BY 1"), {"c": name}).all())

def finish(db, device):
    """Waits up to 30 seconds until all of the device's work is done."""
    for _ in range(60):
        now = counts(db, device.name)
        if set(now) <= {"COMMITTED"}: break
        time.sleep(0.5)
    return now

def close_held(db, reviewer, name):
    """Leaves no held request of the flood behind for the reviewer."""
    with db.connect() as c:
        uids = c.execute(text("SELECT operation_uid FROM operations WHERE client_id = :c AND status = 'QUARANTINED'"), {"c": name}).scalars().all()
    for uid in uids:
        httpx.post(f"{API}/review/{uid}", headers={"Authorization": f"Bearer {reviewer}"}, timeout=30,
                   json={"kind": "CLOSURE", "justification": "load test"}).raise_for_status()

def line(times):
    cuts = statistics.quantiles(times, n=20, method="inclusive")
    return f"{len(times)} | {statistics.median(times):.0f} ms | {cuts[18]:.0f} ms | {max(times):.0f} ms"

def main():
    import tempfile
    offline_client.SCRYPT_COST = 2**10
    db, system = create_engine(rejoinguard_url()), "LOAD-" + uuid.uuid4().hex[:6].upper()
    with create_engine(local_url("postgres", "POSTGRES_PASSWORD", "access")).begin() as c:
        c.execute(text("INSERT INTO systems (system_id, admin_limit) VALUES (:s, 10000)"), {"s": system})
        c.execute(text("INSERT INTO system_admins (system_id, username, granted_by) VALUES (:s, 'root-admin', 'setup')"), {"s": system})
    quiet, busy, problems, out = [], [], [], multiprocessing.Queue()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        honest, attacker = Device(db, folder, system, "honest"), Device(db, folder, system, "flood")
        for n in range(SIGNED):         # the first ones need a review, so they stay in the queue ahead of honest work
            attacker.sign(*(("raise_limit", {"by": 5}) if n < CLIENT_QUOTA else ("grant_admin", {"user": f"field-flood-{n}"})))
        bodies = attacker.offline.unsent()
        work_normally(honest, QUIET, "quiet", quiet, problems)
        attacker.post(bodies[:CLIENT_QUOTA]).raise_for_status()
        other = multiprocessing.Process(target=flood, args=(attacker.token, bodies[CLIENT_QUOTA:], FLOOD, out))
        other.start(); out.get()
        work_normally(honest, FLOOD, "flood", busy, problems)
        answers, results = out.get()
        other.join()
        done, left = finish(db, honest), counts(db, attacker.name)
        close_held(db, add_staff(db, "t1", "REVIEWER", hours=1), attacker.name)
    queued = sum(left.get(s, 0) for s in ("VALIDATED", "QUARANTINED", "ACCEPTED_PENDING_COMMIT"))
    checks = {
        "Every honest request was saved and committed": not problems and set(done) == {"COMMITTED"} and done["COMMITTED"] == len(quiet) + len(busy),
        "The limits refused a part of the flood (429)": answers["429"] > 0,
        "No server error and no lost connection": set(answers) <= {"200", "429"},
        f"The flood has at most {CLIENT_QUOTA} undecided requests in the queue": queued <= CLIENT_QUOTA,
        f"At most {MAX_WAITING} of its requests wait, and at most {MAX_BUFFERED} are early":
            left.get("WAITING_DEPENDENCY", 0) <= MAX_WAITING and left.get("BUFFERED_GAP", 0) <= MAX_BUFFERED,
    }
    total = sum(answers.values())
    report = ["# Load test: a flood from one device", "",
              f"- {date.today()}, {platform.platform()}, {os.cpu_count()} processors. Everything ran on this one computer, without a real network.",
              f"- One device sent {total} requests in {FLOOD} seconds over {THREADS} connections. Another device worked normally on the same system.", "",
              "| Check | Result |", "|---|---|", *(f"| {n} | {'PASS' if ok else 'FAIL'} |" for n, ok in checks.items()), "",
              "| Answers for the honest device | Requests | Median | 95 of 100 are faster than | Slowest |", "|---|---|---|---|---|",
              f"| Before the flood | {line(quiet)} |", f"| During the flood | {line(busy)} |", "",
              "| Answers to the flood | Requests |", "|---|---|", *(f"| {a} | {n} |" for a, n in answers.most_common()),
              *(f"| Inside the batches: {a} | {n} |" for a, n in results.most_common()), "",
              "| What the flood left behind | Requests |", "|---|---|", *(f"| {s} | {n} |" for s, n in sorted(left.items()))]
    (Path(__file__).parent / "load.md").write_text("\n".join(report) + "\n", encoding="utf-8")
    print("\n".join(report))
    if problems: print("Honest device:", json.dumps(collections.Counter(map(str, problems))))
    return 0 if all(checks.values()) else 1

if __name__ == "__main__":
    sys.exit(main())
