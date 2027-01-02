"""The risk check: one score for each request, computed when it joins the chain and never again. A score can only send a
request to a reviewer. It approves nothing, and nothing in engine/ reads it.

RISK_MODE is off (default), shadow (scores are saved, nothing is held) or hold. The API and the worker both admit requests,
so both need the same setting. Whatever goes wrong here, the request goes on as if there were no risk check."""
import json
import logging
import math
import os
from functools import lru_cache
from typing import NamedTuple
from sqlalchemy import text
from rejoinguard import registry
from rejoinguard.risk.features import signals
from rejoinguard.risk.forest import Forest, Signals, load

log = logging.getLogger("risk")

class Score(NamedTuple):
    model_id: str
    score: float | None         # None: too little history, or a problem
    threshold: float
    held: bool
    signals: Signals | None

@lru_cache
def known_mode(value: str) -> str:
    if value in ("off", "shadow", "hold"): return value
    log.error("the risk check is off: RISK_MODE must be off, shadow or hold, not %r", value)
    return "off"

def mode() -> str: return known_mode(os.environ.get("RISK_MODE") or "off")

@lru_cache
def forest() -> Forest | None: return load()     # read once: a new model needs a restart

def assess(c, env, rkey) -> Score | None:
    """None: there is no risk check. Call only while the item's queue row is locked."""
    now = mode()
    model = None if now == "off" else forest()
    if model is None:
        return None
    found = value = None
    try:
        with c.begin_nested():      # a savepoint: a failed query would otherwise stop the whole transaction
            policy, _ = registry.lookup(env.application_id)
            found = signals(c, env, rkey, getattr(policy, "subject_field", None))
            if found is not None:
                value = model.score(found)
                if not math.isfinite(value): raise ValueError("the score is not a number")
    except Exception:
        log.exception("a request of %s has no risk score", env.client_id)
        value = None
    return Score(model.model_id, value, model.threshold, now == "hold" and value is not None and value > model.threshold, found)

def save(c, uid, s: Score) -> None:
    try:
        with c.begin_nested():
            c.execute(text("""
                INSERT INTO risk_scores (operation_uid, model_id, score, threshold, held, features)
                VALUES (:u, :m, :s, :th, :h, CAST(:f AS jsonb))"""),
                {"u": uid, "m": s.model_id, "s": s.score, "th": s.threshold, "h": s.held,
                 "f": json.dumps(s.signals._asdict() if s.signals else {})})
    except Exception:
        log.exception("the risk score of %s was not saved", uid)
