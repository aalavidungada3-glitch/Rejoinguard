"""Stage 4 of the ML plan, modules 4.1 and 4.6: the model file, and its reasons in words. Needs no database."""
import hashlib
import json
import pytest
from rejoinguard.risk.forest import Forest, Signals, load
from rejoinguard.risk.reasons import reasons

QUIET = Signals(same_today=0, vs_usual=0.6, items_today=1, new_item=0, action_share=0.5, new_name=0, undoes_other=0, share_today=1.0)

# One tree: is same_today above 2.5? Then the depth is 1. Otherwise: is new_name above 0.5? Depths 2 and 4
TREE = {"left": [1, 3, -1, -1, -1], "right": [2, 4, -1, -1, -1], "signal": [0, 5, -2, -2, -2], "cut": [2.5, 0.5, -2.0, -2.0, -2.0],
        "depth": [0, 1, 1, 4, 2]}
GOOD = {"signals": list(Signals._fields), "threshold": 0.6, "scale": 2, "trees": [TREE]}

def write(folder, data):
    raw = data if isinstance(data, bytes) else json.dumps(data).encode()
    (folder / "m.json").write_bytes(raw)
    return folder / "m.json", hashlib.sha256(raw).hexdigest()

def test_score_by_hand(tmp_path):
    forest = load(*write(tmp_path, GOOD))
    assert forest.threshold == 0.6 and len(forest.model_id) == 12
    assert forest.score(QUIET) == 2 ** (-4 / 2)
    assert forest.score(QUIET._replace(new_name=1)) == 2 ** (-2 / 2)
    assert forest.score(QUIET._replace(same_today=3)) == 2 ** (-1 / 2)
    assert forest.score(QUIET._replace(new_name=None)) == forest.score(QUIET)       # empty means nothing unusual is known

def test_the_hash_comes_from_the_settings(tmp_path, monkeypatch):
    path, sha = write(tmp_path, GOOD)
    monkeypatch.setenv("RISK_MODEL_SHA256", sha.upper())
    assert load(path)
    monkeypatch.delenv("RISK_MODEL_SHA256")
    assert load(path) is None

def test_a_missing_or_changed_file_turns_the_check_off(tmp_path, caplog):
    path, sha = write(tmp_path, GOOD)
    path.write_bytes(path.read_bytes() + b" ")
    assert load(path, sha) is None and "SHA-256" in caplog.text
    caplog.clear()
    assert load(tmp_path / "nothing.json", sha) is None and "the risk check is off" in caplog.text

@pytest.mark.parametrize("data", [b"{", b"[]", b"{}", GOOD | {"trees": []}, GOOD | {"signals": list(Signals._fields)[::-1]},
    GOOD | {"scale": 0}, GOOD | {"threshold": None}, GOOD | {"threshold": "0.6"}, GOOD | {"threshold": float("nan")},
    GOOD | {"trees": [TREE | {"left": [0, 3, -1, -1, -1]}]},        # a circle: it would never end
    GOOD | {"trees": [TREE | {"right": [9, 4, -1, -1, -1]}]}, GOOD | {"trees": [TREE | {"signal": [8, 5, -2, -2, -2]}]},
    GOOD | {"trees": [TREE | {"depth": [0]}]}])
def test_a_broken_file_turns_the_check_off(tmp_path, caplog, data):
    assert load(*write(tmp_path, data)) is None and "the risk check is off" in caplog.text

def test_json_forest_equals_scikit_learn(tmp_path):
    pytest.importorskip("sklearn")
    import random
    from eval.risk.export import save
    from eval.risk.train import fit
    rng = random.Random(1)
    rows = [Signals(rng.randint(0, 4), rng.uniform(0.3, 3), rng.randint(1, 5), rng.randint(0, 1), rng.random(), rng.choice((0, 1, None)),
                    rng.choice((0, 0, 1, None)), rng.random()) for _ in range(2000)]
    trained = fit(rows[:500], 1)
    sha = save(trained, 0.55, tmp_path / "m.json")
    forest = load(tmp_path / "m.json", sha)
    assert forest.threshold == 0.55
    assert [forest.score(r) for r in rows] == pytest.approx(trained.risks(rows), abs=1e-9)

def test_the_same_signals_as_in_the_experiments():
    from eval.risk.features import SIGNALS
    assert Signals._fields == SIGNALS

# ---- reasons in words

WORDS = ("new administrator", "new administrators")

def test_the_example_of_the_plan():
    # 8 with this one, usually 1 a day: 8 / (1 + 1) = 4
    assert reasons(QUIET._replace(same_today=7, vs_usual=4, share_today=0.5), "grant_admin", WORDS) == ["8 new administrators today, usually about 1."]

def test_at_most_three_the_most_important_first():
    everything = Signals(9, 8.0, 6, 1, 0.01, 1, 1, 0.95)
    assert reasons(everything, "grant_admin", WORDS) == [
        "It takes back what another device did in the last 24 hours.", "This user name was never used in a completed request before.",
        "10 new administrators today, usually less than 1."]

def test_each_other_reason():
    say = lambda **change: reasons(QUIET._replace(**change), "grant_admin", WORDS)
    assert say(new_item=1) == ["This device never changed this system before."]
    assert say(items_today=5) == ["This device asked about 5 different systems today."]
    assert say(action_share=0.0) == ["This device rarely asks for this: new administrator."]
    assert say(same_today=4, vs_usual=1.2, share_today=0.9) == ["90% of today's requests for this system come from this device."]

def test_always_a_sentence():
    assert reasons(QUIET, "grant_admin") == ["No single thing stands out, but several small differences together are unusual for this device."]
    assert "too few" in reasons(None, "grant_admin")[0]
    empty = QUIET._replace(new_name=None, undoes_other=None, same_today=5, vs_usual=3.0, share_today=0.5)
    assert reasons(empty, "register") == ['6 requests "register" today, usually about 1.']
