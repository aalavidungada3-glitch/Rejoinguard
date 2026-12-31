"""Data set A: 60 devices, 8 weeks, four roles, five attack habits:  python -m eval.risk.generate 10

First the honest work is planned, then everything is played again with the thieves in it. So for one seed,
generate(seed, attacks=False) has the same honest requests, for the measures of a normal day.

The last ten devices are stolen in weeks 5 to 8, two for each habit. Each block of ten devices has all four
roles, so "the first 40, the next 10, the last 10" is a fair split.

The status of a request is what today's RejoinGuard would decide, without a daily limit or a score. The real
AccessPolicy decides, but not the real queue: there is no limit of three undecided requests. A method that
holds requests changes the outcomes, so compare.py must decide them again, from `systems`."""
import heapq
import random
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import NamedTuple
from eval.risk.events import Event
from rejoinguard.contracts.ports import Snapshot
from rejoinguard.policies.access import AccessPolicy, after

START = datetime(2027, 1, 4, tzinfo=timezone.utc)       # a Monday
WEEKS, WEEKS_BEFORE_ATTACKS = 8, 4
BLOCK = ["help desk"] * 3 + ["system owner"] * 3 + ["new staff"] * 2 + ["field worker"] * 2
BLOCKS, SYSTEMS, STAFF = 6, 30, 300
RAISE_BY = 2            # every raise_limit asks for this many. An event has no field for it
HABITS = ("fast filling", "one or two a day", "copies the owner", "remove then add", "many systems")
HOUR, DAY = timedelta(hours=1), timedelta(days=1)
POLICY = AccessPolicy()

class Attack(NamedTuple):
    device: str
    habit: str
    at: datetime        # the theft. The owner's own requests end here

class DataSet(NamedTuple):
    start: datetime
    events: list[Event]
    devices: dict[str, str]                     # name -> role
    allowed: dict[str, list[str]]               # name -> the systems it may change
    systems: dict[str, tuple[int, frozenset]]   # name -> (limit, administrators) at the start
    attacks: list[Attack]

class Request(NamedTuple):
    at: datetime
    device: str
    action: str
    item: str
    subject: str | None
    answer_after: timedelta | None = None       # how long the reviewer needs. Only raise_limit is reviewed

class Replay:
    """Plays requests against the application's rules, with the queue and the safe bypass."""
    def __init__(self, systems):
        self.now, self.rows, self.queue = dict(systems), [], defaultdict(list)
        self.heap, self.n = [], 0

    def later(self, at, do) -> None:
        self.n += 1
        heapq.heappush(self.heap, (at, self.n, do))

    def run(self) -> None:
        while self.heap:
            at, _, do = heapq.heappop(self.heap)
            do(at)

    def submit(self, at, r: Request, is_attack=False) -> None:
        payload = {"by": RAISE_BY} if r.action == "raise_limit" else {"user": r.subject}
        row = SimpleNamespace(at=at, request=r, is_attack=is_attack, status="VALIDATED", decided_at=None, evidence=[],
                              op=SimpleNamespace(client_id=r.device, operation_id=str(len(self.rows)), action=r.action,
                                                 resource_type="admin_access", payload=payload,
                                                 declared_dependencies=[], client_precondition_version=None))
        self.rows.append(row)
        self.queue[r.item].append(row)
        if r.answer_after:
            finding = "NOT_SATISFIED" if is_attack else "SATISFIED"         # this reviewer is always right
            def answer(at):
                row.evidence.append({"kind": "CONFIRMATION", "finding": finding})
                self.settle(at, r.item)
            self.later(at + r.answer_after, answer)
        self.settle(at, r.item)

    def settle(self, at, item) -> None:
        while self.decide_one(at, item): pass

    def decide_one(self, at, item) -> bool:
        """Like the engine: judge in queue order, and let one pass only if that is safe."""
        queue, (limit, admins) = self.queue[item], self.now[item]
        snap = Snapshot(version=0, state={"limit": limit, "admins": sorted(admins)})
        for i, row in enumerate(queue):
            ahead = [x.op for x in queue[:i]]
            outcome = POLICY.evaluate(row.op, snap, ahead, [], row.evidence).outcome
            if outcome == "PASS" and (not ahead or POLICY.can_reorder(ahead, row.op, snap) == "SAFE"):
                self.now[item], row.status = after(limit, admins, row.op), "COMMITTED"
            elif outcome == "FAIL": row.status = "REJECTED"
            else: continue
            row.decided_at = at
            del queue[i]
            return True
        return False

    def events(self) -> list[Event]:
        return [Event(x.at, x.request.device, x.request.action, x.request.item, x.request.subject, x.status,
                      x.is_attack, x.decided_at) for x in self.rows]

