import re
from fastapi.testclient import TestClient
from rejoinguard.api import main, metrics
from rejoinguard.intake.admission import refused
from rejoinguard.intake.enroll import add_staff
import pytest

@pytest.fixture
def http(site, monkeypatch):
    monkeypatch.setattr(main, "get_db", lambda: site.rg)
    metrics._answers.clear(); metrics._times.clear()
    return TestClient(main.app)

def send(http, device, bodies):
    r = http.post("/api/v1/operations/sync", json={"operations": bodies}, headers={"Authorization": f"Bearer {device.token}"})
    assert r.status_code == 200
    return r.json()["results"]

def read(http, token):
    r = http.get("/api/v1/admin/metrics", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/plain; version=0.0.4")
    lines = [x for x in r.text.splitlines() if not x.startswith("#")]
    assert all(re.fullmatch(r'[a-z0-9_]+\{([a-z]+="[^"\\]*",?)+\} [0-9.e+-]+', x) for x in lines), lines
    return {a: float(b) for a, b in (x.rsplit(" ", 1) for x in lines)}

def test_counts_and_times(site, http):
    a, admin = site.laptop("a"), add_staff(site.rg, "t1", "ADMIN")
    a.do("raise_limit", 5); a.do("grant_admin", "field-asha"); a.do("grant_admin", "ceo"); a.do("grant_admin", "field-late")
    first, second, denied, late = a.offline.unsent()
    send(http, a, [first, second, denied, second.replace("field-asha", "field-evil"), "nonsense"])
    now = read(http, admin)
    def answers(result, reason): return now.get(f'rejoinguard_answers_total{{result="{result}",reason="{reason}"}}')
    assert answers("accepted", "OK") == 2 and answers("refused", "GRANT_LIMIT_EXCEEDED") == 1
    assert answers("refused", "IDEMPOTENCY_CONFLICT") == 1 and answers("refused", "MALFORMED") == 1
    assert now['rejoinguard_answer_seconds_count{result="refused"}'] == 3
    assert now['rejoinguard_answer_seconds_bucket{result="refused",le="+Inf"}'] == 3
    assert 0 < now['rejoinguard_answer_seconds_sum{result="accepted"}'] < 60
    steps = [v for k, v in now.items() if k.startswith('rejoinguard_answer_seconds_bucket{result="accepted"')]
    assert steps == sorted(steps) and len(steps) == len(metrics.BUCKETS) + 1

    site.work()
    now = read(http, admin)
    assert now['rejoinguard_operations{status="QUARANTINED",reason="REVIEW_REQUIRED"}'] == 1
    assert now['rejoinguard_oldest_held_seconds{status="QUARANTINED",reason="REVIEW_REQUIRED"}'] > 0
    assert now['rejoinguard_decided_24h{status="COMMITTED"}'] == 1 and now['rejoinguard_decided_24h{status="REJECTED"}'] == 1
    assert now['rejoinguard_decision_seconds_24h{status="COMMITTED",value="median"}'] > 0

def test_an_early_request_counts_as_held(site, http):
    a = site.laptop("a")
    a.do("grant_admin", "field-one"); a.do("grant_admin", "field-two")
    send(http, a, a.offline.unsent()[1:])
    now = read(http, add_staff(site.rg, "t1", "ADMIN"))
    assert now['rejoinguard_answers_total{result="held",reason="CHAIN_GAP"}'] == 1

@pytest.mark.parametrize("answer,result", [
    (refused("RESOURCE_BUSY", retry=True), "later"), ({"stored": True, "status": "COMMITTED"}, "accepted"),
    ({"stored": True, "status": "CLOSED"}, "refused"), ({"stored": True, "status": "WAITING_DEPENDENCY"}, "held")])
def test_words_for_answers(answer, result): assert metrics.result_of(answer) == result

def test_only_the_own_tenant_and_only_administrators(site, http):
    a = site.laptop("a"); a.do("grant_admin", "field-asha")
    send(http, a, a.offline.unsent())
    assert read(http, add_staff(site.rg, "t2", "ADMIN")) == {}
    for token in (a.token, add_staff(site.rg, "t1", "REVIEWER")):
        assert http.get("/api/v1/admin/metrics", headers={"Authorization": f"Bearer {token}"}).status_code == 403
    assert http.get("/api/v1/admin/metrics").status_code == 401
