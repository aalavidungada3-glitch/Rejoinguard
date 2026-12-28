import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from rejoinguard.adapters.booking import BookingAdapter
from rejoinguard.adapters.certify import Probe, is_certified, load_samples, save_certificate
from rejoinguard.adapters.http_server import build_of, create_adapter_app
from rejoinguard.contracts.ports import CommitResult
from rejoinguard.contracts.signing import operation_digest
from tests.test_p3_plug_and_play import SECRET, remote

SAMPLES = load_samples("apps/booking/samples.yaml")

def serve(adapter): return TestClient(create_adapter_app(adapter, SECRET))

class NoReceipt(BookingAdapter):
    """Forgets every operation, so a retry is not recognised."""
    def _receipt(self, c, ids, digest): return None

class Liar(BookingAdapter):
    """Says COMMITTED without doing anything."""
    def check_and_apply(self, op, digest, version): return CommitResult(outcome="COMMITTED", version=1)

class NoVersionCheck(BookingAdapter):
    def check_and_apply(self, op, digest, version):
        with self.db.connect() as c: now = self.read(c, op.resource_type, op.resource_id, False)[0]
        return super().check_and_apply(op, digest, now)

class CannotCancel(BookingAdapter):
    def cancel(self, op, digest): return CommitResult(outcome="CANCELLED")

def test_the_real_adapter_passes_all_checks(booking_db):
    results = Probe(remote(serve(BookingAdapter(booking_db))), SAMPLES).run()
    assert len(results) == 8 and set(results.values()) == {"ok"}, results

@pytest.mark.parametrize("bad", [NoReceipt, Liar, NoVersionCheck, CannotCancel])
def test_wrong_adapters_fail_whatever_they_claim(rg_db, booking_db, bad):
    adapter = bad(booking_db)
    assert adapter.describe()["atomic_receipt"] is True         # it claims to be safe
    results = Probe(remote(serve(adapter)), SAMPLES).run()
    assert set(results.values()) != {"ok"}
    with pytest.raises(ValueError): save_certificate(rg_db, "booking", "x", results)

def test_only_the_certified_build_is_used(rg_db, booking_db):
    good, other = BookingAdapter(booking_db), Liar(booking_db)
    save_certificate(rg_db, "booking", build_of(good), {"all": "ok"})
    check = lambda build: is_certified(rg_db, "booking", build)
    client = remote(serve(good), certified=check)
    assert client.read_snapshot("booking", "R").version == 0
    client.http = serve(other)                                  # someone replaces the service
    for _ in range(2):
        with pytest.raises(ConnectionError): client.read_snapshot("booking", "R")
    with pytest.raises(ConnectionError, match="not certified"):
        remote(serve(other), certified=check).read_snapshot("booking", "R")

def test_a_replaced_service_refuses_to_commit(booking_db):
    client = remote(serve(BookingAdapter(booking_db)))
    probe = Probe(client, SAMPLES); op = probe.op(); probe.look(op)
    client.http = serve(NoReceipt(booking_db))
    assert client.check_and_apply(op, "x", 0).outcome == "RETRYABLE_ERROR"
    with booking_db.connect() as c:
        assert c.execute(text("SELECT count(*) FROM bookings")).scalar_one() == 0

def test_changing_the_secret_without_downtime(booking_db):
    service = TestClient(create_adapter_app(BookingAdapter(booking_db), f"new-secret-1234567, {SECRET}"))
    for secret in (SECRET, "new-secret-1234567"):
        assert remote(service, secret).read_snapshot("booking", "R").version == 0

def test_a_replaced_service_cannot_pretend_to_cancel(booking_db):
    """It would make RejoinGuard close an operation that may still happen."""
    client = remote(serve(BookingAdapter(booking_db)))
    op = Probe(client, SAMPLES).op()
    client.read_snapshot("booking", "R")
    client.http = serve(CannotCancel(booking_db))
    assert client.cancel(op, operation_digest(op)).outcome == "RETRYABLE_ERROR"

@pytest.mark.parametrize("action", ["cancel", "apply"])
def test_first_request_after_a_restart_is_certified_too(booking_db, action):
    """After a restart, the engine asks about unfinished work before it reads anything."""
    client = remote(serve(Liar(booking_db)), certified=lambda build: False)
    op = Probe(client, SAMPLES).op(); digest = operation_digest(op)
    result = client.cancel(op, digest) if action == "cancel" else client.check_and_apply(op, digest, 0)
    assert result.outcome == "RETRYABLE_ERROR"

def test_unfinished_work_continues_after_a_certified_upgrade(booking_db):
    class NewVersion(BookingAdapter):
        """A different build with the same behaviour."""
    client = remote(serve(BookingAdapter(booking_db)))
    op = Probe(client, SAMPLES).op(); digest = operation_digest(op)
    client.read_snapshot("booking", "R")
    client.http = serve(NewVersion(booking_db))
    assert client.check_and_apply(op, digest, 0).outcome == "RETRYABLE_ERROR"   # notices the change
    assert client.check_and_apply(op, digest, 0).outcome == "COMMITTED"         # then carries on

def test_a_certificate_can_be_withdrawn(booking_db):
    valid = [True]
    client = remote(serve(BookingAdapter(booking_db)), certified=lambda build: valid[0])
    client.read_snapshot("booking", "R")
    valid[0] = False
    with pytest.raises(ConnectionError, match="withdrawn"): client.read_snapshot("booking", "R")

def test_old_clients_without_a_build_are_refused(booking_db):
    r = serve(BookingAdapter(booking_db)).post("/snapshot", json={"resource_type": "booking", "resource_id": "R"},
                                               headers={"Authorization": f"Bearer {SECRET}"})
    assert r.status_code == 422
