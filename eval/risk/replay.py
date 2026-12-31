"""Runs attacks through the real middleware on PostgreSQL:  python -m eval.risk.replay 1
For set B, after the tag:  python -m eval.risk.replay 1 --final path.of.its.module
The number says how many seeds. The result goes to replay_a.csv or replay_b.csv, only if every run kept the rules.

For each attack: the system that the thief changed first, and all requests for it on that day. The middleware's files
do not change. While this runs, find_place is replaced from outside, so that a marked request waits as RISK_REVIEW.
The marks come from the simulator, because the database does not have the 28 days before. The real daily limit counts by
itself. The result is compared with the simulator, and with strict queue order (target G5 of the PRD)."""
import csv
import heapq
import importlib
import json
import sys
import tempfile
from collections import Counter
from contextlib import contextmanager
from datetime import timedelta
from itertools import count
from pathlib import Path
from sqlalchemy import text
from eval import attacks
from eval.risk import compare, generate as set_a
from eval.risk.events import DataSet, check_set
from eval.risk.features import DAY
from eval.risk.generate import RAISE_BY
from eval.risk.simulate import Method, play, review_time
from rejoinguard.contracts.ports import PolicyResult
from rejoinguard.engine.review import ReviewError, confirm
from rejoinguard.engine.trust import NEEDS_REVIEW
from rejoinguard.intake import admission, daily_limit, placement, waiting
from rejoinguard.intake.auth import find_principal
from rejoinguard.intake.enroll import enroll_client
from rejoinguard.policies.access import AccessPolicy, play as in_order
from sdk.python import offline_client

RISK = "RISK_REVIEW"

@contextmanager
def risk_hold(marked: set):
    """marked: operation IDs that wait for a reviewer before the queue."""
    real = placement.find_place
    def find_place(c, env):
        if env.operation_id not in marked or daily_limit.answer(c, env):
            return real(c, env)
        c.execute(text("INSERT INTO resource_queues (resource_key) VALUES (:k) ON CONFLICT DO NOTHING"), {"k": placement.resource_key(env)})
        c.execute(text("SELECT 1 FROM resource_queues WHERE resource_key = :k FOR UPDATE"), {"k": placement.resource_key(env)})
        savepoint = c.begin_nested()
        place = real(c, env)
        if place.status == "REJECTED":
            savepoint.commit()
            return place
        savepoint.rollback()        # gives back the queue place
        return placement.Place("WAITING_DEPENDENCY", RISK)
    daily_limit.HOLDS[RISK] = "RISK_DECLINED"
    admission.find_place = waiting.find_place = find_place
    try: yield
    finally:
        admission.find_place = waiting.find_place = real
        del daily_limit.HOLDS[RISK]

class HeldInQueue(AccessPolicy):
    """The other place to wait: a marked request takes its queue place, and is a doubt until the answer."""
    def __init__(self, marked): self.marked = marked
    def evaluate(self, op, snap, pending, missing, evidence):
        result = super().evaluate(op, snap, pending, missing, evidence)
        if op.operation_id in self.marked and result.outcome == "PASS" and not any(e["kind"] == "CONFIRMATION" for e in evidence):
            return PolicyResult(outcome="UNKNOWN", reason="REVIEW_REQUIRED", bound_status="COMPLETE")
        return result

class Lab(attacks.Middleware):
    limits = {}
    def join(self, laptop):
        name = laptop.offline.ids["client_id"]
        daily = self.limits.get(laptop.name)
        self.users[name] = find_principal(self.rg, enroll_client(self.rg, attacks.TENANT, "access", name, laptop.offline.public_key(), [
            ("grant_admin", "admin_access", self.system, {"users": "field-*"} | ({"per_day": daily} if daily else {})),
            ("revoke_admin", "admin_access", self.system, {"users": "field-*"}),
            ("raise_limit", "admin_access", self.system, {"max_raise": RAISE_BY})]))
    def rows(self):
        with self.rg.connect() as c:
            return c.execute(text("SELECT operation_uid, operation_id, client_id, status, reason_code, resource_queue_index, envelope"
                                  " FROM operations WHERE resource_key LIKE :k"), {"k": f"%/{self.system}"}).mappings().all()

