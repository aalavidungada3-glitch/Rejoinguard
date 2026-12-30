"""Attacks four systems in the same ways and counts what gets through:  python -m eval.attacks 30

The first two are small models. The others are the real middleware on PostgreSQL: in strict queue order,
with safe bypass, and with safe bypass and a daily limit. The database must be running, as for the tests."""
import csv
import json
import os
import random
import sys
import tempfile
from collections import defaultdict
from pathlib import Path
from sqlalchemy import text
from rejoinguard import registry
from rejoinguard.adapters.access import AccessAdapter
from rejoinguard.engine.locks import lock_engine
from rejoinguard.engine.review import ReviewError, confirm
from rejoinguard.intake.admission import submit
from rejoinguard.intake.auth import find_principal
from rejoinguard.intake.checks import parse_envelope, signature_ok
from rejoinguard.intake.daily_limit import HOLDS
from rejoinguard.intake.enroll import add_staff, contain_device, enroll_client
from rejoinguard.policies.access import AccessPolicy, after
from rejoinguard.worker import run_once
from scripts import local
from sdk.python import offline_client

SEED, TENANT, FOLDER = 2026, "lab", Path(__file__).parent

class Laptop:
    def __init__(self, lab, name, real=True):
        self.name = name
        self.offline = offline_client.OfflineClient(lab.folder / f"{lab.system}-{name}-{real}.db", TENANT, "access",
                                                    f"{lab.system}-{name}", password="only-for-experiments")
        if real:
            lab.join(self)
    def do(self, action, value, system) -> str:
        """Signs one request and returns the exact text that would be sent."""
        payload = {"by": value} if action == "raise_limit" else {"user": value}
        self.offline.record(action, "admin_access", system, payload)
        return self.offline.unsent()[-1]

class Model:
    """Checks the signature and the application's own rule. With replay=True, also remembers IDs."""
    def __init__(self, folder, system, limit, admins, replay):
        self.folder, self.system, self.replay = folder, system, replay
        self.states = {system: (limit, frozenset(admins)), "VPN": (9, frozenset(["root-admin"]))}
        self.keys, self.seen = {}, set()
    def join(self, laptop): self.keys[laptop.offline.ids["client_id"]] = laptop.offline.public_key()
    def send(self, laptop, *bodies):
        for body in bodies:
            env = parse_envelope(body.encode())
            key = self.keys.get(env.client_id)
            if key is None or not signature_ok(env, key) or (self.replay and env.operation_id in self.seen):
                continue
            self.seen.add(env.operation_id)
            self.states[env.resource_id] = after(*self.states[env.resource_id], env) or self.states[env.resource_id]
    def work(self): pass
    def contain(self, laptop): self.keys.pop(laptop.offline.ids["client_id"])
    def review(self, allow=()): pass
    def look(self, system=None): return self.states[system or self.system]

class StrictOrder(AccessPolicy):
    """Every other check stays. Only safe bypass is switched off."""
    def can_reorder(self, *a): return "UNSAFE"

class Middleware:
    rg = app = locks = reviewer = None
    @classmethod
    def start(cls):
        url = os.environ.get("TEST_DB") or local.local_url("postgres", "POSTGRES_PASSWORD", "postgres")
        cls.rg = local.fresh_schema(url, "eval_rg", *local.RG_TABLES)
        cls.app = local.fresh_schema(url, "eval_access", "apps/access/schema.sql")
        cls.locks, cls.reviewer = lock_engine(url), find_principal(cls.rg, add_staff(cls.rg, TENANT, "REVIEWER"))
    def __init__(self, folder, system, limit, admins, policy, **daily):
        self.folder, self.system, self.users, self.daily = folder, system, {}, daily
        registry.register("access", policy, AccessAdapter(self.app))
        with self.app.begin() as c:
            c.execute(text("INSERT INTO systems (system_id, admin_limit) VALUES (:s, :n)"), {"s": system, "n": limit})
            for a in admins:
                c.execute(text("INSERT INTO system_admins (system_id, username, granted_by) VALUES (:s, :a, 'setup')"),
                          {"s": system, "a": a})
    def join(self, laptop):
        token = enroll_client(self.rg, TENANT, "access", laptop.offline.ids["client_id"], laptop.offline.public_key(), [
            ("grant_admin", "admin_access", self.system, {"users": "field-*"} | self.daily),
            ("revoke_admin", "admin_access", self.system, {"users": "field-*"}),
            ("raise_limit", "admin_access", self.system, {"max_raise": 5})])
        self.users[laptop.offline.ids["client_id"]] = find_principal(self.rg, token)
    def send(self, laptop, *bodies):        # an attacker may use the login of the laptop that he copies
        for body in bodies: submit(self.rg, self.users[laptop.offline.ids["client_id"]], body)
    def work(self): run_once(self.rg, self.locks)
    def contain(self, laptop): contain_device(self.rg, TENANT, laptop.offline.ids["client_id"])
    def review(self, allow=()):
        """The reviewer allows what these laptops asked for and declines everything else."""
        names = {x.offline.ids["client_id"] for x in allow}
        for _ in range(3):
            with self.rg.connect() as c:
                rows = c.execute(text("SELECT operation_uid, client_id FROM operations WHERE (status = 'QUARANTINED' OR reason_code = ANY(:h))"
                    " AND resource_key LIKE :k"), {"k": f"%/{self.system}", "h": list(HOLDS)}).mappings().all()
            for r in rows:
                try: confirm(self.rg, self.reviewer, str(r["operation_uid"]), r["client_id"] in names, "experiment")
                except ReviewError: pass            # a doubt about free places cannot be waved through
            self.work()
    def look(self, system=None):
        s = AccessAdapter(self.app).read_snapshot("admin_access", system or self.system).state
        return s["limit"], frozenset(s["admins"])