# ---- honest work

PEOPLE = (1, 1, 1, 1, 2, 3)         # how many people one visit to a system is about
PER_DAY = {"help desk": (2, 4.5), "system owner": (0.8, 2), "new staff": (0.4, 0.8), "field worker": (1.5, 3)}
WEEKEND = {"help desk": 0.1, "system owner": 0, "new staff": 0, "field worker": 0.1}

class Office:
    """The company: who may change what, and what each device does on its own."""
    def __init__(self, rng):
        self.rng = rng
        # thieves invent names from the same list, so the spelling of a name tells nothing
        self.fresh = iter([f"field-{n}" for n in rng.sample(range(10_000, 100_000), 20_000)])
        self.staff = [next(self.fresh) for _ in range(STAFF)]
        self.systems, self.added = {}, {}
        for i in range(SYSTEMS):
            limit = rng.randint(14, 26)
            people = rng.sample(self.staff, round(limit * rng.uniform(0.45, 0.7)))
            self.systems[f"sys-{i + 1:02}"] = limit, frozenset(["root-admin", *people])
        names = [*self.systems]
        roles = [r for _ in range(BLOCKS) for r in rng.sample(BLOCK, len(BLOCK))]
        self.devices = {f"dev-{i + 1:02}": r for i, r in enumerate(roles)}
        owned = iter([*names, *rng.sample(names, 2 * roles.count("system owner") - SYSTEMS)])   # each has an owner
        self.allowed = {}
        for d, role in self.devices.items():
            count = {"help desk": rng.randint(8, 10), "new staff": 5, "field worker": rng.randint(3, 4)}
            self.allowed[d] = [next(owned), next(owned)] if role == "system owner" else rng.sample(names, count[role])
        self.liking = {d: [rng.uniform(0.3, 1) for _ in s] for d, s in self.allowed.items()}
        self.offline = {d: self.trips() if r == "field worker" else [] for d, r in self.devices.items()}
        self.outbox, self.last_sent, self.sent = defaultdict(list), {}, []

    def trips(self) -> list[tuple[datetime, datetime]]:
        at, out = START, []
        while at < START + WEEKS * 7 * DAY:
            leaves = at + self.rng.uniform(4, 30) * HOUR
            at = leaves + self.rng.uniform(12, 72) * HOUR
            out.append((leaves, at))
        return out

    def plan(self) -> list[Request]:
        """All honest requests, in the order in which the server admits them."""
        world = Replay(self.systems)
        for d, role in self.devices.items():
            rate = self.rng.uniform(*PER_DAY[role]) * len(PEOPLE) / sum(PEOPLE)
            meeting_day = self.rng.randrange(5)
            for day in range(WEEKS * 7):
                today = START + day * DAY
                if role == "new staff" and day % 7 == meeting_day:
                    world.later(today + self.rng.uniform(9, 11) * HOUR, lambda at, d=d: self.new_group(world, at, d))
                busy = rate * (WEEKEND[role] if day % 7 > 4 else 1)
                hour = 8.0
                while busy and (hour := hour + self.rng.expovariate(busy / 10)) < 18:
                    world.later(today + hour * HOUR, lambda at, d=d: self.visit(world, at, d))
        world.run()
        return self.sent

    def visit(self, world, at, d) -> None:
        item = self.rng.choices(self.allowed[d], self.liking[d])[0]
        limit, admins = world.now[item]
        if self.devices[d] == "system owner" and limit - len(admins) <= 1 and not world.queue[item]:
            return self.send(world, at, d, "raise_limit", item, None)
        chance = min(max(0.5 + 1.5 * (0.7 - len(admins) / limit), 0.1), 0.9)     # systems stay neither full nor empty
        action = "grant_admin" if self.rng.random() < chance else "revoke_admin"
        for _ in range(self.rng.choice(PEOPLE)):
            user = self.somebody(world, at, d, action, item)
            if user: self.send(world, at, d, action, item, user)

    def new_group(self, world, at, d) -> None:
        """Once a week, new people start. Each needs one or two systems."""
        systems = self.rng.sample(self.allowed[d], 2)
        for _ in range(self.rng.randint(3, 7)):
            user = next(self.fresh)
            self.staff.append(user)
            for item in self.rng.sample(systems, self.rng.choice((1, 1, 2))):
                if self.room(world, d, item): self.send(world, at, d, "grant_admin", item, user)

    def room(self, world, d, item) -> bool:
        limit, admins = world.now[item]
        return len(admins) + sum((r.item, r.action) == (item, "grant_admin") for r in self.outbox[d]) < limit

    def somebody(self, world, at, d, action, item) -> str | None:
        """A user for whom this makes sense, as far as this device knows."""
        admins = world.now[item][1]
        mine = {r.subject for r in self.outbox[d] if r.item == item}
        if action == "grant_admin":
            if not self.room(world, d, item): return None
            if self.rng.random() < 0.08:
                self.staff.append(next(self.fresh))
                return self.staff[-1]
            return self.rng.choice([u for u in self.staff if u not in admins and u not in mine])
        people = sorted(admins - mine - {"root-admin"})
        old = [u for u in people if at - self.added.get((item, u), START - 30 * DAY) > 3 * DAY]
        if old and self.rng.random() < 0.9: people = old        # the others are corrections of a mistake
        return self.rng.choice(people) if people else None

    def send(self, world, at, d, action, item, user) -> None:
        back = next((end for leaves, end in self.offline[d] if leaves <= at < end), at)
        arrives = max(back, self.last_sent.get(d, back)) + timedelta(seconds=2)
        self.last_sent[d] = arrives
        r = Request(arrives, d, action, item, user, self.rng.uniform(0.25, 6) * HOUR if action == "raise_limit" else None)
        self.outbox[d].append(r)
        if action == "grant_admin": self.added[item, user] = arrives
        def deliver(at):
            self.outbox[d].remove(r)
            self.sent.append(r)
            world.submit(at, r)
        world.later(arrives, deliver)

