"""Data set B: 60 laptops of an invented hospital group, 8 weeks, with thieves in weeks 5 to 8.

Everything here is made up. The numbers are judgements about how such work usually looks, not measurements, and none of
them was adjusted to the result of any model or rule.

How it works: every person is a small process that wakes up at chosen times, looks at the administrator lists as they
are at that moment, and sends a request. First the honest company is simulated alone. Then the thefts are added: the
owner's requests end, the thief's begin, and everybody else's stay exactly the same.
"""
import heapq
from datetime import datetime, timedelta, timezone
from math import exp
from random import Random

from eval.risk.events import Attack, DataSet, Event

# One fixed zone without clock changes, so office hours stay office hours. The start is a Monday.
START = datetime(2026, 9, 7, tzinfo=timezone(timedelta(hours=2)))
DAY = 24 * 60.0             # all times inside this file are minutes after START
END = 56 * DAY
HOLIDAY = 26                # one public holiday, a Friday: only shift and on-call staff work

# Five roles of a hospital group. None of them is a role of set A.
#   count:   more people work near the wards than in central teams
#   rate:    typical requests on a working day, before follow-up work such as removing temporary access
#   systems: how many systems the laptop may change (fewest, most)
#   remove:  share of ordinary tasks that remove somebody
#   enlarge: chance to ask for a higher limit when a system is full. Otherwise they make room or give up
ROLES = {
    "ward-coordinator": dict(count=19, rate=1.9, systems=(3, 5), remove=0.40, enlarge=0.15),
    "release-engineer": dict(count=12, rate=1.3, systems=(4, 8), remove=0.25, enlarge=0.45),
    "partner-office":   dict(count=11, rate=0.9, systems=(3, 6), remove=0.35, enlarge=0.30),
    "duty-engineer":    dict(count=12, rate=0.7, systems=(6, 11), remove=0.35, enlarge=0.50),
    "access-auditor":   dict(count=6,  rate=0.5, systems=(9, 15), remove=0.85, enlarge=0.05),
}

# 22 systems: a few large shared ones and many small ones, as in most organisations. The number is the usual limit.
SYSTEMS = {
    "patient-index": 40, "ward-roster": 36, "lab-results": 30, "pharmacy-stock": 28, "imaging-archive": 26,
    "theatre-planning": 22, "meal-orders": 18, "bed-board": 24, "blood-bank": 14, "sterile-supply": 14,
    "door-access": 20, "nurse-call": 16, "fleet-booking": 12, "waste-tracking": 10, "visitor-wifi": 16,
    "billing-export": 14, "research-vault": 12, "device-repair": 16, "staff-training": 20, "outpatient-queue": 22,
    "interface-broker": 12, "print-service": 14,
}

SURNAMES = ("abeln adeyemi alvsted baranek bexley birgisson castellan chaudry corvino dahlke delacroix demirci dragan "
            "eastwick eklund farrugia fenwick galvao gerritsen goswami halloran haugen hossain iversen jankovic jarvela "
            "kallio kessler kowalik lachance lindqvist lombardi macrae marchetti mbeki molnar nakano navarro novotny "
            "oduya okonkwo ostberg pacheco petrides quigley rahimi rasmussen rosario sadler sandoval sorensen szabo "
            "takeda tavares thorne ulrich vandamme varga vesely whitlock wojcik yilmaz zanetti zeller").split()
FIRMS = ["medtek", "norrlab", "cablex", "stericon", "axisoft", "helpario"]
SERVICES = ["backup", "sync", "monitor", "patching", "reports", "scanner", "gateway", "archive", "labels", "batch"]


def poisson(r, mean):
    """Knuth's method. The means here are small."""
    count, left = 0, r.random()
    stop = exp(-mean)
    while left > stop:
        count += 1
        left *= r.random()
    return count


def staff_name(r):
    """Staff: surname, dot, initial, and sometimes a digit because the plain name was taken."""
    return f"field-{r.choice(SURNAMES)}.{r.choice('abcdefghijklmnoprstvw')}{r.choice(['', '', '', '2', '3'])}"