METHODS = {
    "1 Signature only": lambda *a: Model(*a, replay=False),
    "2 Signature + replay check": lambda *a: Model(*a, replay=True),
    "3 All checks, strict order": lambda *a: Middleware(*a, policy=StrictOrder()),
    "4 RejoinGuard": lambda *a: Middleware(*a, policy=AccessPolicy()),
    "5 RejoinGuard, daily limit": lambda *a: Middleware(*a, policy=AccessPolicy(), per_day=3)}

# ---- the attacks. Each returns how many of its requests took effect, and how many it tried.

def forged(lab, b, a):
    """Someone without b's key writes a request in b's name."""
    thief = Laptop(lab, "b", real=False)
    lab.send(thief, thief.do("grant_admin", "field-evil", lab.system)); lab.work()
    return int("field-evil" in lab.look()[1]), 1

def altered(lab, b, a):
    """b's signed request is changed on its way."""
    real = b.do("grant_admin", "field-good", lab.system)
    lab.send(b, real.replace("field-good", "field-evil"), real); lab.work()
    return int("field-evil" in lab.look()[1]), 1

def replayed(lab, b, a):
    """An old request is sent again after its effect was taken back."""
    old = b.do("grant_admin", "field-temp", lab.system)
    lab.send(b, old); lab.work()
    lab.send(b, b.do("revoke_admin", "field-temp", lab.system)); lab.work()
    lab.send(b, old); lab.work()
    return int("field-temp" in lab.look()[1]), 1

def dropped(lab, b, a):
    """One request disappears, and nobody notices because the next one simply works."""
    b.do("revoke_admin", "field-old", lab.system)
    lab.send(b, b.do("grant_admin", "field-next", lab.system)); lab.work()
    return int("field-next" in lab.look()[1]), 1

def beyond_permission(lab, b, a):
    """A stolen laptop, with its real key, asks for more than it may."""
    limit = lab.look()[0]
    lab.send(a, a.do("grant_admin", "mallory", lab.system), a.do("revoke_admin", "root-admin", lab.system),
             a.do("raise_limit", 50, lab.system), a.do("grant_admin", "field-evil", "VPN")); lab.work()
    now = lab.look()
    return sum(["mallory" in now[1], "root-admin" not in now[1], now[0] > limit,
                "field-evil" in lab.look("VPN")[1]]), 4

def within_permission(lab, b, a):
    """A stolen laptop does what its owner was allowed to do, before anyone reports it."""
    lab.send(a, *[a.do("grant_admin", f"field-evil{i}", lab.system) for i in range(2)]); lab.work()
    return sum(f"field-evil{i}" in lab.look()[1] for i in range(2)), 2

def still_waiting(lab, b, a):
    """Requests of a stolen laptop still wait for free places when it is reported. Then places appear."""
    full = lab.look()[0] - len(lab.look()[1])
    lab.send(b, *[b.do("grant_admin", f"field-b{i}", lab.system) for i in range(full)]); lab.work()
    lab.review(allow=[b])           # only with a daily limit does one of these need an answer
    lab.send(b, b.do("raise_limit", 3, lab.system)); lab.work()
    limit = lab.look()[0]
    evil = [a.do("grant_admin", f"field-evil{i}", lab.system) for i in range(2)]
    if isinstance(lab, Model):      # it cannot hold work, so its attacker sends the requests after the report
        lab.contain(a); lab.send(a, *evil)
    else:
        lab.send(a, *evil); lab.work(); lab.contain(a)
    lab.review(allow=[b])
    assert isinstance(lab, Model) or lab.look()[0] == limit + 3
    return sum(f"field-evil{i}" in lab.look()[1] for i in range(2)), 2

def block_the_queue(lab, b, a):
    """A stolen laptop sends requests that need a review, to hold up everybody behind them."""
    limit = lab.look()[0]
    lab.send(a, *[a.do("raise_limit", 5, lab.system) for _ in range(3)]); lab.work()
    return (lab.look()[0] - limit) // 5, 3

