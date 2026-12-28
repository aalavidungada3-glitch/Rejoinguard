"""Tests a running adapter from outside. RejoinGuard uses a remote adapter only after it passes.

This writes real data through the adapter, so point it at a test copy of the application.
It cannot prove what happens inside: a crash between the change and the receipt can be tested only
by the adapter's owner, with tests/test_p3_conformance.py."""
import json
import uuid
from concurrent.futures import ThreadPoolExecutor
import yaml
from sqlalchemy import text
from rejoinguard.contracts.envelope import Envelope
from rejoinguard.contracts.signing import operation_digest

class Probe:
    def __init__(self, adapter, samples: dict):
        """samples: `valid`, an operation that should work, and `impossible`, one that breaks
        the application's rule on an item that `valid` has just changed."""
        self.a, self.samples, self.results = adapter, samples, {}

    def op(self, which="valid", item=None, **extra) -> Envelope:
        fields = dict(self.samples[which])
        fields["resource_id"] = fields["resource_id"].replace("{n}", item or uuid.uuid4().hex[:12].upper())
        return Envelope(protocol_version="1", payload_schema_version=1, tenant_id="certify",
            application_id=self.samples["application_id"], client_id="certify", key_id="none",
            operation_id=extra.pop("operation_id", str(uuid.uuid4())), epoch=1, sequence=1,
            previous_operation_hash="", signature="", **fields, **extra)

    def look(self, op): return self.a.read_snapshot(op.resource_type, op.resource_id)
    def send(self, op, version=None):
        version = self.look(op).version if version is None else version
        return self.a.check_and_apply(op, operation_digest(op), version).outcome

    def run(self) -> dict[str, str]:
        """Returns {check: "ok" or what went wrong}."""
        for name in [n for n in dir(self) if n.startswith("check_")]:
            try:
                getattr(self, name)()
                self.results[name[6:]] = "ok"
            except Exception as e:
                self.results[name[6:]] = f"{type(e).__name__}: {e}"
        return self.results

    def expect(self, got, wanted):
        if got != wanted: raise AssertionError(f"expected {wanted}, got {got}")

    def unchanged(self, op, wanted, version=None):
        before = self.look(op)
        self.expect(self.send(op, version), wanted)
        self.expect(self.look(op), before)

    def check_commit_once(self):
        op = self.op(); before = self.look(op)
        self.expect(self.send(op, before.version), "COMMITTED")
        after = self.look(op)
        if after.version <= before.version or after.state == before.state:
            raise AssertionError("a commit must change the data and raise the version")
        self.unchanged(op, "ALREADY_COMMITTED", before.version)

    def check_same_id_with_other_content(self):
        op = self.op(); self.send(op)
        self.unchanged(op.model_copy(update={"key_id": "other"}), "IDEMPOTENCY_CONFLICT")

    def check_old_version(self):
        op = self.op(); self.unchanged(op, "CONFLICT", self.look(op).version + 7)

    def check_precondition(self):
        op = self.op()
        self.unchanged(self.op(client_precondition_version=self.look(op).version + 7), "PRECONDITION_FAILED")

    def check_broken_rule(self):
        item = uuid.uuid4().hex[:12].upper()
        self.expect(self.send(self.op(item=item)), "COMMITTED")
        self.unchanged(self.op("impossible", item=item), "INVALID")

    def check_cancel_stops_a_late_commit(self):
        op = self.op()
        self.expect(self.a.cancel(op, operation_digest(op)).outcome, "CANCELLED")
        self.unchanged(op, "CANCELLED")

    def check_cancel_after_commit(self):
        op = self.op(); self.send(op)
        self.expect(self.a.cancel(op, operation_digest(op)).outcome, "ALREADY_COMMITTED")

    def check_eight_at_once(self):
        item = uuid.uuid4().hex[:12].upper()
        ops = [self.op(item=item, operation_id=f"same-{item}")] * 4 + [self.op(item=item) for _ in range(4)]
        version = self.look(ops[0]).version
        with ThreadPoolExecutor(8) as pool:
            results = list(pool.map(lambda o: self.send(o, version), ops))
        self.expect(results.count("COMMITTED"), 1)

def load_samples(path) -> dict:
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)

def save_certificate(db, application_id, build, results) -> None:
    if not results or set(results.values()) != {"ok"}:
        raise ValueError("only a fully passed certification can be saved")
    with db.begin() as c:
        c.execute(text("""
            INSERT INTO adapter_certificates (application_id, build, checks)
            VALUES (:a, :b, CAST(:c AS jsonb)) ON CONFLICT (application_id, build)
            DO UPDATE SET checks = excluded.checks, passed_at = now()"""),
            {"a": application_id, "b": build, "c": json.dumps(results)})

def is_certified(db, application_id, build) -> bool:
    with db.connect() as c:
        return c.execute(text("SELECT count(*) FROM adapter_certificates"
                              " WHERE application_id = :a AND build = :b"),
                         {"a": application_id, "b": build}).scalar_one() == 1