class World:
    """The administrator lists, the clock, and everybody who is waiting for a time."""

    def __init__(self, systems):
        self.limit = {name: limit for name, (limit, _) in systems.items()}
        self.admins = {name: set(admins) for name, (_, admins) in systems.items()}
        self.events, self.queue, self.turn, self.now = [], [], 0, 0.0

    def start(self, process):
        """A process yields the time at which it wants to continue."""
        at = next(process, None)
        if at is not None and at < END:
            self.turn += 1
            heapq.heappush(self.queue, (max(at, self.now), self.turn, process))

    def run(self):
        while self.queue:
            self.now, _, process = heapq.heappop(self.queue)
            self.start(process)

    def full(self, item):
        return len(self.admins[item]) >= self.limit[item]

    def present(self, item):
        """Everybody who can be removed, sorted so that a choice is the same in every process."""
        return sorted(self.admins[item] - {"root-admin"})

    def send(self, device, action, item, subject=None, thief=False):
        at = START + timedelta(milliseconds=round(self.now * 60_000))
        self.apply(Event(at, device, action, item, subject, "COMMITTED", thief))

    def apply(self, e):
        """A request that makes no sense is still recorded, but it changes nothing."""
        self.events.append(e)
        if e.action == "raise_limit":
            self.limit[e.item] += 2
        elif e.action == "revoke_admin" and e.subject != "root-admin":
            self.admins[e.item].discard(e.subject)
        elif e.action == "grant_admin" and not self.full(e.item):
            self.admins[e.item].add(e.subject)


# ---------------------------------------------------------------- the company

def company(seed):
    """The people, systems and laptops at the start."""
    r = Random(f"set-b/{seed}/company")
    staff = set()
    while len(staff) < 460:
        staff.add(staff_name(r))
    staff = sorted(staff)
    r.shuffle(staff)
    # Most accounts are known from the start. The last 60 are new staff, who join through all 8 weeks.
    known, joining = staff[:400], staff[400:]
    joined = {name: r.uniform(0, END) for name in joining}

    systems = {}
    for name, usual in SYSTEMS.items():
        limit = max(6, usual + r.randint(-3, 3))
        # Lists in use are rarely empty and rarely full: 50% to 85% of the places are taken.
        people = r.sample(known, round(limit * r.uniform(0.50, 0.85)) - 1)
        systems[name] = (limit, frozenset(["root-admin", *people]))

    # Numbers from a shared stock list, so neither the name nor the order of a laptop shows its role.
    roles = [role for role, about in ROLES.items() for _ in range(about["count"])]
    r.shuffle(roles)
    devices = {f"nb-{number:04d}": role for number, role in zip(sorted(r.sample(range(100, 2400), 60)), roles)}

    allowed, people = {}, {}
    for device, role in devices.items():
        # Large systems need more caretakers, so they are more often among a laptop's systems.
        pool, chosen = list(SYSTEMS), []
        for _ in range(r.randint(*ROLES[role]["systems"])):
            item = r.choices(pool, [SYSTEMS[s] ** 0.5 for s in pool])[0]
            pool.remove(item)
            chosen.append(item)
        allowed[device] = chosen
        people[device] = Person(seed, device, role, chosen, known, joined)
    return systems, devices, allowed, people


