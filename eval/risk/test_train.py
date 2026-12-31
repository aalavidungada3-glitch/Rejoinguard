"""Modules 2.4 and 2.5. The tests of the forest need requirements-ml.txt, otherwise they are skipped."""
import random
from math import inf
import pytest
from eval.risk.features import table
from eval.risk.generate import generate
from eval.risk.train import fit, late, mix, numbers, parts, threshold, training_rows, work

@pytest.fixture(scope="module")
def data(): return generate(1)

def table_of(n, seed=1):
    rng = random.Random(seed)
    return [(rng.randint(0, 3), rng.uniform(0.5, 1.5), rng.randint(1, 3), 0, rng.random(), rng.randint(0, 1), 0, rng.random()) for _ in range(n)]

# ---- 2.4

def test_no_device_in_two_parts(data):
    train, choose, test = map(set, parts(data.devices))
    assert (len(train), len(choose), len(test)) == (40, 10, 10)
    assert train | choose | test == set(data.devices)       # 60 in all, so none is in two parts
    assert {a.device for a in data.attacks} == test

def test_training_has_only_early_normal_requests_of_its_own_devices(data):
    marks = [(i, e.device, late(data, e.at), e.is_attack) for i, e in enumerate(data.events)]
    used = training_rows(data, marks)       # rows that say where they come from
    assert used and {d for _, d, _, _ in used} == set(parts(data.devices)[0])
    assert not any(l or a for _, _, l, a in used)

def test_rows_without_a_score_are_left_out(data):
    assert training_rows(data, [None] * len(data.events)) == []

def test_same_random_state_same_scores():
    pytest.importorskip("sklearn")
    rows = table_of(400)
    a, b, c = (fit(rows, s) for s in (1, 1, 2))
    assert [a.risk(r) for r in rows] == [b.risk(r) for r in rows] != [c.risk(r) for r in rows]

def test_an_unusual_row_has_the_highest_risk():
    pytest.importorskip("sklearn")
    rows = table_of(400)
    forest = fit(rows, 1)
    assert forest.risk((30, 12.0, 9, 1, 0, 1, 1, 1)) > max(map(forest.risk, rows))

def test_plain_python_equals_scikit_learn(data):
    pytest.importorskip("sklearn")
    rows = [r for r in table(data.events) if r is not None]
    forest = fit(training_rows(data, table(data.events)), 1)
    assert [forest.risk(r) for r in rows] == pytest.approx((-forest.model.score_samples([numbers(r) for r in rows])).tolist(), abs=1e-9)

def test_empty_signals_become_zero(): assert numbers((1, None, 2.5)) == [1, 0, 2.5]

# ---- 2.5

def test_counts_a_request_once():
    assert work([0.9, 0.9, 0.1, None], [True, False, False, True], 0.5) == 0.75

@pytest.mark.parametrize("target", [0.08, 0.10, 0.15])
def test_lands_within_half_a_point(target):
    rng = random.Random(5)
    scores = [None if rng.random() < 0.05 else rng.random() for _ in range(1000)]
    marks = [rng.random() < 0.05 for _ in scores]
    assert abs(work(scores, marks, threshold(scores, marks, target)) - target) <= 0.005

def test_limit_alone_already_needs_more():
    with pytest.raises(ValueError, match="limit alone already needs 20.0%"): threshold([0.5] * 10, [True] * 2 + [False] * 8, 0.10)

def test_equal_scores_cannot_be_divided():
    with pytest.raises(ValueError, match="no threshold"): threshold([0.5] * 10, [False] * 10, 0.10)

def test_nothing_more_to_hold():
    assert threshold([0.5] * 10, [True] + [False] * 9, 0.10) == inf

def test_mix():
    assert mix(0.12, 0.04, 0.10) == pytest.approx(0.75)
    with pytest.raises(ValueError, match="no mix"): mix(0.12, 0.04, 0.15)
