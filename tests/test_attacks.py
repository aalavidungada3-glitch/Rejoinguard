"""One run of every attack in eval/attacks.py, so the experiment itself cannot break unnoticed."""
import uuid
import pytest
from eval import attacks

def name(): return "T" + uuid.uuid4().hex[:8]     # each run needs its own system

THROUGH = {"Stolen laptop: within its permission", "Stolen laptop: takes every free place"}     # the thief is allowed to do this

@pytest.fixture(scope="module", autouse=True)
def start(): attacks.Middleware.start()

@pytest.mark.parametrize("attack", attacks.ATTACKS)
def test_what_gets_through_rejoinguard(tmp_path, attack):
    r = attacks.one_run("4 RejoinGuard", attack, name(), 1, tmp_path)
    assert r["done"] == (r["tried"] if attack in THROUGH else 0)
    if attack != "Stolen laptop: takes every free place":
        assert r["now"] == r["end"] == r["honest"]

def test_strict_order_lets_a_thief_block_everybody(tmp_path):
    r = attacks.one_run("3 All checks, strict order", "Stolen laptop: blocks the queue", name(), 1, tmp_path)
    assert (r["done"], r["now"], r["end"]) == (0, 0, r["honest"])

@pytest.mark.parametrize("attack,weakest,with_replay_check", [
    ("Old request sent again", 1, 0), ("Request removed on its way", 1, 1), ("Stolen laptop: beyond its permission", 4, 4)])
def test_simpler_systems_are_weaker(tmp_path, attack, weakest, with_replay_check):
    got = [attacks.one_run(m, attack, name(), 1, tmp_path)["done"] for m in list(attacks.METHODS)[:2]]
    assert got == [weakest, with_replay_check]