# ---- thieves. Each step is (time, action, item, where the name comes from), and picks the name when its time comes

def steps(rng, office, honest, a: Attack):
    systems, at = rng.sample(office.allowed[a.device], len(office.allowed[a.device])), a.at
    if a.habit == "fast filling":               # the attack "takes every free place" of eval/attacks.py
        yield at, "raise_limit", systems[0], None
        for _ in range(40):                     # more than any system has free. Full ones are skipped
            at += timedelta(seconds=rng.uniform(3, 10))
            yield at, "grant_admin", systems[0], "invented"
    elif a.habit == "one or two a day":
        for day in range(rng.randint(8, 12)):
            for _ in range(rng.randint(1, 2)):
                yield a.at + day * DAY + rng.uniform(0, 20) * HOUR, "grant_admin", rng.choice(systems), "invented"
    elif a.habit == "copies the owner":         # the owner's last week once more
        for r in honest:
            if r.device == a.device and a.at - 7 * DAY <= r.at < a.at:
                yield r.at + 7 * DAY, r.action, r.item, "owner's"
    elif a.habit == "remove then add":
        for i in range(rng.randint(4, 6)):
            for action in ("revoke_admin", "grant_admin"):
                at += timedelta(seconds=rng.uniform(20, 90))
                yield at, action, systems[i % 2], "invented"
    elif a.habit == "many systems":
        for item in systems:
            for _ in range(rng.randint(1, 2)):
                at += timedelta(minutes=rng.uniform(2, 20))
                yield at, "grant_admin", item, "invented"

