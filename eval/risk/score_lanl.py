"""Set C, the external check: do such signals find stolen credentials in real logins?
  python -m eval.risk.score_lanl eval/risk/data/auth.txt.gz eval/risk/data/redteam.txt.gz 0.02
The last number is the share of the other users that is kept. Refuses to run before the tag risk-settings-fixed.

This never decides go or stop (section 8 of the PRD): a login is not a change to an administrator list. A new forest is
trained on logins, with the settings of set A. There is no daily limit here, and nothing is really held: "held" means
that the score is above the threshold.

The split is by user only: 60% of the users who were not attacked for training, 20% for the threshold, 20% to measure
false alarms. Attacked users are only in the test. Not by weeks as in set A, because the marked attacks lie in the
first half of the data, so training on the weeks before them is not possible. The files are read once. Each seed
divides the users anew and trains a new forest."""
import csv
import random
import statistics
import sys
from collections import defaultdict
from pathlib import Path
from eval.risk.compare import MAIN, SEEDS, TARGETS, chance, interval, require_fixed_settings
from eval.risk.features import SIGNALS, table
from eval.risk.lanl import read
from eval.risk.train import fit, threshold

FOLDER = Path(__file__).parent
FOREST, USUAL, RANDOM = "Forest", "vs_usual alone", "Random marks"
COLUMNS = ("attack logins held", "attacked users found", "before first hold", "false alarms, other users", "false alarms, attacked users")

def split(events, seed) -> tuple[set, set, set, set]:
    """Users for training, for the threshold, for false alarms, and the attacked ones."""
    attacked = {e.device for e in events if e.is_attack}
    others = sorted({e.device for e in events} - attacked)
    if not attacked or len(others) < 5:
        raise ValueError(f"needs attacked users and at least 5 others, but found {len(attacked)} and {len(others)}. Keep a larger share")
    random.Random(f"C-{seed}").shuffle(others)
    a, b = round(len(others) * 0.6), round(len(others) * 0.8)
    return set(others[:a]), set(others[a:b]), set(others[b:]), attacked

def measures(events, held, others, attacked) -> dict[str, float]:
    """held: True or False for each event. others: the users who only measure false alarms."""
    thief, alarm_others, alarm_attacked = defaultdict(list), [], []
    for e, h in zip(events, held):
        if e.is_attack: thief[e.device].append(h)
        elif e.device in others: alarm_others.append(h)
        elif e.device in attacked: alarm_attacked.append(h)
    mean = lambda values: statistics.fmean(values) if values else float("nan")
    return dict(zip(COLUMNS, (mean([h for hs in thief.values() for h in hs]), mean([any(hs) for hs in thief.values()]),
                              mean([hs.index(True) if any(hs) else len(hs) for hs in thief.values()]), mean(alarm_others), mean(alarm_attacked))))

def never_vary(rows) -> list[str]:
    """Signals with one value in all training rows. No tree can split there, so the forest is blind to them."""
    return [name for name, values in zip(SIGNALS, zip(*rows)) if len(set(values)) == 1]

def one_seed(events, rows, seed) -> tuple[list[dict], dict]:
    """The measures, and for each target and method the share of held attack logins of each attacked user."""
    train, choose, others, attacked = split(events, seed)
    known = [i for i, r in enumerate(rows) if r is not None]
    forest = fit([rows[i] for i in known if events[i].device in train], seed)
    scores = {name: [None] * len(events) for name in (FOREST, USUAL, RANDOM)}
    for i, risk in zip(known, forest.risks([rows[i] for i in known])):
        scores[FOREST][i], scores[USUAL][i], scores[RANDOM][i] = risk, rows[i].vs_usual, chance(seed, i)
    mine = [i for i, e in enumerate(events) if e.device in choose]
    results, by_user = [], {}
    for target in TARGETS:
        for name, score in scores.items():
            try: cut = threshold([score[i] for i in mine], [False] * len(mine), target)
            except ValueError as e:
                print(f"seed {seed}, {target:.0%}: {name} left out: {e}", flush=True)
                continue
            held = [s is not None and s > cut for s in score]
            results.append({"seed": seed, "target": target, "method": name} | measures(events, held, others, attacked))
            users = defaultdict(list)
            for e, h in zip(events, held):
                if e.is_attack: users[e.device].append(h)
            by_user[target, name] = {u: statistics.fmean(hs) for u, hs in users.items()}
    return results, by_user

