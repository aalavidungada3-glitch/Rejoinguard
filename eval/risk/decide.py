"""Stage 3: which targets of section 8 of the PRD are met?  python -m eval.risk.decide
Reads results_b.csv (compare.py --final), replay_b.csv (replay.py --final) and VERIFICATION.md (scripts.verify --demo).
Refuses to run before the tag risk-settings-fixed.
  python -m eval.risk.decide --rehearse     the same with set A, to try the program. It never says go

"Go" needs every line. The script only checks the numbers: the decision belongs to the team and the guide. Set C is not
used here. It limits what stage 4 may do, see score_lanl.py.

Provisional until the guide agrees, like the targets themselves:
- The PRD compares with "the better of two" plain rules. Here the model must beat both, so nobody has to choose.
- The thresholds come from set A, so the review work on set B can differ. The model may need at most one point more
  than the method it is compared with."""
import csv
import re
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple
from eval.risk.compare import FOLDER, FOREST, MAIN, MIX, RANDOM, USUAL, difference, pick, require_fixed_settings

LOWER, FEWER, MORE_WORK = 0.15, 0.05, 0.01      # G1, G3, and the review work
EPS = 1e-9              # exactly 15 points is enough, whatever the last digit of a computer number says
THIEF, ATTACK, NORMAL, WORK = "thief: with effect", "attack: honest at once", "normal: at once", "normal: review work"

class Line(NamedTuple):
    target: str
    met: bool | None    # None: cannot be answered yet
    found: str

def points(d) -> str: return f"{100 * d[0]:+.1f} points ({100 * d[1]:+.1f} to {100 * d[2]:+.1f})"

def load(path) -> list[dict]:
    """The rows of compare.py, with numbers as numbers again."""
    text = ("method", "waits")
    with open(path, newline="", encoding="utf-8") as f:
        return [{k: v if k in text or v == "-" else int(v) if k == "seed" else float(v) for k, v in r.items()} for r in csv.DictReader(f)]

def numbers(rows) -> list[Line]:
    """The equal work, and G1 to G4. Differences are the model minus the other method, seed by seed."""
    model, lines = pick(rows, MAIN, FOREST), []
    def ask(target, other, column, rule):
        d = difference(model, pick(rows, MAIN, other), column)
        lines.append(Line(f"{target}, against {other}", None if d is None else bool(rule(d)), "no seed has both methods" if d is None else points(d)))
    for other in (MIX, USUAL, RANDOM):
        ask("Equal work: at most 1 point more", other, WORK, lambda d: d[0] <= MORE_WORK + EPS)
    for other in (MIX, USUAL):
        ask("G1: thief's requests at least 15 points lower, interval below zero", other, THIEF, lambda d: d[0] <= -LOWER + EPS and d[2] < 0)
        ask("G2: honest at once during the attack not fewer", other, ATTACK, lambda d: d[0] >= -EPS)
        ask("G3: honest at once on a normal day at most 5 points fewer", other, NORMAL, lambda d: d[0] >= -FEWER - EPS)
    ask("G4: thief's requests lower, interval below zero", RANDOM, THIEF, lambda d: d[2] < 0)
    return lines

def real_middleware(replay_csv) -> Line:
    """replay.py stops with an error if a rule breaks or the result differs from strict order, and then saves nothing."""
    target = "G5: rules kept and same result as strict order, real middleware"
    if not Path(replay_csv).exists(): return Line(target, None, f"{Path(replay_csv).name} is missing")
    with open(replay_csv, newline="", encoding="utf-8") as f: rows = list(csv.DictReader(f))
    total, same = (sum(int(r[k]) for r in rows) for k in ("requests", "same as simulator"))
    if not any(r["method"].startswith(FOREST) for r in rows) or not total: return Line(target, None, "the model was not replayed")
    return Line(target, True, f"kept in every run; {same} of {total} requests ended as in the simulator")

def all_tests(verification, unchanged_since) -> Line:
    """unchanged_since(commit): is the middleware still the one of that commit?"""
    target = "G5: all existing tests pass"
    if not Path(verification).exists(): return Line(target, None, "VERIFICATION.md is missing")
    text = Path(verification).read_text(encoding="utf-8")
    results = dict(re.findall(r"^\| (.+?) \| (PASS|FAIL|NOT RUN) \|$", text, re.M))
    commit = re.search(r"^- Commit: ([0-9a-f]{7,40})$", text, re.M)
    if "FAIL" in results.values(): return Line(target, False, "failed: " + ", ".join(k for k, v in results.items() if v == "FAIL"))
    if not results or "NOT RUN" in results.values(): return Line(target, None, "not every check was run")
    if not commit or not unchanged_since(commit[1]): return Line(target, None, "the middleware or its tests changed after the report. Run scripts.verify --demo again")
    return Line(target, True, f"{len(results)} checks passed at {commit[1]}")

def unchanged_since(commit) -> bool:
    return subprocess.run(["git", "diff", "--quiet", commit, "--", "rejoinguard", "tests", "apps", "migrations", "sdk", "scripts",
                           "requirements.txt"], capture_output=True).returncode == 0

def answer(lines) -> str:
    """One missed target is enough for stop, even if others are still open."""
    met = [l.met for l in lines]
    return "STOP" if False in met else "NOT DECIDED" if None in met or not met else "GO"

def report(lines, rehearsal) -> str:
    word = {True: "met", False: "**not met**", None: "open"}
    head = (["# Rehearsal of stage 3 on set A", "", "**This decides nothing.** The model was made with set A. It only shows that the program works."]
            if rehearsal else ["# Stage 3: go or stop", "", f"The numbers say: **{answer(lines)}**. The decision belongs to the team and the guide."])
    return "\n".join([*head, "", f"Model: {FOREST}, {MAIN:.0%} review work, before the queue. Differences are the model minus the other method: "
                      "mean and 95% bootstrap interval over the seeds.", "", "| Target | Result | Found |", "|---|---|---|",
                      *(f"| {l.target} | {word[l.met]} | {l.found} |" for l in lines)]) + "\n"

def main():
    rehearsal = sys.argv[1:] == ["--rehearse"]
    if not rehearsal: require_fixed_settings()
    s = "a" if rehearsal else "b"
    if not (FOLDER / f"results_{s}.csv").exists(): sys.exit(f"results_{s}.csv is missing. Run compare.py first.")
    lines = [*numbers(load(FOLDER / f"results_{s}.csv")), real_middleware(FOLDER / f"replay_{s}.csv"),
             all_tests(FOLDER.parents[1] / "VERIFICATION.md", unchanged_since)]
    text = report(lines, rehearsal)
    if not rehearsal: (FOLDER / "decision.md").write_text(text, encoding="utf-8", newline="\n")
    sys.stdout.reconfigure(errors="replace")
    print(text)

if __name__ == "__main__":
    main()
