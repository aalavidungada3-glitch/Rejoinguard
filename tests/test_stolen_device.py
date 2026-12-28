"""What a revoked key can still do: nothing, until a reviewer has looked."""
import pytest
from sqlalchemy import text
from rejoinguard import registry
from rejoinguard.adapters.access import AccessAdapter
from rejoinguard.engine import evaluate
from rejoinguard.engine.review import confirm
from rejoinguard.intake.auth import find_principal
from rejoinguard.intake.enroll import contain_device, revoke_key
from rejoinguard.policies.access import AccessPolicy

HELD, DONE = ("QUARANTINED", "KEY_REVOKED_REVIEW"), ("COMMITTED", "OK")

def stolen(site):
    """Laptop a sent two requests that are still waiting behind a held one of laptop b."""
    a, b = site.laptop("a"), site.laptop("b")
    first = b.do("raise_limit", 1); b.sync()
    more, late = a.do("raise_limit", 2), a.do("grant_admin", "field-evil"); a.sync()
    return a, first, more, late

def test_unfinished_work_waits_for_a_reviewer(site, monkeypatch):
    monkeypatch.setattr(AccessPolicy, "can_reorder", lambda *a: "UNSAFE")       # nothing may pass here
    a, first, more, late = stolen(site); site.work()
    assert site.look(late)[0] == "ACCEPTED_PENDING_COMMIT"
    assert contain_device(site.rg, "t1", "a") == 2
    confirm(site.rg, site.reviewer, site.uid(first), True, "known request"); site.work()
    assert site.look(more) == site.look(late) == HELD                          # was committed before this protection
    assert site.system() == (5, ["field-old", "root-admin"])
    confirm(site.rg, site.reviewer, site.uid(late), False, "sent by the thief")
    confirm(site.rg, site.reviewer, site.uid(more), True, "sent before the theft"); site.work()
    assert site.look(late) == ("REJECTED", "KEY_REVOKED_DECLINED")
    assert site.look(more) == ("QUARANTINED", "REVIEW_REQUIRED")                # allowed is not yet approved
    confirm(site.rg, site.reviewer, site.uid(more), True, "approved"); site.work()
    assert site.look(more) == DONE and site.system()[0] == 7

def test_contain_stops_login_and_new_work(site):
    a = site.laptop("a"); a.do("grant_admin", "field-x"); body = a.offline.unsent()
    assert contain_device(site.rg, "t1", "a") == 0
    assert find_principal(site.rg, a.token) is None
    assert a.send(body)[0]["reason"] == "KEY_REVOKED"           # even with a login that was still open
    assert contain_device(site.rg, "t1", "nobody") is None and contain_device(site.rg, "t2", "a") is None

def test_other_devices_are_not_held(site):
    a, first, more, late = stolen(site); contain_device(site.rg, "t1", "a")
    b = site.laptop("c"); good = b.do("revoke_admin", "field-old"); b.sync(); site.work()
    assert site.look(good) == DONE and site.look(more) == HELD

def test_revoked_between_decision_and_commit(site, monkeypatch):
    """The narrowest gap: the engine has just said yes when the key is revoked."""
    a = site.laptop("a"); o = a.do("grant_admin", "field-x"); a.sync()
    real = evaluate.save_decision
    def slow(*args):
        answer = real(*args)
        revoke_key(site.rg, "t1", "a", "k1")
        return answer
    monkeypatch.setattr(evaluate, "save_decision", slow)
    site.work()
    assert site.look(o) == HELD and "field-x" not in site.system()[1]

@pytest.mark.parametrize("happened", [True, False])
def test_commit_without_an_answer_when_the_key_is_revoked(site, happened):
    """If it happened, it stays done. If not, it is cancelled and can never happen later."""
    class Silent(AccessAdapter):
        broken = True
        def check_and_apply(self, *args):
            if not self.broken: return super().check_and_apply(*args)
            if happened: super().check_and_apply(*args)
            raise TimeoutError()
    adapter = Silent(site.app); registry.register("access", AccessPolicy(), adapter)
    a = site.laptop("a"); o = a.do("grant_admin", "field-x"); a.sync(); site.work()
    assert site.look(o)[0] == "ACCEPTED_PENDING_COMMIT"
    contain_device(site.rg, "t1", "a"); adapter.broken = False
    site.sql("UPDATE commit_intents SET updated_at = now() - interval '1 hour'"); site.work()
    assert site.look(o) == (DONE if happened else ("CLOSED", "KEY_REVOKED"))
    assert ("field-x" in site.system()[1]) == happened

def test_containing_is_logged(site):
    site.laptop("a"); contain_device(site.rg, "t1", "a", "admin-7")
    with site.rg.connect() as c:
        row = c.execute(text("SELECT actor, target FROM audit_logs WHERE action = 'CONTAIN_DEVICE'")).mappings().one()
    assert (row["actor"], row["target"]) == ("admin-7", "a")
