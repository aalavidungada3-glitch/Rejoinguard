from rejoinguard.contracts.ports import CommitResult, PolicyResult, Snapshot

class FakePolicy:
    def __init__(self, outcome="PASS"): self.outcome = outcome
    def authorize(self, op, limits): return None
    def derive_dependencies(self, op, snap): return []
    def evaluate(self, op, snap, pending, missing, evidence):
        return PolicyResult(outcome=self.outcome, reason="FAKE", bound_status="COMPLETE")
    def can_reorder(self, earlier, op, snap): return "UNSAFE"
    def reviewable_reasons(self): return []

class FakeAdapter:
    def __init__(self): self.version, self.receipts = 1, {}
    def describe(self): return {"invariants": ["fake"]}
    def read_snapshot(self, resource_type, resource_id):
        return Snapshot(version=self.version, state={"quantity": 100})
    def check_and_apply(self, op, digest, snapshot_version):
        key = (op.tenant_id, op.client_id, op.operation_id)
        if key in self.receipts:
            same = self.receipts[key] == digest
            return CommitResult(outcome="ALREADY_COMMITTED" if same else "IDEMPOTENCY_CONFLICT")
        if snapshot_version != self.version:
            return CommitResult(outcome="CONFLICT")
        self.receipts[key] = digest
        self.version += 1
        return CommitResult(outcome="COMMITTED", version=self.version)
    def cancel(self, op, digest): return CommitResult(outcome="CANCELLED")
