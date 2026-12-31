"""Scoring of set C, on invented logins in the LANL format. No line of the real data is used."""
import random
import subprocess
import sys
from datetime import timedelta
from math import isnan
import pytest
from eval.risk.events import Event
from eval.risk.features import Signals
from eval.risk.lanl import START, read
from eval.risk.score_lanl import COLUMNS, FOREST, RANDOM, USUAL, forest_minus, measures, never_vary, run, split, verdict

def write(folder, unusual, seed=1):
    """30 people for 20 days, each with three usual computers, and now and then another one. Four are attacked on day 15, with 10 logins each.
    unusual: the thief goes to computers that the user never used. Otherwise his logins look like all others."""
    rng, auth, red = random.Random(seed), [], []
    for u in range(1, 31):
        user, usual = f"U{u}@DOM1", rng.sample(range(100), 3)
        for day in range(20):
            for _ in range(rng.randint(3, 7)):
                auth.append((day * 86400 + rng.randint(28_800, 64_800), user, f"C{u}", f"C{rng.choice(usual) if rng.random() > 0.04 else rng.randrange(100)}"))
        if u <= 4:
            for i in range(10):
                t = 15 * 86400 + (rng.randint(28_800, 64_800) if not unusual else 40_000 + 60 * i)
                line = (t, user, "C999", f"C{500 + i}" if unusual else f"C{rng.choice(usual)}")
                auth.append(line); red.append(line)
    auth.sort()
    (folder / "auth.txt").write_text("".join(f"{t},{u},{u},{s},{c},Kerberos,Network,LogOn,Success\n" for t, u, s, c in auth))
    (folder / "red.txt").write_text("".join(",".join(map(str, x)) + "\n" for x in red))
    return folder / "auth.txt", folder / "red.txt"

def test_no_user_in_two_parts_and_no_attacked_user_in_training(tmp_path):
    events = read(*write(tmp_path, True), 1.0)
    parts = split(events, 0)
    assert [len(p) for p in parts] == [16, 5, 5, 4]
    assert len(set().union(*parts)) == 30
    assert parts[3] == {f"U{i}@DOM1" for i in range(1, 5)}
    assert split(events, 0) == parts != split(events, 1)

def test_too_few_users_is_a_clear_error(tmp_path):
    with pytest.raises(ValueError, match="Keep a larger share"): split(read(*write(tmp_path, True), 0), 0)

def test_measures_by_hand():
    """Attack logins: a passes twice and is held with the third, b is never held. x: 1 false alarm of 2. y is in training."""
    ev = lambda d, evil: Event(START + timedelta(0), d, "Network", "C1", None, "COMMITTED", evil)
    rows = [("a", True, False), ("a", True, False), ("a", True, True), ("b", True, False), ("x", False, True), ("x", False, False),
            ("a", False, False), ("y", False, True)]
    m = measures([ev(d, evil) for d, evil, _ in rows], [h for *_, h in rows], {"x"}, {"a", "b"})
    assert m == pytest.approx(dict(zip(COLUMNS, (1 / 4, 1 / 2, (2 + 1) / 2, 1 / 2, 0))))
    assert isnan(measures([ev("a", True)], [True], set(), {"a"})[COLUMNS[3]])

def test_difference_is_taken_for_each_user():
    seeds = [{(0.1, FOREST): {"a": 1.0, "b": 0.5}, (0.1, USUAL): {"a": 0.0, "b": 0.5}}] * 3
    mean, low, high = forest_minus(USUAL, 0.1, seeds)
    assert (mean, low, high) == (0.5, 0.0, 1.0)
    assert forest_minus(RANDOM, 0.1, seeds) is None

def test_verdict_needs_the_whole_interval_above_zero():
    assert "does better" in verdict((0.2, 0.1, 0.3))
    assert "shadow mode" in verdict((0.2, 0.0, 0.4)) and "shadow mode" in verdict((-0.2, -0.3, -0.1))
    assert "No answer" in verdict(None)

def results(tmp_path, unusual):
    pytest.importorskip("sklearn")
    run(*write(tmp_path, unusual), 1.0, tmp_path, seeds=3)
    text = (tmp_path / "results_c.md").read_text(encoding="utf-8")
    lines = [x.split(",") for x in (tmp_path / "results_c.csv").read_text(encoding="utf-8").splitlines()]
    held = lambda name: [float(x[3]) for x in lines[1:] if x[1:3] == ["0.1", name]]
    alarms = [float(x[6]) for x in lines[1:] if x[1:3] == ["0.1", FOREST]]
    return text, sum(held(FOREST)) / 3, sum(held(RANDOM)) / 3, sum(alarms) / 3

def test_finds_unusual_logins(tmp_path):
    text, forest, chance, alarms = results(tmp_path, True)
    assert forest > 0.8 and chance < 0.3 and alarms < 0.25
    assert "40 marked attack logins of 4 users" in text and "does not decide go or stop" in text

def test_finds_nothing_where_there_is_nothing(tmp_path):
    """The thief behaves exactly like the user. A high result here would mean that the labels leak into the score."""
    _, forest, _, _ = results(tmp_path, False)
    assert forest < 0.35

def test_names_the_signals_that_the_forest_cannot_use():
    """If no training user ever opened a new computer, no tree can ask for it, and such an attack looks normal."""
    rows = [Signals(i, 1.0 + i, 1, 0, 0.5, None, None, 0.1 * i) for i in range(3)]
    assert never_vary(rows) == ["items_today", "new_item", "action_share", "new_name", "undoes_other"]

def test_refuses_before_the_tag(tmp_path):
    """Run in an empty repository, so that this still holds after the real tag exists."""
    from pathlib import Path
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    p = subprocess.run([sys.executable, "-c", f"import sys; sys.path.insert(0, {str(Path.cwd())!r}); sys.argv = ['x', 'no', 'no', '1']\n"
                        "from eval.risk.score_lanl import main; main()"], cwd=tmp_path, capture_output=True, text=True)
    assert p.returncode == 1 and "risk-settings-fixed" in p.stderr
