"""The eight signals of a request, from what the server knew when the request arrived.

Three readings of the PRD, which the SQL version of stage 4 must share:
- same_today counts the earlier requests. The "+ 1" in vs_usual stands for this one. items_today and
  share_today include this request, so a share always has something to divide by.
- The daily average divides by the days since the device's oldest counted request, from 1 to 28. Dividing
  by 28 from the first day would make every new device look unusually busy.
- "Never" (new_item, new_name) means never, not only in the last 28 days.

python -m eval.risk.features 10     compares honest and attack requests of data set A, for 10 seeds"""
import heapq
import statistics
import sys
from collections import Counter, defaultdict, deque
from datetime import timedelta
from typing import NamedTuple
from eval.risk.events import check

DAY, HISTORY, ENOUGH = timedelta(days=1), timedelta(days=28), 20

class Signals(NamedTuple):
    same_today: int
    vs_usual: float
    items_today: int
    new_item: int
    action_share: float
    new_name: int | None        # None: the request has no user name
    undoes_other: int | None
    share_today: float

SIGNALS = Signals._fields

class LastDay:
    """Counts requests by a key, over the last 24 hours. Running counts, because a busy LANL server has thousands."""
    def __init__(self): self.order, self.count = deque(), Counter()
    def add(self, at, key) -> None:
        self.order.append((at, key))
        self.count[key] += 1
    def until(self, now):
        while self.order and self.order[0][0] <= now - DAY:
            key = self.order.popleft()[1]
            self.count[key] -= 1
            if not self.count[key]: del self.count[key]
        return self

class History:
    """Give it the requests in admission order: signals(e) first, then add(e)."""
    def __init__(self):
        self.now, self.n = None, 0
        self.device_day, self.item_day = defaultdict(LastDay), defaultdict(LastDay)   # all requests, 24 hours
        self.past, self.actions = defaultdict(list), defaultdict(Counter)           # committed ones, 28 days
        self.changed, self.names, self.last = set(), set(), {}                      # committed ones, for ever
        self.undecided = []

    def signals(self, e) -> Signals | None:
        """None: this device has too little history for a score."""
        self._move_to(e.at)
        past, actions = self.past[e.device], self.actions[e.device]
        while past and past[0][0] <= e.at - HISTORY:
            actions[heapq.heappop(past)[2]] -= 1
        if len(past) < ENOUGH:
            return None
        mine, here = self.device_day[e.device].until(e.at).count, self.item_day[e.item].until(e.at)
        same = mine[e.action, e.item]
        days = min(max((e.at - past[0][0]) / DAY, 1), HISTORY / DAY)
        return Signals(
            same_today=same,
            vs_usual=(same + 1) / (actions[e.action] / days + 1),
            items_today=len({item for _, item in mine} | {e.item}),
            new_item=int((e.device, e.item) not in self.changed),
            action_share=actions[e.action] / len(past),
            new_name=None if e.subject is None else int(e.subject not in self.names),
            undoes_other=None if e.subject is None else self._undoes_other(e),
            share_today=(here.count[e.device] + 1) / (len(here.order) + 1))

    def add(self, e) -> None:
        self._move_to(e.at)
        self.device_day[e.device].add(e.at, (e.action, e.item))
        self.item_day[e.item].add(e.at, e.device)
        if e.status == "COMMITTED": self.commit(e, e.decided_at or e.at)

    def commit(self, e, at) -> None:
        """For a request that was added with an open status, when it takes effect."""
        self.n += 1         # keeps the order of requests that were decided at the same moment
        heapq.heappush(self.undecided, (at, self.n, e))
        self._move_to(self.now)

    def _move_to(self, now) -> None:
        if self.now and now < self.now:
            raise ValueError("requests must come in admission order")
        self.now = now
        while self.undecided and self.undecided[0][0] <= now:
            _, n, e = heapq.heappop(self.undecided)
            heapq.heappush(self.past[e.device], (e.at, n, e.action))
            self.actions[e.device][e.action] += 1
            self.changed.add((e.device, e.item))
            if e.subject is not None:
                self.names.add(e.subject)
                self.last[e.item, e.subject] = e

    def _undoes_other(self, e) -> int:
        """Another action on the same user, after another device's recent change, takes that change back."""
        last = self.last.get((e.item, e.subject))
        return int(last is not None and last.device != e.device and last.action != e.action
                   and last.at > e.at - DAY)

def table(events) -> list[Signals | None]:
    """One row for each event, in the same order."""
    check(events)
    history, rows = History(), []
    for e in events:
        rows.append(history.signals(e))
        history.add(e)
    return rows

def main(seeds=10):
    from eval.risk.generate import WEEKS_BEFORE_ATTACKS, generate
    groups, missing = defaultdict(list), Counter()
    for seed in range(seeds):
        data = generate(seed)
        habit = {a.device: a.habit for a in data.attacks}
        for e, row in zip(data.events, table(data.events)):
            if e.at < data.start + timedelta(weeks=WEEKS_BEFORE_ATTACKS): continue
            name = habit[e.device] if e.is_attack else "honest"
            if row is None: missing[name] += 1
            else: groups[name].append(row)
    print(f"Data set A, weeks 5 to 8, {seeds} seeds. Mean of each signal; empty values are left out.")
    print(f"{'':18}{'rows':>7}{'no score':>10}" + "".join(f"{s:>14}" for s in SIGNALS))
    for name in sorted(groups, key=lambda g: (g != "honest", g)):
        rows = groups[name]
        means = [statistics.fmean(v for v in column if v is not None) for column in zip(*rows)]
        none = missing[name] / (missing[name] + len(rows))
        print(f"{name:18}{len(rows):>7}{none:>10.0%}" + "".join(f"{m:>14.2f}" for m in means))

if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 10)
