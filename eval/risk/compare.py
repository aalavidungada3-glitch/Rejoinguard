"""Compares the plain rules with the risk model at the same review work:  python -m eval.risk.compare

On data set A this is the first test, not the decision. Set B decides (section 8 of the PRD). For that, its module
needs a function like the one in generate.py, generate(seed, attacks=True) -> DataSet:
  python -m eval.risk.compare --final path.of.its.module
The model and all thresholds still come from set A. This refuses to run before the tag risk-settings-fixed exists."""
import csv
import importlib
import os
import random
import statistics
import subprocess
import sys
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from datetime import timedelta
from pathlib import Path
from typing import NamedTuple
from eval.risk import generate as set_a
from eval.risk.events import check_set
from eval.risk.features import DAY
from eval.risk.simulate import Method, play
from eval.risk.train import fit, late, mix, parts, threshold, training_rows

FOLDER, SEEDS, TARGETS, MAIN = Path(__file__).parent, 10, (0.08, 0.10, 0.15), 0.10
AT_ONCE = timedelta(minutes=1)      # the shortest review takes 15 minutes
FOREST, RANDOM, MIX, USUAL, ALONE = ("Limit 3 + forest", "Limit 3 + random marks", "Plain: mix of 2 and 3",
                                     "Plain: limit 3 + vs_usual", "Forest alone")
EQUAL = (MIX, USUAL, RANDOM, FOREST, ALONE)     # must need the same review work. The other methods show only their cost

class Decision(NamedTuple):
    attack: str | None      # the stolen device, or None for an honest request
    status: str
    at_once: bool           # took effect without waiting for a reviewer
    asked: bool             # a reviewer had to answer, for any reason
    held: bool              # by the limit or the score

# ---- measures

def share(rows, what) -> float: return sum(map(what, rows)) / len(rows) if rows else float("nan")

def before_first_hold(rows) -> float:
    """How many requests of a thief were taken before the first one was held, on average for each thief."""
    thieves = defaultdict(list)
    for r in rows: thieves[r.attack].append(r)
    return statistics.fmean(next((i for i, r in enumerate(t) if r.held), sum(r.status != "REFUSED" for r in t)) for t in thieves.values())

def measures(during_attack, normal_day) -> dict[str, float]:
    thief = [r for r in during_attack if r.attack]
    honest = [r for r in during_attack if not r.attack]
    done = lambda r: r.status == "COMMITTED"
    return {"thief: with effect": share(thief, done),
            "attack: honest at once": share(honest, lambda r: r.at_once),
            "attack: honest after review": share(honest, done),
            "normal: at once": share(normal_day, lambda r: r.at_once),
            "normal: review work": share(normal_day, lambda r: r.asked),
            "attack: review work": share(during_attack, lambda r: r.asked),
            "thief: held": share(thief, lambda r: r.held),
            "thief: before first hold": before_first_hold(thief)}

def interval(values, seed=0, runs=10_000) -> tuple[float, float, float]:
    """The mean, and its 95% bootstrap interval. One value for each seed."""
    rng = random.Random(seed)
    means = sorted(statistics.fmean(rng.choices(values, k=len(values))) for _ in range(runs))
    return statistics.fmean(values), means[int(runs * 0.025)], means[int(runs * 0.975) - 1]

# ---- which requests count

def attacked(data) -> set[int]:
    """The thieves' requests, and the honest ones for the same system from the first of them until a day after the last.
    Taken from the requests as they were sent, so the same requests count for every method."""
    windows = {}
    for e in data.events:
        if e.is_attack: windows.setdefault((e.device, e.item), [e.at, e.at])[1] = e.at
    return {i for i, e in enumerate(data.events) if e.is_attack or any(
        item == e.item and first <= e.at <= last + DAY for (_, item), (first, last) in windows.items())}

def decisions(rows, chosen) -> list[Decision]:
    return [Decision(r.event.device if r.is_attack else None, r.status, r.status == "COMMITTED" and r.decided_at - r.at <= AT_ONCE,
                     r.asked, r.held) for i, r in enumerate(rows) if i in chosen]

def normal_days(data, devices) -> set[int]:
    return {i for i, e in enumerate(data.events) if e.device in devices and late(data, e.at)}

# ---- methods

def limit(n): return lambda device: n
def chance(seed, n) -> float: return random.Random(f"{seed}-{n}").random()
def above(score, cut): return lambda e, s: s is not None and score(e, s) > cut

def fixed_methods() -> list[Method]:
    return [Method("Today"), *(Method(f"Limit {n}", limit(n)) for n in (2, 3, 4))]

def equal_methods(data, seed, forest) -> dict[float, list[Method]]:
    """For each target the methods of EQUAL that can reach it, set on the ten devices for the threshold.
    data: set A without attacks."""
    chosen = normal_days(data, parts(data.devices)[1])
    ran = {n: [r for i, r in enumerate(play(data, Method("", limit(n)))) if i in chosen] for n in (None, 2, 3)}
    asked = {n: [r.asked for r in rows] for n, rows in ran.items()}
    signals = [(r.event, r.signals) for r in ran[3]]
    # random marks know the request only by its number and time, and never look at a signal
    scores = {USUAL: lambda e, s: s.vs_usual, RANDOM: lambda e, s: chance(seed, (e.device, e.at)), FOREST: lambda e, s: forest.risk(s)}
    scores[ALONE] = scores[FOREST]
    out = {}
    for target in TARGETS:
        out[target] = []
        for name in EQUAL:
            try:
                if name == MIX:
                    q = mix(*(statistics.fmean(asked[n]) for n in (2, 3)), target)
                    out[target].append(Method(name, lambda d, q=q: 2 if chance(seed, d) < q else 3))
                else:
                    base = None if name == ALONE else 3
                    score = scores[name]
                    cut = threshold([None if s is None else score(e, s) for e, s in signals], asked[base], target)
                    out[target].append(Method(name, limit(base), above(score, cut)))
            except ValueError as e:
                print(f"seed {seed}, {target:.0%}: {name} left out: {e}", flush=True)
    return out

