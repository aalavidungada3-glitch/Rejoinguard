"""The trained model as a JSON file: trees and a threshold, in plain Python. Never a pickle or joblib file, because loading
one of those can run foreign code.

Without a usable file there is no risk check, and everything else works as before."""
import hashlib
import json
import logging
import math
import os
from array import array
from pathlib import Path
from typing import NamedTuple

log = logging.getLogger("risk")
MODEL = Path(__file__).parent / "model.json"

class Signals(NamedTuple):
    """Always in this order. eval/risk/features.py explains each one. None: the request has no user name."""
    same_today: int
    vs_usual: float
    items_today: int
    new_item: int
    action_share: float
    new_name: int | None
    undoes_other: int | None
    share_today: float

class Forest:
    def __init__(self, data: dict, model_id: str):
        """Checks everything first, so that a wrong file fails here and not in the middle of a request."""
        if data["signals"] != list(Signals._fields):
            raise ValueError("made for other signals")
        self.model_id, self.threshold, self.scale = model_id, number(data["threshold"]), number(data["scale"])
        if self.scale <= 0 or not data["trees"]:
            raise ValueError("no trees")
        self.trees = [tree(t) for t in data["trees"]]

    def score(self, signals: Signals) -> float:
        """From 0 to 1. Higher is more unusual."""
        x, total = array("f", [0 if v is None else v for v in signals]), 0.0    # trained with 32-bit numbers
        for left, right, signal, cut, depth in self.trees:
            i = 0
            while left[i] >= 0:
                i = left[i] if x[signal[i]] <= cut[i] else right[i]
            total += depth[i]
        return 2 ** (-total / self.scale)

def number(value) -> float:
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError("a number is missing")
    return value

def tree(t: dict) -> tuple:
    left, right, signal, cut, depth = parts = [t[k] for k in ("left", "right", "signal", "cut", "depth")]
    if not left or len({len(p) for p in parts}) != 1:
        raise ValueError("a tree is incomplete")
    for i in range(len(left)):
        number(cut[i]), number(depth[i])
        if left[i] == -1: continue      # a leaf
        # children come after their parent, so no walk through the tree can go round in circles
        if not all(type(n) is int and i < n < len(left) for n in (left[i], right[i])) or type(signal[i]) is not int or not 0 <= signal[i] < len(Signals._fields):
            raise ValueError("a tree is broken")
    return tuple(parts)

def load(path=MODEL, sha256=None) -> Forest | None:
    """sha256: what the file must have. Default: RISK_MODEL_SHA256. Returns None, and says why in the log, if anything is wrong."""
    expected = os.environ.get("RISK_MODEL_SHA256", "") if sha256 is None else sha256
    try:
        raw = Path(path).read_bytes()
        found = hashlib.sha256(raw).hexdigest()
        if found != expected.strip().lower():
            raise ValueError("its SHA-256 is not the one in RISK_MODEL_SHA256")
        return Forest(json.loads(raw), found[:12])
    except Exception as e:
        log.error("the risk check is off: %s cannot be used: %s: %s", path, type(e).__name__, e)
        return None