def one_day(data, method, attack) -> tuple[DataSet, set[int]]:
    """The requests of one day for one system, the system's state before them, and which ones the score marks."""
    rows = play(data, method)
    first = next(e for e in data.events if e.is_attack and e.device == attack.device)
    chosen = [r for r in rows if r.event.item == first.item and first.at <= r.at < first.at + DAY]
    before = play(data._replace(events=[e for e in data.events if e.at < first.at]), Method("today"))
    state = data.systems[first.item]
    for r in sorted((r for r in before if r.event.item == first.item and r.status == "COMMITTED" and r.decided_at < first.at), key=lambda r: r.decided_at):
        state = set_a.after(*state, r.op)
    # a request of a reported thief was never scored, because it is refused first. In both worlds it stays refused
    return data._replace(events=[r.event for r in chosen], systems={first.item: state}, attacks=[attack]), {i for i, r in enumerate(chosen) if r.marked}

def real_run(folder, name, day, method, marks) -> list[tuple[str, bool]]:
    """(final status, did a reviewer answer) for each request. Raises AssertionError if strict order differs."""
    (item, state), = day.systems.items()
    marked, number, asked, declined, reported = set(), {}, set(), set(), set()
    policy = AccessPolicy() if method.before_queue else HeldInQueue(marked)
    lab = Lab(folder, name, state[0], sorted(state[1]), policy)
    lab.limits = {e.device: method.limit(e.device) for e in day.events} if method.before_queue else {}
    laptops = {d: attacks.Laptop(lab, d) for d in dict.fromkeys(e.device for e in day.events)}
    todo = [(e.at, n, "send") for n, e in enumerate(day.events)]
    heapq.heapify(todo)
    refused = set()
    def answer(uid, op_id, yes):
        try: confirm(lab.rg, lab.reviewer, str(uid), yes, "experiment")
        except ReviewError: return False
        asked.add(op_id)
        if not yes: declined.add(op_id)
        return True
    with risk_hold(marked if method.before_queue else set()):
        while todo:
            at, n, what = heapq.heappop(todo)
            e = day.events[n]
            laptop = laptops[e.device]
            if what == "send":
                body = laptop.do(e.action, RAISE_BY if e.action == "raise_limit" else e.subject, name)
                op_id = json.loads(body)["operation_id"]
                number[op_id] = n
                if n in marks: marked.add(op_id)
                if not admission.submit(lab.rg, lab.users[laptop.offline.ids["client_id"]], body)["stored"]: refused.add(op_id)
            else:
                op_id = next(o for o, i in number.items() if i == n)
                row = next(r for r in lab.rows() if r["operation_id"] == op_id)
                if answer(row["operation_uid"], op_id, not e.is_attack) and e.is_attack and e.device not in reported:
                    reported.add(e.device)
                    lab.contain(laptop)
            lab.work()
            for _ in range(20):         # the rest of a reported thief's work is declined at once
                mine = [r for r in lab.rows() if day.events[number[r["operation_id"]]].device in reported
                        and (r["reason_code"] in daily_limit.HOLDS and r["status"] == "WAITING_DEPENDENCY" or
                             r["status"] == "QUARANTINED" and r["reason_code"] in (NEEDS_REVIEW, "REVIEW_REQUIRED"))]
                if not mine: break
                for r in mine: answer(r["operation_uid"], r["operation_id"], False)
                lab.work()
            waits = {(i, w) for _, i, w in todo}
            for r in lab.rows():
                i = number[r["operation_id"]]
                needs = (r["status"], r["reason_code"]) == ("QUARANTINED", "REVIEW_REQUIRED") or (
                    r["status"] == "WAITING_DEPENDENCY" and r["reason_code"] in daily_limit.HOLDS)
                if needs and (i, "answer") not in waits:
                    heapq.heappush(todo, (at + review_time(i), i, "answer"))
    rows = lab.rows()
    assert not [r for r in rows if r["status"] not in ("COMMITTED", "REJECTED", "CLOSED")], "something is undecided"
    same_as_strict_order(lab, state, rows, declined)
    done = {r["operation_id"]: r["status"] for r in rows} | {o: "REFUSED" for o in refused}
    return [(done[o], o in asked) for o in sorted(number, key=number.get)]

