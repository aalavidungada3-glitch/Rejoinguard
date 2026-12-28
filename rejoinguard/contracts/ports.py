from typing import Literal, Protocol
from pydantic import BaseModel
from .envelope import Envelope

class Snapshot(BaseModel):
    version: int
    state: dict

class PolicyResult(BaseModel):
    outcome: Literal["PASS", "FAIL", "UNKNOWN"]
    reason: str
    bound_status: Literal["COMPLETE", "CONSERVATIVE", "UNBOUNDED"]

class CommitResult(BaseModel):
    outcome: Literal["COMMITTED", "ALREADY_COMMITTED", "PRECONDITION_FAILED",
                     "CONFLICT", "INVALID", "IDEMPOTENCY_CONFLICT",
                     "RETRYABLE_ERROR", "CANCELLED"]
    version: int | None = None

class Policy(Protocol):
    def authorize(self, op: Envelope, limits: dict) -> str | None: ...  # None = allowed
    def derive_dependencies(self, op: Envelope, snap: Snapshot) -> list[dict]: ...
    def evaluate(self, op: Envelope, snap: Snapshot, pending: list[Envelope],
                 missing: list[str], evidence: list[dict]) -> PolicyResult: ...
    def can_reorder(self, earlier: list[Envelope], op: Envelope,
                    snap: Snapshot) -> Literal["SAFE", "UNSAFE", "UNKNOWN"]: ...
    def reviewable_reasons(self) -> list[str]: ...

class Adapter(Protocol):
    def describe(self) -> dict: ...
    def read_snapshot(self, resource_type: str, resource_id: str) -> Snapshot: ...
    def check_and_apply(self, op: Envelope, digest: str,
                        snapshot_version: int) -> CommitResult: ...
    def cancel(self, op: Envelope, digest: str) -> CommitResult: ...
