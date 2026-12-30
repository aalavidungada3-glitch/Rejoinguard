"""A small flood, on every test run. eval/load.py does the same with the complete system and more requests."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from fastapi.testclient import TestClient
from sqlalchemy import text
from rejoinguard.api import limits, main
from rejoinguard.intake import admission, placement

SYNC = "/api/v1/operations/sync"

def test_flood_from_one_client_does_not_stop_another(site, monkeypatch):
    monkeypatch.setattr(main, "get_db", lambda: site.rg)
    monkeypatch.setattr(limits, "PER_MINUTE", 100)
    monkeypatch.setattr(admission, "MAX_WAITING", 10)
    site.sql("UPDATE systems SET admin_limit = 100 WHERE system_id = 'PAYROLL'", site.app)
    honest, attacker = site.laptop("honest"), site.laptop("attacker")
    for _ in range(3): attacker.do("raise_limit", 5)            # held, and ahead of the honest work
    for n in range(27): attacker.do("grant_admin", f"field-flood-{n}")
    names = [f"field-honest-{n}" for n in range(6)]
    work = [honest.do("grant_admin", n) for n in names]

    def post(device, body):
        return TestClient(main.app).post(SYNC, json={"operations": [body]}, headers={"Authorization": f"Bearer {device.token}"})
    bodies = attacker.offline.unsent()
    assert post(attacker, bodies[0]).status_code == 200
    with ThreadPoolExecutor(8) as pool:
        flood = [pool.submit(post, attacker, b) for b in bodies[1:] * 4]
        saved = [post(honest, b) for b in honest.offline.unsent()]
        site.work()
        answers = {f.result().status_code for f in flood}
    assert answers == {200, 429}
    assert all(r.status_code == 200 and r.json()["results"][0]["stored"] for r in saved)
    for _ in range(5): site.work()
    assert [site.look(w)[0] for w in work] == ["COMMITTED"] * 6
    with site.rg.connect() as c:
        left = dict(c.execute(text("SELECT status, count(*) FROM operations WHERE client_id = 'attacker' GROUP BY 1")).all())
    assert left.get("QUARANTINED", 0) + left.get("VALIDATED", 0) <= placement.CLIENT_QUOTA and left["WAITING_DEPENDENCY"] <= 10

def test_one_login_cannot_keep_every_connection_busy(monkeypatch):
    """The refusal must not need a thread or the database, so this uses the limit alone."""
    monkeypatch.setattr(limits, "AT_ONCE", 2)
    async def story():
        go, answers = asyncio.Event(), []
        async def slow(scope, receive, send):
            await go.wait()
            await send({"type": "http.response.start", "status": 200, "headers": []})
        app = limits.OpenLimit(slow)
        async def send(m):
            if "status" in m: answers.append(m["status"])
        async def receive(): return {"type": "http.request", "body": b"", "more_body": False}
        def ask(login): return asyncio.create_task(app({"type": "http", "headers": [(b"authorization", login)]}, receive, send))
        tasks = [ask(b"a") for _ in range(5)] + [ask(b"b")]
        await asyncio.sleep(0)
        assert answers == [429] * 3                 # at once, while the other three are still open
        go.set()
        await asyncio.gather(*tasks)
        assert answers == [429] * 3 + [200] * 3 and not app.open
    asyncio.run(story())