def add_thief(rng, office, honest, world, a: Attack) -> None:
    own = sorted({r.subject for r in honest if r.device == a.device and r.at < a.at and r.subject})
    def act(at, action, item, names):
        limit, admins = world.now[item]
        if names == "owner's" and action == "grant_admin" and len(admins) >= limit:
            action = "revoke_admin"         # keeps the usual rate, where no place is free
        if action == "raise_limit":
            user, wait = None, rng.uniform(0.25, 6) * HOUR
        elif action == "revoke_admin":
            people = sorted(admins - {"root-admin"})
            user, wait = rng.choice([u for u in people if names == "owner's" and u in own] or people), None
        else:
            if len(admins) >= limit: return
            known = [u for u in own if u not in admins] if names == "owner's" else []
            user, wait = rng.choice(known) if known else next(office.fresh), None
        world.submit(at, Request(at, a.device, action, item, user, wait), is_attack=True)
    for at, *what in steps(rng, office, honest, a):
        world.later(at, lambda at, what=what: act(at, *what))

def choose_attacks(rng, office) -> list[Attack]:
    """Two devices for each habit. "Many systems" needs a device that may change many: a help desk."""
    stolen = [*office.devices][-10:]
    many = rng.sample([d for d in stolen if office.devices[d] == "help desk"], 2)
    others = rng.sample([d for d in stolen if d not in many], 8)
    habits = [h for h in HABITS if h != "many systems" for _ in range(2)]
    first = START + WEEKS_BEFORE_ATTACKS * 7 * DAY
    return [Attack(d, h, first + rng.uniform(1, 15) * DAY)
            for d, h in zip(many + others, ["many systems"] * 2 + habits)]

def generate(seed, attacks=True) -> DataSet:
    office = Office(random.Random(f"A-{seed}"))
    honest = office.plan()
    rng, world = random.Random(f"A-{seed}-thieves"), Replay(office.systems)
    stolen = choose_attacks(rng, office) if attacks else []
    theft = {a.device: a.at for a in stolen}
    for r in honest:
        if r.device not in theft or r.at < theft[r.device]:
            world.later(r.at, lambda at, r=r: world.submit(at, r))
    for a in stolen:
        add_thief(rng, office, honest, world, a)
    world.run()
    return DataSet(START, world.events(), office.devices, office.allowed, office.systems, stolen)

def over_limit(events, per_day=3) -> set[int]:
    """Which requests a daily limit holds, if the reviewer allows them all: those do not count (D15).
    Only for administrators that are added, as in section 16 of the PRD."""
    held, free = set(), defaultdict(list)
    for i, e in enumerate(events):
        if e.action != "grant_admin" or e.status != "COMMITTED": continue
        used = free[e.device, e.item]
        if sum(at > e.at - DAY for at in used) >= per_day: held.add(i)
        else: used.append(e.at)
    return held

def main(seeds=10):
    total, honest, reviewed = Counter(), 0, Counter()
    for seed in range(seeds):
        data, normal = generate(seed), generate(seed, attacks=False).events
        habit = {a.device: a.habit for a in data.attacks}
        for e in data.events:
            total[habit[e.device] if e.is_attack else data.devices[e.device], e.status] += 1
        honest += len(normal)
        raises = {i for i, e in enumerate(normal) if e.action == "raise_limit"}
        reviewed["no limit"] += len(raises)
        for n in (2, 3, 4): reviewed[f"limit {n}"] += len(raises | over_limit(normal, n))
    print(f"Data set A, {seeds} seeds, total of all seeds")
    print(f"{'':18}{'requests':>10}{'committed':>11}{'rejected':>10}")
    for who in [*PER_DAY, *HABITS]:
        print(f"{who:18}{sum(n for (w, _), n in total.items() if w == who):>10}{total[who, 'COMMITTED']:>11}{total[who, 'REJECTED']:>10}")
    print("Normal requests that need a reviewer: " + ", ".join(f"{k} {n / honest:.1%}" for k, n in reviewed.items()))

if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 10)