# ---- one seed

def trained(seed):
    """The forest of a seed, and set A without attacks. The signals of weeks 1 to 4 are the same in every method."""
    from eval.risk.features import table
    normal = set_a.generate(seed, attacks=False)
    return fit(training_rows(normal, table(normal.events)), seed), normal

def one_seed(seed, final=None) -> list[dict]:
    forest, normal = trained(seed)
    methods = equal_methods(normal, seed, forest)
    if final:
        make = importlib.import_module(final).generate
        data, normal, devices = make(seed), make(seed, attacks=False), None
        check_set(data, normal)
    else:
        data, devices = set_a.generate(seed), parts(normal.devices)[2]
    chosen, days = attacked(data), normal_days(normal, devices or normal.devices)
    plan = [("-", m) for m in fixed_methods()] + [(t, m) for t, ms in methods.items() for m in ms]
    plan += [(t, m._replace(before_queue=False)) for t, m in plan if t == MAIN or m.name == "Limit 3"]
    return [{"seed": seed, "target": t, "method": m.name, "waits": "before the queue" if m.before_queue else "in the queue"}
            | measures(decisions(play(data, m), chosen), decisions(play(normal, m), days)) for t, m in plan]

# ---- report

def pick(rows, target, name, waits="before the queue") -> dict[int, dict]:
    return {r["seed"]: r for r in rows if (r["target"], r["method"], r["waits"]) == (target, name, waits)}

def difference(a, b, column) -> tuple[float, float, float] | None:
    """a minus b, seed by seed. Only seeds that have both."""
    both = sorted(a.keys() & b.keys())
    return interval([a[s][column] - b[s][column] for s in both]) if both else None

def report(rows, final) -> str:
    columns = [*rows[0]][4:]
    def show(c, v): return f"{v:.1f}" if c.endswith("first hold") else f"{v:.0%}" if "review work" not in c else f"{v:.1%}"
    def lines(which):
        yield "| Method | " + " | ".join(columns) + " | seeds |"
        yield "|---|" + "---|" * (len(columns) + 1)
        for label, found in which:
            if found: yield f"| {label} | " + " | ".join(show(c, statistics.fmean(r[c] for r in found.values())) for c in columns) + f" | {len(found)} |"
    names = [("-", m.name) for m in fixed_methods()] + [(MAIN, n) for n in EQUAL]
    text = [f"# Plain rules and the risk model on set {'B' if final else 'A'}", "",
            f"Mean of {SEEDS} seeds. Made with `python -m eval.risk.compare`.",
            *([] if final else ["This is the first test on set A, the set that the model was made with. **It does not decide.** Set B does."]), "",
            f"## {MAIN:.0%} review work, requests wait before the queue", "", *lines((n, pick(rows, t, n)) for t, n in names), "",
            "## The same, requests wait in the queue", "", *lines((n, pick(rows, t, n, "in the queue")) for t, n in names), ""]
    for t in TARGETS:
        if t != MAIN: text += [f"## {t:.0%} review work", "", *lines((n, pick(rows, t, n)) for n in EQUAL), ""]
    text += ["## Limit 3 + forest, minus the other method", "",
             "Mean and 95% bootstrap interval over the seeds, in points. Before the queue. For the thief, below zero is better.", "",
             "| Review work | Other method | Thief's requests with effect | Attack: honest at once | Normal day: at once | Review work itself |", "|---|---|---|---|---|---|"]
    for t in TARGETS:
        for other in (MIX, USUAL, RANDOM, ALONE):
            d = [difference(pick(rows, t, FOREST), pick(rows, t, other), c)
                 for c in ("thief: with effect", "attack: honest at once", "normal: at once", "normal: review work")]
            if d[0]: text.append(f"| {t:.0%} | {other} | " + " | ".join(f"{100 * m:+.1f} ({100 * lo:+.1f} to {100 * hi:+.1f})" for m, lo, hi in d) + " |")
    return "\n".join(text) + "\n"

def require_fixed_settings() -> None:
    """Nobody opens set B or C before this."""
    if not subprocess.run(["git", "tag", "-l", "risk-settings-fixed"], capture_output=True, text=True).stdout.strip():
        sys.exit("Fix the settings first: commit them and set the tag risk-settings-fixed.")

def main():
    final = sys.argv[2] if sys.argv[1:2] == ["--final"] else None
    if final: require_fixed_settings()
    os.environ.setdefault("OMP_NUM_THREADS", "1")       # one process for each seed is enough work for the computer
    with ProcessPoolExecutor(min(SEEDS, max(1, (os.cpu_count() or 2) // 2))) as pool:
        rows = [r for part in pool.map(one_seed, range(SEEDS), [final] * SEEDS) for r in part]
    name = "results_b" if final else "results_a"
    with open(FOLDER / f"{name}.csv", "w", newline="", encoding="utf-8") as f:
        out = csv.DictWriter(f, rows[0]); out.writeheader(); out.writerows(rows)
    (FOLDER / f"{name}.md").write_text(report(rows, final), encoding="utf-8")
    print(f"Saved {name}.csv and {name}.md")

if __name__ == "__main__":
    main()
