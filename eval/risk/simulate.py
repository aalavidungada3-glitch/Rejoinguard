"""Plays the requests of a data set once more, with a daily limit, a score, or both. It decides every request
again, because a held or declined request changes what the later ones find.

The order of the checks is the one of intake/placement.py. The holds begin in week 5. The reviewer needs 15 minutes
to 6 hours, is always right, and reports a stolen device with the first answer about it."""
import random
from collections import defaultdict
from datetime import timedelta
from functools import partial
from types import SimpleNamespace
from typing import Callable, NamedTuple
from eval.risk.features import DAY, History
from eval.risk.generate import Replay, operation
from eval.risk.train import late
from rejoinguard.intake.placement import CLIENT_QUOTA

class Method(NamedTuple):
    name: str
    limit: Callable = lambda device: None       # device -> how many new administrators a day, for each system
    marks: Callable = lambda e, signals: False  # (event, its signals or None) -> does the score hold it?
    before_queue: bool = True

def review_time(n) -> timedelta:
    """The same for request n in every method."""
    return timedelta(hours=random.Random(f"review-{n}").uniform(0.25, 6))

class Defended(Replay):
    def __init__(self, data, method, active=None):
        """active: from when the holds work. Default: week 5."""
        super().__init__(data.systems)
        self.method, self.history = method, History()
        self.active = active or (lambda at: late(data, at))
        self.line = defaultdict(list)       # (device, item) -> requests without a queue place, in order
        self.lines_of = defaultdict(dict)   # item -> its keys in self.line, in order of the first request
        self.free = defaultdict(list)       # (device, item) -> when its committed free grants were admitted
        self.reported = set()
        for n, e in enumerate(data.events):
            self.later(e.at, partial(self.arrive, n, e))

    def arrive(self, n, e, at) -> None:
        row = SimpleNamespace(n=n, event=e, at=at, is_attack=e.is_attack, op=operation(n, e), evidence=[], signals=None, status="VALIDATED",
                              decided_at=None, held=False, marked=False, allowed=False, asked=False)
        self.rows.append(row)
        if e.is_attack and e.device in self.reported:
            row.status, row.decided_at = "REFUSED", at      # its key is revoked: it never joins the chain
            return
        if self.active(at):
            row.signals = self.history.signals(e)
            row.marked = bool(self.method.marks(e, row.signals))
        self.history.add(e._replace(status="VALIDATED", decided_at=None))
        self.line[e.device, e.item].append(row)
        self.lines_of[e.item][e.device, e.item] = True
        self.settle(at, e.item)

    def settle(self, at, item) -> None:
        moved = True
        while moved:
            while self.decide_one(at, item): pass
            moved = any([self.release(at, key) for key in self.lines_of[item] if self.line[key]])

    def release(self, at, key) -> bool:
        """Gives a queue place to the requests of one line that may have one."""
        blocked, moved = False, False
        for row in [*self.line[key]]:
            answer = "PASS" if row.allowed else self.hold(row, key)
            if answer == "HOLD" and not row.held:
                row.held = True
                self.ask(at, row)
            undecided = [x for x in self.queue[key[1]] if x.event.device == key[0]]
            if blocked or answer == "WAIT" or (answer == "HOLD" and self.method.before_queue) or len(undecided) >= CLIENT_QUOTA:
                blocked = True
                continue
            self.line[key].remove(row)
            self.queue[key[1]].append(row)
            if row.event.action == "raise_limit" and not (row.held and not row.allowed):
                self.ask(at, row)
            moved = True
        return moved

    def hold(self, row, key) -> str:
        if row.held or row.marked: return "HOLD"
        limit = self.method.limit(key[0])
        if limit is None or row.event.action != "grant_admin" or not self.active(row.at): return "PASS"
        used = sum(at > row.at - DAY for at in self.free[key])
        if used >= limit: return "HOLD"
        undecided = sum(x.event.device == key[0] and x.event.action == "grant_admin" and not x.held for x in self.queue[key[1]])
        return "WAIT" if used + undecided >= limit else "PASS"

    def ask(self, at, row) -> None:
        row.asked = True
        self.later(at + review_time(row.n), partial(self.answer, row))

    def answer(self, row, at) -> None:
        if row.decided_at: return
        if row.is_attack:
            return self.report(at, row.event.device)
        waits_in_queue = row in self.queue[row.event.item]
        if row.held: row.allowed = True
        if waits_in_queue:          # in the queue, one answer covers the hold and the content
            row.evidence.append({"kind": "CONFIRMATION", "finding": "SATISFIED"})
        self.settle(at, row.event.item)

    def report(self, at, device) -> None:
        """The key is revoked. The reviewer declines everything of the thief that is still undecided."""
        self.reported.add(device)
        items = set()
        for places in (self.line, self.queue):
            for key, rows in places.items():
                for row in [x for x in rows if x.is_attack and x.event.device == device]:
                    rows.remove(row)
                    row.status, row.decided_at = "REJECTED", at
                    items.add(row.event.item)
        for item in sorted(items): self.settle(at, item)

    def judge(self, row, snap, ahead) -> str:
        outcome = super().judge(row, snap, ahead)
        return "UNKNOWN" if outcome == "PASS" and row.held and not row.allowed else outcome

    def ended(self, row) -> None:
        if row.status != "COMMITTED": return
        now = self.clock
        self.history.commit(row.event, now)
        if row.event.action == "grant_admin" and not row.held:
            self.free[row.event.device, row.event.item].append(row.at)

def play(data, method, active=None) -> list:
    """One row for each event of the data set, in the same order."""
    world = Defended(data, method, active)
    world.run()
    assert all(r.decided_at for r in world.rows), "something waits for ever"
    return world.rows