def forest_minus(other, target, all_by_user) -> tuple[float, float, float] | None:
    """Difference in the share of held attack logins, for each attacked user the mean of all seeds. The interval is over
    the users, not the seeds: every seed has the same attacks, so ten seeds are not ten independent tests."""
    both = [b for b in all_by_user if (target, FOREST) in b and (target, other) in b]
    if not both: return None
    return interval([statistics.fmean(b[target, FOREST][u] - b[target, other][u] for b in both) for u in sorted(both[0][target, FOREST])])

def report(events, rows, results, all_by_user) -> str:
    attacks = [r for e, r in zip(events, rows) if e.is_attack]
    train = split(events, 0)[0]
    text = ["# Set C: real logins of Los Alamos National Laboratory", "",
            f"{len(events):,} logins of {len({e.device for e in events}):,} users. {len(attacks):,} marked attack logins of "
            f"{len({e.device for e in events if e.is_attack})} users. {sum(r is None for r in attacks) / len(attacks):.0%} of the attack logins "
            "have no score, because the user has fewer than 20 earlier logins. They count as not held.", "",
            "The forest cannot use these signals, because they never vary in the training part (of the first seed): "
            f"{', '.join(never_vary([r for e, r in zip(events, rows) if r is not None and e.device in train])) or 'none'}.", "",
            "**This is an external check. It does not decide go or stop**, and it says nothing about administrator changes.", ""]
    for t in TARGETS:
        text += [f"## Threshold for {t:.0%} false alarms", "", "| Method | " + " | ".join(COLUMNS) + " | seeds |", "|---|" + "---|" * (len(COLUMNS) + 1)]
        for name in (FOREST, USUAL, RANDOM):
            found = [r for r in results if (r["target"], r["method"]) == (t, name)]
            if found:
                means = {c: statistics.fmean(r[c] for r in found) for c in COLUMNS}
                text.append(f"| {name} | " + " | ".join(f"{v:.1f}" if c == "before first hold" else f"{v:.1%}" for c, v in means.items()) + f" | {len(found)} |")
        text.append("")
    text += ["## Forest minus the other method", "", "Attack logins held, in points: mean over the attacked users, with a 95% bootstrap interval over them.", "",
             "| Threshold | Other method | Difference |", "|---|---|---|"]
    for t in TARGETS:
        for other in (USUAL, RANDOM):
            d = forest_minus(other, t, all_by_user)
            text.append(f"| {t:.0%} | {other} | " + ("not possible" if d is None else f"{100 * d[0]:+.1f} ({100 * d[1]:+.1f} to {100 * d[2]:+.1f})") + " |")
    return "\n".join(text + ["", verdict(forest_minus(USUAL, MAIN, all_by_user))]) + "\n"

def verdict(d) -> str:
    """Better means: the whole interval is above zero."""
    if d is None: return f"**No answer:** vs_usual cannot be set to {MAIN:.0%}."
    if d[1] > 0: return "**The model does better than vs_usual alone** on real logins."
    return ("**The model is not shown to be better than vs_usual alone.** Stage 4 may then run only in shadow mode, and the paper must say "
            "that the model was not confirmed on real behaviour (section 8 of the PRD).")

def run(auth, redteam, share, folder=FOLDER, seeds=SEEDS) -> None:
    events = read(auth, redteam, share)
    split(events, 0)        # an unusable sample stops here, before the long part
    print(f"{len(events):,} logins kept", flush=True)
    rows = table(events)
    results, all_by_user = [], []
    for seed in range(seeds):
        r, b = one_seed(events, rows, seed)
        results += r
        all_by_user.append(b)
    with open(folder / "results_c.csv", "w", newline="", encoding="utf-8") as f:
        out = csv.DictWriter(f, results[0]); out.writeheader(); out.writerows(results)
    (folder / "results_c.md").write_text(report(events, rows, results, all_by_user), encoding="utf-8")

def main():
    if len(sys.argv) != 4: sys.exit(__doc__)
    require_fixed_settings()
    run(sys.argv[1], sys.argv[2], float(sys.argv[3]))
    print("Saved results_c.csv and results_c.md")

if __name__ == "__main__":
    main()
