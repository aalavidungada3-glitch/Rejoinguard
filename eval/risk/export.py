"""Writes a trained forest as the JSON file of rejoinguard/risk/forest.py. The model for the product is written only after a
"go", from the settings of the tag."""
import hashlib
import json
from pathlib import Path
from eval.risk.features import SIGNALS

def save(forest, threshold: float, path) -> str:
    """Returns the SHA-256 for RISK_MODEL_SHA256."""
    names = ("left", "right", "signal", "cut", "depth")
    data = {"signals": list(SIGNALS), "threshold": threshold, "scale": forest.scale, "trees": [dict(zip(names, t)) for t in forest.trees]}
    raw = json.dumps(data, separators=(",", ":"), allow_nan=False).encode()
    Path(path).write_bytes(raw)
    return hashlib.sha256(raw).hexdigest()
