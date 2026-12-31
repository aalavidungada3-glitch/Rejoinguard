"""Module 3.1, go or stop, and the way of set B through the programs. Set A stands in for set B."""
import pytest
from eval.risk import compare, generate as set_a
from eval.risk.compare import FOREST, MAIN, MIX, RANDOM, USUAL
from eval.risk.decide import ATTACK, NORMAL, THIEF, WORK, all_tests, answer, numbers, real_middleware, report
from eval.risk.events import check_set

GOOD = {FOREST: (0.30, 0.80, 0.85, 0.10), MIX: (0.50, 0.75, 0.88, 0.10), USUAL: (0.50, 0.75, 0.88, 0.10), RANDOM: (0.45, 0.7, 0.8, 0.10)}

def rows(**change):
    """Ten seeds. change: another tuple for one method, by its first letters."""
    values = GOOD | {next(n for n in GOOD if n.split()[-1] == k): v for k, v in change.items()}
    return [{"seed": s, "target": MAIN, "method": n, "waits": "before the queue"} | dict(zip((THIEF, ATTACK, NORMAL, WORK), v))
            for s in range(10) for n, v in values.items()]

def missed(lines): return [l.target.split(":")[0] for l in lines if not l.met]

def test_all_targets_met():
    lines = numbers(rows())
    assert len(lines) == 10 and missed(lines) == [] and answer(lines) == "GO"

@pytest.mark.parametrize("forest, target", [
    ((0.36, 0.80, 0.85, 0.10), ["G1", "G1"]),               # 14 points
    ((0.30, 0.74, 0.85, 0.10), ["G2", "G2"]),
    ((0.30, 0.80, 0.82, 0.10), ["G3", "G3"]),               # 6 points
    ((0.30, 0.80, 0.85, 0.115), ["Equal work"] * 3)])       # 1.5 points more work
def test_each_target_can_stop(forest, target):
    lines = numbers(rows(forest=forest))
    assert missed(lines) == target and answer(lines) == "STOP"

def test_exactly_on_the_line_is_enough():
    assert missed(numbers(rows(forest=(0.35, 0.75, 0.83, 0.11)))) == []

def test_g4_needs_the_interval_below_zero():
    r = rows()
    for x in r:
        if x["method"] == RANDOM: x[THIEF] = 0.9 if x["seed"] == 0 else 0.29       # better on average, but only by one seed
    assert missed(numbers(r)) == ["G4"]

def test_the_model_must_beat_both_plain_rules():
    assert missed(numbers(rows(vs_usual=(0.40, 0.75, 0.88, 0.10)))) == ["G1"]

def test_a_missing_method_leaves_it_open():
    lines = numbers([r for r in rows() if r["method"] != MIX])
    assert answer(lines) == "NOT DECIDED" and {l.met for l in lines} == {True, None}
    assert answer([]) == "NOT DECIDED"

def test_a_missed_target_beats_an_open_one():
    assert answer([l for l in numbers(rows(forest=(0.5, 0.8, 0.85, 0.1)))] + [real_middleware("no such file")]) == "STOP"

def test_real_middleware(tmp_path):
    f, head = tmp_path / "r.csv", "method,seeds,requests,same as simulator\n"
    assert real_middleware(f).met is None
    f.write_text(head + "Plain,1,5,5\n")
    assert real_middleware(f).met is None
    f.write_text(head + f"Plain,1,5,5\n\"{FOREST}, before the queue\",1,6,5\n")
    assert real_middleware(f).met is True and "10 of 11" in real_middleware(f).found

@pytest.mark.parametrize("results, same, met", [
    (("PASS", "PASS"), True, True), (("PASS", "FAIL"), True, False), (("PASS", "NOT RUN"), True, None), (("PASS", "PASS"), False, None)])
def test_all_tests(tmp_path, results, same, met):
    f = tmp_path / "v.md"
    f.write_text("- Commit: d69fdfb\n\n| Check | Result |\n|---|---|\n" + "".join(f"| c{i} | {r} |\n" for i, r in enumerate(results)))
    assert all_tests(f, lambda commit: commit == "d69fdfb" and same).met is met

def test_a_rehearsal_never_says_go():
    lines = numbers(rows())
    assert "GO" in report(lines, False) and "GO" not in report(lines, True)

# ---- the way of set B, with set A in its place

@pytest.fixture(scope="module")
def pair(): return set_a.generate(1), set_a.generate(1, attacks=False)

def test_check_set_accepts_a_good_set(pair): check_set(*pair)

@pytest.mark.parametrize("problem, change", [
    ("exactly one attack", lambda d, n: (d._replace(attacks=d.attacks * 2), n)),
    ("weeks 5 to 8", lambda d, n: (d._replace(attacks=[d.attacks[0]._replace(at=d.start), *d.attacks[1:]]), n)),
    ("nobody else", lambda d, n: (d._replace(attacks=d.attacks[1:]), n)),
    ("without thieves has", lambda d, n: (d, d)),
    ("same start", lambda d, n: (d, n._replace(systems={}))),
    ("honest requests differ", lambda d, n: (d, n._replace(events=n.events[1:]))),
    ("unusable user name", lambda d, n: (d, n._replace(events=[*n.events, n.events[-1]._replace(action="grant_admin", subject="Bob")]))),
    ("unknown action", lambda d, n: (d, n._replace(events=[*n.events, n.events[-1]._replace(action="delete")]))),
    ("all requests of a device", lambda d, n: (d._replace(attacks=[a._replace(at=a.at.replace(hour=0) if a.at.day > 1 else a.at) for a in d.attacks]), n))])
def test_check_set_finds(pair, problem, change):
    with pytest.raises(ValueError, match=problem): check_set(*change(*pair))

def test_final_run_with_set_a_in_place_of_b(monkeypatch):
    """The same thieves, so the same results during the attack. The normal day then counts all 60 devices, not ten."""
    pytest.importorskip("sklearn")
    monkeypatch.setattr(compare, "TARGETS", (MAIN,))
    monkeypatch.setattr(compare, "fixed_methods", list)
    a, b = compare.one_seed(1), compare.one_seed(1, "eval.risk.generate")
    during = lambda rows: [[v for k, v in r.items() if not k.startswith("normal")] for r in rows]
    assert during(a) == during(b)
    assert [r[NORMAL] for r in a] != [r[NORMAL] for r in b]
