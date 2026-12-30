"""Numbers for monitoring, in the text format of Prometheus. Each administrator sees only the own tenant.
What was answered is counted in this process, and starts at 0 after a restart. What is stored comes from the database."""
import threading
import time
from collections import Counter, defaultdict
from sqlalchemy import text

BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10)       # seconds
HELD = ("QUARANTINED", "WAITING_DEPENDENCY", "BUFFERED_GAP")

_lock = threading.Lock()
_answers = defaultdict(Counter)                                           # tenant: (result, reason): count
_times = defaultdict(lambda: defaultdict(lambda: [0] * len(BUCKETS) + [0, 0.0]))   # tenant: result: buckets, count, sum

def result_of(answer: dict) -> str:
    """accepted: valid so far, or done. held: saved, but something must happen first. later: send it again."""
    if not answer["stored"]: return "later" if answer["status"] == "DEFERRED" else "refused"
    if answer["status"] in ("REJECTED", "CLOSED", "SUPERSEDED"): return "refused"
    return "held" if answer["status"] in HELD else "accepted"

def measured(tenant: str, work) -> dict:
    """Runs work(), which returns the answer to one request, and counts it."""
    start = time.perf_counter()
    answer = work()
    seconds, result = time.perf_counter() - start, result_of(answer)
    with _lock:
        _answers[tenant][result, answer["reason"] or "OK"] += 1
        row = _times[tenant][result]
        for i, limit in enumerate(BUCKETS): row[i] += seconds <= limit
        row[-2] += 1
        row[-1] += seconds
    return answer

def line(name, labels, value) -> str:
    return f"{name}{{{','.join(f'{k}=\"{v}\"' for k, v in labels.items())}}} {value}"

def report(db, tenant: str) -> str:
    with _lock:
        answers, times = dict(_answers.get(tenant, {})), {r: list(row) for r, row in _times.get(tenant, {}).items()}
    with db.connect() as c:
        stored = c.execute(text("""
            SELECT status, coalesce(reason_code, 'OK') AS reason, count(*) AS n FROM operations
            WHERE tenant_id = :t GROUP BY 1, 2 ORDER BY 1, 2"""), {"t": tenant}).all()
        oldest = c.execute(text("""
            SELECT status, coalesce(reason_code, 'OK') AS reason, extract(epoch FROM now() - min(received_at)) AS age
            FROM operations WHERE tenant_id = :t AND status IN ('QUARANTINED','WAITING_DEPENDENCY','BUFFERED_GAP')
            GROUP BY 1, 2 ORDER BY 1, 2"""), {"t": tenant}).all()
        decided = c.execute(text("""
            SELECT status, count(*) AS n, sum(s) AS total, percentile_cont(ARRAY[0.5, 0.95]) WITHIN GROUP (ORDER BY s) AS cuts
            FROM (SELECT status, extract(epoch FROM updated_at - received_at)::float8 AS s FROM operations
                  WHERE tenant_id = :t AND status IN ('COMMITTED','REJECTED','CLOSED')
                    AND updated_at > now() - interval '24 hours') done
            GROUP BY 1 ORDER BY 1"""), {"t": tenant}).all()
    out = ["# HELP rejoinguard_answers_total Answers to sent requests since the API started. A repeated request counts again.",
           "# TYPE rejoinguard_answers_total counter"]
    out += [line("rejoinguard_answers_total", {"result": r, "reason": why}, n) for (r, why), n in sorted(answers.items())]
    name = "rejoinguard_answer_seconds"
    out += [f"# HELP {name} Time to check and save one request.", f"# TYPE {name} histogram"]
    for result, row in sorted(times.items()):
        out += [line(name + "_bucket", {"result": result, "le": le}, n) for le, n in zip((*BUCKETS, "+Inf"), row)]
        out += [line(name + "_sum", {"result": result}, round(row[-1], 6)), line(name + "_count", {"result": result}, row[-2])]
    out += ["# HELP rejoinguard_operations Stored requests by their present status.", "# TYPE rejoinguard_operations gauge"]
    out += [line("rejoinguard_operations", {"status": s, "reason": why}, n) for s, why, n in stored]
    out += ["# HELP rejoinguard_oldest_held_seconds Age of the oldest request that still waits.", "# TYPE rejoinguard_oldest_held_seconds gauge"]
    out += [line("rejoinguard_oldest_held_seconds", {"status": s, "reason": why}, round(float(age), 3)) for s, why, age in oldest]
    out += ["# HELP rejoinguard_decided_24h Requests decided in the last 24 hours.", "# TYPE rejoinguard_decided_24h gauge"]
    out += [line("rejoinguard_decided_24h", {"status": s}, n) for s, n, _, _ in decided]
    name = "rejoinguard_decision_seconds_24h"
    out += [f"# HELP {name} Time from arrival to the final result, for those requests.", f"# TYPE {name} gauge"]
    for s, n, total, (half, most) in decided:
        out += [line(name, {"status": s, "value": v}, round(x, 3)) for v, x in (("mean", total / n), ("median", half), ("p95", most))]
    return "\n".join(out) + "\n"