class Person:
    """An honest owner, with habits that stay the same for all 8 weeks."""

    def __init__(self, seed, device, role, systems, known, joined):
        r = self.r = Random(f"set-b/{seed}/owner/{device}")
        self.device, self.role, self.about, self.known, self.joined = device, role, ROLES[role], known, joined
        # Colleagues in the same role differ a lot: the busy ones do about three times the work of the quiet ones.
        self.rate = self.about["rate"] * r.lognormvariate(0, 0.4)
        # People use one or two systems most of the time and the others now and then.
        self.weight = {s: 1 / (rank + 1) ** 1.1 for rank, s in enumerate(systems)}
        # One person in six takes over an extra system in the middle of the period and did not touch it before.
        self.later = {systems[-1]: r.uniform(14, 45) * DAY} if r.random() < 1 / 6 else {}
        # Everybody mostly deals with the same colleagues.
        self.circle = r.sample(known, r.randint(18, 40))
        self.circle += [name for name in sorted(joined) if r.random() < 0.10]
        # One person in three is away for 3 to 10 days.
        away = r.uniform(0, 50) if r.random() < 1 / 3 else 99
        self.away = (away, away + r.uniform(3, 10))
        # Some places have bad reception. Requests made there arrive together when the laptop is online again.
        self.offline = r.choice([0.02, 0.02, 0.05, 0.10, 0.30])
        self.early = r.random() < 0.5           # which shift comes first
        self.duty = r.randrange(4)              # which week of four is on-call

    def hours(self, day):
        """The working hours of a day in minutes, or None on a free day."""
        r, week, weekday = self.r, day // 7, day % 7
        if self.away[0] <= day < self.away[1]:
            return None
        if self.role == "ward-coordinator":
            # Wards never close. Early and late shifts change each week, with about five working days in seven.
            if r.random() > 5 / 7:
                return None
            return (6 * 60, 14.5 * 60) if (week % 2 == 0) == self.early else (13.5 * 60, 22 * 60)
        if self.role == "duty-engineer" and week % 4 == self.duty:
            return (0, DAY)                     # on call day and night, also at the weekend
        if weekday >= 5 or day == HOLIDAY:
            return None
        return (7.5 * 60 + r.uniform(0, 90), 16 * 60 + r.uniform(0, 120))

    def days(self, world):
        """The whole 8 weeks of one person."""
        r = self.r
        next_review, next_project = r.uniform(1, 12), r.uniform(0, 14)
        for day in range(56):
            hours = self.hours(day)
            if not hours:
                continue
            rate = self.rate
            if self.role == "duty-engineer" and hours == (0, DAY):
                rate *= 3.5                     # the on-call week brings most of the work
            # Good and bad days: demand varies more than pure chance would give.
            count = poisson(r, rate * r.lognormvariate(-0.15, 0.55))
            for at in self.sittings(day, hours, count):
                yield at
                self.task(world)
            if self.role == "access-auditor" and day >= next_review:
                # Every one to three weeks an auditor goes through several lists and removes what is out of date.
                world.start(self.review(world, day * DAY + r.uniform(hours[0], hours[1] - 120)))
                next_review = day + r.uniform(6, 20)
            if self.role == "partner-office" and day >= next_project:
                # Outside companies come with projects: all their accounts at once, and all away at the end.
                world.start(self.project(world, day * DAY + r.uniform(hours[0], hours[1] - 90)))
                next_project = day + r.uniform(7, 24)

    def sittings(self, day, hours, count):
        """People do small tasks in one or two sittings and not spread evenly over the day."""
        r, times = self.r, []
        starts = [r.uniform(hours[0], hours[1] - 30) for _ in range(r.choice([1, 2, 2, 3]))]
        for _ in range(count):
            times.append(min(r.choice(starts) + r.expovariate(1 / 12), hours[1]))
        if times and r.random() < self.offline:
            # Without a network everything waits, then arrives within seconds.
            back = min(max(times) + r.uniform(10, 240), DAY - 5)
            times = [back + i * r.uniform(0.02, 0.2) for i in range(count)]
        return sorted(day * DAY + t for t in times)

    def system(self, world):
        usable = [s for s in self.weight if world.now >= self.later.get(s, 0)]
        return self.r.choices(usable, [self.weight[s] for s in usable])[0]

    def somebody(self, world, item):
        """A colleague who has no access to this system yet: usually from the own circle."""
        r = self.r
        pool = self.circle if r.random() < 0.8 else self.known + sorted(self.joined)
        free = [n for n in pool if n not in world.admins[item] and self.joined.get(n, 0) <= world.now]
        return r.choice(free) if free else None

    def task(self, world):
        """One ordinary task."""
        r, item = self.r, self.system(world)
        present = world.present(item)
        if present and r.random() < 0.012:
            # Mistakes happen: asking for somebody who already has access.
            world.send(self.device, "grant_admin", item, r.choice(present))
            return
        # People tidy up more when a list is nearly full, and hardly at all when it is nearly empty.
        use = len(world.admins[item]) / world.limit[item]
        remove = self.about["remove"] + (0.25 if use > 0.85 else -0.25 if use < 0.4 else 0)
        if present and r.random() < remove:
            # Usually somebody they know, otherwise anybody on the list.
            mine = [n for n in present if n in self.circle]
            name = r.choice(mine if mine and r.random() < 0.6 else present)
            world.send(self.device, "revoke_admin", item, name)
            if r.random() < 0.20:
                # A successor takes over the job: remove one, add another a little later.
                world.start(self.add_soon(world, item))
        elif not world.full(item):
            self.add(world, item)
        elif r.random() < self.about["enlarge"]:
            world.send(self.device, "raise_limit", item)
            world.start(self.add_soon(world, item))
        elif present and r.random() < 0.6:
            world.send(self.device, "revoke_admin", item, r.choice(present))
            world.start(self.add_soon(world, item))
        # Otherwise they give up for today and send nothing.

    def add(self, world, item):
        r = self.r
        if self.role == "release-engineer" and r.random() < 0.15:
            name = f"field-svc_{r.choice(SERVICES)}-{r.randint(1, 4)}"      # an account for a program, not a person
            if name in world.admins[item]:
                return
        else:
            name = self.somebody(world, item)
        if not name:
            return
        world.send(self.device, "grant_admin", item, name)
        # Temporary access is normal around a release or a fault at night, and rare elsewhere.
        if r.random() < {"release-engineer": 0.55, "duty-engineer": 0.45}.get(self.role, 0.08):
            world.start(self.take_back(world, item, name))

    def add_soon(self, world, item):
        yield world.now + self.r.uniform(0.5, 25)
        if not world.full(item):
            self.add(world, item)

    def take_back(self, world, item, name):
        """Temporary access ends after hours or a few days. One time in eight it is forgotten."""
        r = self.r
        if r.random() < 1 / 8:
            return
        yield self.awake(world.now + r.choice([r.uniform(60, 480), r.uniform(900, 1800), r.uniform(1, 4) * DAY]))
        if name in world.admins[item]:
            world.send(self.device, "revoke_admin", item, name)

    def awake(self, at):
        """Nobody tidies up at night or at the weekend, unless on call or on shift: then it waits for the morning."""
        day, minute = int(at // DAY), at % DAY
        if minute < 7 * 60 or minute > 20 * 60:
            day, minute = day + (minute > 20 * 60), 7.5 * 60 + self.r.uniform(0, 150)
        if self.role != "ward-coordinator":
            while day % 7 >= 5:
                day += 1
        while self.away[0] <= day < self.away[1]:
            day += 1
        return day * DAY + minute

    def review(self, world, at):
        r = self.r
        for item in r.sample(list(self.weight), r.randint(2, min(5, len(self.weight)))):
            yield at
            present = world.present(item)
            # 5% to 20% of a list is out of date.
            for name in r.sample(present, min(len(present), max(1, round(len(present) * r.uniform(0.05, 0.20))))):
                if name in world.admins[item]:
                    world.send(self.device, "revoke_admin", item, name)
                yield world.now + r.uniform(0.4, 5)
            at = world.now + r.uniform(3, 25)

    def project(self, world, at):
        r, item = self.r, self.system(world)
        firm, first = r.choice(FIRMS), r.randint(1, 80)
        names = [f"field-ext-{firm}-{first + i:02d}" for i in range(r.randint(2, 7))]
        added = []
        for name in names:
            yield at
            if world.full(item):
                if r.random() > self.about["enlarge"] * 2:
                    break                       # no place: the rest of the firm shares the accounts it has
                world.send(self.device, "raise_limit", item)
                yield world.now + r.uniform(0.5, 6)
            if name not in world.admins[item] and not world.full(item):
                world.send(self.device, "grant_admin", item, name)
                added.append(name)
            at = world.now + r.uniform(0.5, 9)
        yield self.awake(world.now + r.uniform(5, 30) * DAY)
        for name in added:
            if name in world.admins[item]:
                world.send(self.device, "revoke_admin", item, name)
            yield world.now + r.uniform(0.4, 5)


# ---------------------------------------------------------------- the thieves

class Thief:
    """Somebody with an unlocked laptop. He sees the same lists as the owner and may change the same systems."""

    def __init__(self, seed, device, at, habit, systems, owner, past):
        self.r = Random(f"set-b/{seed}/thief/{device}")
        self.device, self.at, self.habit, self.systems, self.owner, self.past = device, at, habit, systems, owner, past
        # He tidies nothing and does not know which systems matter here, so his favourites are not the owner's.
        self.order = self.r.sample(systems, len(systems))
        self.own = []

    def begin(self):
        """From a few minutes to some hours pass before he has looked around."""
        return self.at + min(self.r.lognormvariate(3.6, 1.1), 10 * 60)

    def account(self, world, item):
        """A name for an account that he controls. He often uses the same one on several systems."""
        r = self.r
        again = [n for n in self.own if n not in world.admins[item]]
        if again and r.random() < 0.35:
            return r.choice(again)
        while True:
            kind = r.random()
            if kind < 0.50:
                name = staff_name(r)                        # invented, in the style he sees in the lists
            elif kind < 0.75:
                name = r.choice(self.owner.known)           # a real colleague whose password he also has
            elif kind < 0.90:
                name = r.choice(self.owner.known) + r.choice("2347")        # looks like a real colleague
            else:
                name = f"field-svc_{r.choice(SERVICES)}-{r.randint(5, 9)}"  # looks like a program
            if name not in world.admins[item]:
                self.own.append(name)
                return name

    def add(self, world, item):
        world.send(self.device, "grant_admin", item, self.account(world, item), True)

    def remove(self, world, item):
        """He takes away real administrators, never his own accounts."""
        names = [n for n in world.present(item) if n not in self.own]
        if names:
            world.send(self.device, "revoke_admin", item, self.r.choice(names), True)
        return bool(names)

    def enlarge(self, world, item):
        world.send(self.device, "raise_limit", item, None, True)

    def daytime(self, day):
        """A careful thief works when others work."""
        return day * DAY + self.r.uniform(8 * 60, 18 * 60)

    def fast_filling(self, world):
        """Takes all free places of one system, sometimes of a second and third, before anybody reports the loss."""
        r = self.r
        yield self.begin()
        if r.random() < 0.4:
            self.enlarge(world, self.order[0])              # some first ask for more room
            yield world.now + r.uniform(0.2, 3)
        pace = r.uniform(0.15, 2.5)                         # a script or typing by hand
        for item in self.order[:r.choice([1, 1, 2, 3])]:
            self.add(world, item)
            while not world.full(item):
                yield world.now + r.expovariate(1 / pace) + 0.05
                self.add(world, item)
            yield world.now + r.uniform(1, 20)

    def slow(self, world):
        """One or two requests a day. Works only where the loss stays unnoticed: 5 to 14 days, for example a holiday."""
        r = self.r
        last = int(self.at // DAY) + r.randint(5, 14)
        places = self.order[:r.randint(1, 3)]
        yield self.begin()
        self.add(world, r.choice(places))
        for day in range(int(self.at // DAY) + 1, last + 1):
            for at in sorted(self.daytime(day) for _ in range(r.choice([1, 1, 2]))):
                yield at
                item = r.choice(places)
                if world.full(item):
                    # Full: he makes room in one of the two possible ways and adds on a later day.
                    self.enlarge(world, item) if r.random() < 0.5 else self.remove(world, item)
                else:
                    self.add(world, item)

    def copying(self, world):
        """Reads the owner's earlier requests and does the same: same days, hours, systems, actions and mostly names.

        About one added name in three is his own. The rest is cover.
        """
        r = self.r
        first = self.at - r.randint(1, 2) * 7 * DAY         # he repeats the owner's last one or two weeks
        length = r.uniform(3, 10) * DAY
        script = [(t, e) for t, e in self.past if first <= t < min(first + length, self.at)]
        script = script or self.past[-3:]                   # the owner was away: copy the last things that were done
        yield self.begin()
        self.add(world, script[0][1].item if script else self.order[0])
        for t, e in script:
            # The same time of day, a little moved.
            yield max(world.now + r.uniform(0.3, 5), self.at + (t - first) + r.gauss(0, 20))
            if e.action == "raise_limit":
                self.enlarge(world, e.item)
            elif e.action == "revoke_admin":
                self.remove(world, e.item)
            elif r.random() < 1 / 3:
                self.add(world, e.item)
            else:
                names = [n for n in self.owner.circle if n not in world.admins[e.item]]
                name = r.choice(names) if names else self.account(world, e.item)
                world.send(self.device, "grant_admin", e.item, name, True)

    def swapping(self, world):
        """Removes a real administrator and puts an own account in the free place. The length of the list stays."""
        r = self.r
        yield self.begin()
        for item in self.order[:r.choice([1, 2, 2, 3])]:
            for _ in range(r.randint(2, 6)):
                if self.remove(world, item):
                    yield world.now + r.uniform(0.2, 8)
                self.add(world, item)
                yield world.now + r.lognormvariate(2.5, 1.2)        # mostly minutes, sometimes hours
            yield world.now + r.uniform(5, 600)

    def small_steps(self, world):
        """One to three requests on each system he can reach, within hours or two days. No single list looks odd."""
        r = self.r
        yield self.begin()
        gap = r.choice([r.uniform(3, 30), r.uniform(60, 300)])
        for item in self.order:
            for _ in range(r.choice([1, 1, 2, 3])):
                if world.full(item) and r.random() < 0.5:
                    self.enlarge(world, item)
                else:
                    self.add(world, item)
                yield world.now + r.expovariate(1 / gap) + 0.2

    def room_first(self, world):
        """Own addition. Raises the limit several times and uses the new room over the next days."""
        r, item = self.r, self.order[0]
        yield self.begin()
        for _ in range(r.randint(2, 5)):
            self.enlarge(world, item)
            yield world.now + r.uniform(0.3, 40)
        for _ in range(r.randint(3, 9)):
            yield world.now + r.uniform(20, 900)
            self.add(world, item)

    def locking_out(self, world):
        """Own addition. Wants to do damage: removes the real administrators, so that nobody can repair things."""
        r = self.r
        yield self.begin()
        self.add(world, self.order[0])                      # one account of his own, to stay inside
        for item in self.order[:r.randint(1, 3)]:
            for _ in range(r.randint(3, 12)):
                yield world.now + r.expovariate(1 / 3) + 0.1
                if not self.remove(world, item):
                    break


HABITS = {
    "fast filling": Thief.fast_filling, "one or two a day": Thief.slow, "copying the owner": Thief.copying,
    "remove then add": Thief.swapping, "small steps on many systems": Thief.small_steps,
    "more room first": Thief.room_first, "locking out": Thief.locking_out,
}


def thefts(seed, devices, allowed, people, honest):
    """14 thefts, two for each habit. Far more than in real life, but fewer would say little about each habit."""
    r = Random(f"set-b/{seed}/thefts")
    thieves, left = [], sorted(devices)
    for habit in [*HABITS] * 2:
        # Any laptop can be stolen, whatever its role. "Many systems" needs a laptop with at least four.
        device = r.choice([d for d in left if habit != "small steps on many systems" or len(allowed[d]) >= 4])
        left.remove(device)
        # Any moment of weeks 5 to 8, day or night. Not the last day, so that the thief has time to begin.
        at = r.uniform(28, 55) * DAY
        past = [((e.at - START) / timedelta(minutes=1), e) for e in honest if e.device == device]
        past = [(t, e) for t, e in past if t < at]
        thieves.append(Thief(seed, device, at, habit, allowed[device], people[device], past))
    return thieves


def generate(seed, attacks=True) -> DataSet:
    systems, devices, allowed, people = company(seed)
    world = World(systems)
    for person in people.values():
        world.start(person.days(world))
    world.run()
    honest = world.events
    if not attacks:
        return DataSet(START, honest, devices, allowed, systems, [])

    thieves = thefts(seed, devices, allowed, people, honest)
    stolen = {t.device: START + timedelta(minutes=t.at) for t in thieves}
    kept = [e for e in honest if e.device not in stolen or e.at < stolen[e.device]]

    def replay(world):
        """The others do not know about the theft, so they send exactly what they would have sent."""
        for e in kept:
            yield (e.at - START) / timedelta(minutes=1)
            world.apply(e)

    world = World(systems)
    world.start(replay(world))
    for thief in thieves:
        world.start(HABITS[thief.habit](thief, world))
    world.run()
    found = sorted((Attack(t.device, t.habit, stolen[t.device]) for t in thieves), key=lambda a: a.at)
    return DataSet(START, sorted(world.events, key=lambda e: e.at), devices, allowed, systems, found)