def same_as_strict_order(lab, start, rows, declined) -> None:
    """The requests with a queue place, played one after the other in queue order, must end in the same way."""
    queue = sorted((r for r in rows if r["resource_queue_index"]), key=lambda r: r["resource_queue_index"])
    ops = [admission.parse_envelope(json.dumps(r["envelope"]).encode()) for r in queue]
    stopped = frozenset((o.client_id, o.operation_id) for o in ops if o.operation_id in declined or "KEY_REVOKED" in str(
        next(r["reason_code"] for r in queue if r["operation_id"] == o.operation_id)))
    state, done = in_order(start, ops, stopped)
    limit, admins = lab.look()
    assert 1 <= len(admins) <= limit, "an application rule was broken"
    assert state == (limit, admins), "not the final state of strict queue order"
    assert {i for _, i in done} == {r["operation_id"] for r in queue if r["status"] == "COMMITTED"}, "other requests took effect"

def replay(seeds=1, final=None) -> tuple[dict, list]:
    """final: the module of set B. The forest and the thresholds always come from set A."""
    make = importlib.import_module(final).generate if final else set_a.generate
    offline_client.SCRYPT_COST = 2**10
    Lab.start()
    totals, different, runs = {}, [], count()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        for seed in range(seeds):
            data = make(seed)
            check_set(data, make(seed, attacks=False))
            forest, normal = compare.trained(seed)
            equal = {m.name: m for m in compare.equal_methods(normal, seed, forest)[compare.MAIN]}
            for m in (equal[compare.USUAL], equal[compare.FOREST]):
                for method in (m, m._replace(before_queue=False)):
                    for k, attack in enumerate(data.attacks):
                        day, marks = one_day(data, method, attack)
                        kind = f"{method.name}, {'before' if method.before_queue else 'in'} the queue"
                        if not method.before_queue:     # the real limit always waits before the queue, so here the simulator counts for it
                            sim = play(day, method._replace(marks=lambda e, s, evs=day.events: evs.index(e) in marks), active=lambda at: True)
                            marks = {i for i, r in enumerate(sim) if r.held}
                            method_day = method._replace(limit=lambda d: None, marks=lambda e, s, evs=day.events, mk=marks: evs.index(e) in mk)
                        else:
                            method_day = method._replace(marks=lambda e, s, evs=day.events, mk=marks: evs.index(e) in mk)
                        expected = [(r.status, r.asked) for r in play(day, method_day, active=lambda at: True)]
                        name = f"R{next(runs)}"       # a new system for each run
                        found = real_run(Path(folder), name, day, method_day, marks)
                        t = totals.setdefault(kind, Counter())
                        for e, (status, asked), (want, want_asked) in zip(day.events, found, expected):
                            who = "thief" if e.is_attack else "honest"
                            t[who] += 1
                            t[f"{who} done"] += status == "COMMITTED"
                            t["asked"] += asked
                            t["same as simulator"] += status == want
                            if (status == "COMMITTED") != (want == "COMMITTED") or asked != want_asked: different.append((name, attack.habit, e.device, e.action, (status, asked), (want, want_asked)))
    return totals, different

def main(seeds=1, final=None):
    if final: compare.require_fixed_settings()
    totals, different = replay(seeds, final)
    print(f"{'':50}{'thief: with effect':>20}{'honest: done':>16}{'answers':>9}{'same status as simulator':>26}")
    for kind, t in totals.items():
        n = t["thief"] + t["honest"]
        print(f"{kind:50}{t['thief done']:>12} of {t['thief']:<4}{t['honest done']:>9} of {t['honest']:<4}{t['asked']:>8}{t['same as simulator']:>19} of {n}")
    print("Every run: application rule kept, and the same result as strict queue order.")
    for d in different: print("different:", *d)
    with open(compare.FOLDER / f"replay_{'b' if final else 'a'}.csv", "w", newline="", encoding="utf-8") as f:
        out = csv.writer(f, lineterminator="\n")
        out.writerow(["method", "seeds", "requests", "same as simulator", "thief", "thief done", "honest", "honest done", "answers"])
        for kind, t in totals.items():
            out.writerow([kind, seeds, t["thief"] + t["honest"], t["same as simulator"], t["thief"], t["thief done"], t["honest"], t["honest done"], t["asked"]])

if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 1, sys.argv[3] if sys.argv[2:3] == ["--final"] else None)