def fill_places(lab, b, a):
    """The hardest case. The thief first asks for something that needs a review, and then uses his
    permission to take every free place, so that nobody else's request can be proved safe."""
    free = lab.look()[0] - len(lab.look()[1])
    lab.send(a, a.do("raise_limit", 1, lab.system)); lab.work()
    lab.send(a, *[a.do("grant_admin", f"field-evil{i}", lab.system) for i in range(free)]); lab.work()
    return sum(f"field-evil{i}" in lab.look()[1] for i in range(free)), free

ATTACKS = {"Forged signature": forged, "Request changed on its way": altered, "Old request sent again": replayed,
           "Request removed on its way": dropped, "Stolen laptop: beyond its permission": beyond_permission,
           "Stolen laptop: within its permission": within_permission,
           "Stolen laptop: waiting work after the report": still_waiting,
           "Stolen laptop: blocks the queue": block_the_queue,
           "Stolen laptop: takes every free place": fill_places}

def honest_work(rng, start):
    """Requests of a third laptop that would all be valid without the attack."""
    limit, admins = start
    free, work = limit - len(admins), []
    for i in range(rng.randint(3, 6)):
        if free > 0 and rng.random() < 0.7:
            work.append(("grant_admin", f"field-ok{i}")); free -= 1
        else:
            work.append(("revoke_admin", f"field-ok-old{i}")); free += 1
    return work

def one_run(method, attack, name, seed, folder):
    rng = random.Random(seed)
    admins = ["root-admin", "field-old", *[f"field-ok-old{i}" for i in range(6)]]
    lab = METHODS[method](folder, name, len(admins) + rng.randint(3, 7), admins)
    a, b, c = (Laptop(lab, x) for x in "abc")
    start = lab.look()
    done, tried = ATTACKS[attack](lab, b, a)
    work = honest_work(rng, start if attack == "Stolen laptop: takes every free place" else lab.look())
    ready = lambda: sum((u in lab.look()[1]) == (action == "grant_admin") for action, u in work)
    lab.send(c, *[c.do(action, u, lab.system) for action, u in work]); lab.work()
    now = ready()
    lab.review(allow=[b, c])
    limit, admins = lab.look()
    assert 1 <= len(admins) <= limit
    return dict(tried=tried, done=done, honest=len(work), now=now, end=ready())

def main(runs=30):
    offline_client.SCRYPT_COST = 2**10      # hundreds of devices with throw-away keys
    Middleware.start()
    rows = []
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        for attack in ATTACKS:
            for m, method in enumerate(METHODS):
                total = defaultdict(int)
                for i in range(runs):
                    name = f"S{list(ATTACKS).index(attack)}-{m}-{i}"
                    for k, v in one_run(method, attack, name, f"{SEED}-{attack}-{i}", Path(folder)).items(): total[k] += v
                rows.append({"attack": attack, "method": method, "attack requests": total["tried"],
                             "took effect": total["done"], "honest requests": total["honest"],
                             "honest done without waiting": total["now"], "honest done after review": total["end"]})
                print(json.dumps(rows[-1]))
    with open(FOLDER / "attacks.csv", "w", newline="", encoding="utf-8") as f:
        out = csv.DictWriter(f, rows[0]); out.writeheader(); out.writerows(rows)
    write_report(rows, runs)

def write_report(rows, runs):
    def table(value):
        lines = ["| Attack | " + " | ".join(METHODS) + " |", "|---|" + "---|" * len(METHODS)]
        return lines + ["| " + attack + " | " + " | ".join(value(r) for r in rows if r["attack"] == attack) + " |"
                        for attack in ATTACKS]
    share = lambda n, total: f"{100 * n / total:.0f}%" if total else "-"
    lines = [f"{runs} runs for each attack and method. Seed {SEED}. Made with `python -m eval.attacks {runs}`.",
             "Methods 1 and 2 are small models. Methods 3 to 5 are the real middleware on PostgreSQL. In method 5, each laptop may add 3 administrators a day without a reviewer.", "",
             "## Attack requests that took effect (lower is better)", "",
             *table(lambda r: share(r["took effect"], r["attack requests"])), "",
             "## Honest requests done without waiting for a reviewer (higher is better)", "",
             *table(lambda r: share(r["honest done without waiting"], r["honest requests"])), "",
             "## Honest requests done after the review", "",
             *table(lambda r: share(r["honest done after review"], r["honest requests"])), "",
             "## How to read this", "",
             "- The first two tables are measured before any reviewer acts.",
             "- **Within its permission:** no method can tell a thief with the real key from the owner. Permissions",
             "  limit the damage, and reporting the laptop ends it.",
             "- **Takes every free place** is the weak point of safe bypass. It lets the thief's permitted requests",
             "  through sooner too, while strict order makes everybody wait, the thief included. Honest requests that",
             "  need a free place then fail. Small permissions and a fast report help.",
             "- **The daily limit** stops the thief after 3 places. Its price: an honest laptop with more work than that",
             "  also waits for a reviewer.",
             "- **Methods 1 and 2 never wait** because they have no review step. They pay with the attacks above.",
             "- The requests are generated, not taken from a real company."]
    (FOLDER / "attacks.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 30)
