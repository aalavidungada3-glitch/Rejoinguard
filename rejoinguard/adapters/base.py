from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from rejoinguard.contracts.ports import CommitResult, Snapshot
from rejoinguard.contracts.signing import payload_hash

FIND_RECEIPT = """SELECT operation_digest, outcome, committed_version FROM applied_operations
  WHERE tenant_id = :t AND client_id = :c AND operation_id = :o"""
INSERT_RECEIPT = """INSERT INTO applied_operations
  (tenant_id, client_id, operation_id, operation_digest, payload_hash, outcome, committed_version)
  VALUES (:t, :c, :o, :d, :p, :outcome, :v)"""

class SqlAdapter:
    """The safe commit steps, shared by every application. An application adds only:
      read(c, resource_type, resource_id, lock) -> (version, state)
      change(c, op, version, state) -> new version, or None if its rule would be broken"""
    invariant = ""

    def __init__(self, db): self.db = db
    def read(self, c, resource_type, resource_id, lock): raise NotImplementedError
    def change(self, c, op, version, state): raise NotImplementedError

    def describe(self):
        return {"invariants": [self.invariant], "atomic_receipt": True, "versioned": True}

    def read_snapshot(self, resource_type, resource_id) -> Snapshot:
        with self.db.connect() as c:
            version, state = self.read(c, resource_type, resource_id, lock=False)
        return Snapshot(version=version, state=state)

    def check_and_apply(self, op, digest, snapshot_version) -> CommitResult:
        ids = {"t": op.tenant_id, "c": op.client_id, "o": op.operation_id}
        try:
            with self.db.begin() as c:
                c.execute(text("SET LOCAL statement_timeout = '8s'"))
                version, state = self.read(c, op.resource_type, op.resource_id, lock=True)
                done = self._receipt(c, ids, digest)
                if done:
                    return done
                want = op.client_precondition_version
                if want is not None and want != version:
                    return CommitResult(outcome="PRECONDITION_FAILED", version=version)
                if snapshot_version != version:
                    return CommitResult(outcome="CONFLICT", version=version)
                new_version = self.change(c, op, version, state)
                if new_version is None:
                    return CommitResult(outcome="INVALID", version=version)
                c.execute(text(INSERT_RECEIPT), ids | {"d": digest, "p": payload_hash(op),
                          "outcome": "COMMITTED", "v": new_version})
            return CommitResult(outcome="COMMITTED", version=new_version)   # after the commit
        except DBAPIError:
            return CommitResult(outcome="RETRYABLE_ERROR")

    def cancel(self, op, digest) -> CommitResult:
        """Leaves a CANCELLED receipt, so a late commit of the same operation is refused."""
        ids = {"t": op.tenant_id, "c": op.client_id, "o": op.operation_id}
        try:
            with self.db.begin() as c:
                c.execute(text("SET LOCAL statement_timeout = '8s'"))
                c.execute(text(INSERT_RECEIPT + " ON CONFLICT DO NOTHING"), ids | {
                    "d": digest, "p": payload_hash(op), "outcome": "CANCELLED", "v": None})
                result = self._receipt(c, ids, digest)
            return result
        except DBAPIError:
            return CommitResult(outcome="RETRYABLE_ERROR")

    def _receipt(self, c, ids, digest) -> CommitResult | None:
        r = c.execute(text(FIND_RECEIPT), ids).mappings().first()
        if r is None:
            return None
        if r["operation_digest"] != digest:
            return CommitResult(outcome="IDEMPOTENCY_CONFLICT")
        if r["outcome"] == "CANCELLED":
            return CommitResult(outcome="CANCELLED")
        return CommitResult(outcome="ALREADY_COMMITTED", version=r["committed_version"])
