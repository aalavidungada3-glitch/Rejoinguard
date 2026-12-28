"""Runs the comparison and writes eval/results.csv and eval/results.md:  python -m eval.run"""
import csv
import random
import sys
from pathlib import Path
from eval.baselines import METHODS, Op, differs_from_strict_order, priority_violations

SHARES, LENGTH, SEED = (0.0, 0.05, 0.20, 0.50), 8, 2026

def workload(rng, share):
    """share: how many of the receipts need a review. 70% of those are later confirmed."""
    ops = []
    for _ in range(LENGTH):
        if rng.random() < 0.4:
            ops.append(Op(rng.randint(20, 200), rng.random() < share, rng.random() < 0.7))
        else:
            ops.append(Op(-rng.randint(10, 150)))
    return rng.randint(50, 200), ops

def measure(runs):
    rows = []
    for share in SHARES:
        rng = random.Random(f"{SEED}-{share}")
        cases = [workload(rng, share) for _ in range(runs)]
        for name, method in METHODS.items():
            total = dict(early=0, committed=0, oversold=0, priority=0, differs=0)
            for stock, ops in cases:
                r = method(stock, ops)
                total["early"] += r.early
                total["committed"] += len(r.committed)
                total["oversold"] += r.stock < 0
                total["priority"] += priority_violations(stock, ops, r)
                total["differs"] += differs_from_strict_order(stock, ops, r)
            rows.append({"receipts held": f"{share:.0%}", "method": name, "queues": runs,
                         "decided before review (per queue)": round(total["early"] / runs, 2),
                         "committed in the end (per queue)": round(total["committed"] / runs, 2),
                         "oversold queues": total["oversold"],
                         "queues with another result than strict order": total["differs"],
                         "priority violations": total["priority"]})
    return rows

def main(runs=1000):
    rows, folder = measure(runs), Path(__file__).parent
    with open(folder / "results.csv", "w", newline="", encoding="utf-8") as f:
        out = csv.DictWriter(f, rows[0]); out.writeheader(); out.writerows(rows)
    lines = ["| " + " | ".join(rows[0]) + " |", "|" + "---|" * len(rows[0])]
    lines += ["| " + " | ".join(str(v) for v in r.values()) + " |" for r in rows]
    text = f"{runs} random queues of {LENGTH} operations for each setting. Seed {SEED}.\n" \
           f"Made with `python -m eval.run {runs}`. This is a simulation, not a measurement of real use.\n\n" + "\n".join(lines) + "\n"
    (folder / "results.md").write_text(text, encoding="utf-8")
    print(text)

if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 1000)
