"""Turns any adapter into a small web service that runs beside its application."""
import hashlib
import hmac
import inspect
from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel
from rejoinguard.api.limits import BodyLimit
from rejoinguard.contracts.envelope import Envelope
from rejoinguard.contracts.signing import operation_digest

class Request(BaseModel):
    build: str              # the build that RejoinGuard has certified

class SnapshotRequest(Request):
    resource_type: str
    resource_id: str

class CancelRequest(Request):
    operation: Envelope
    digest: str

class ApplyRequest(CancelRequest):
    snapshot_version: int

def build_of(adapter) -> str:
    """Changes whenever the code of the adapter, or of the classes it extends, changes."""
    code = "".join(inspect.getsource(k) for k in type(adapter).__mro__ if k is not object)
    return hashlib.sha256(code.encode()).hexdigest()[:16]

def create_adapter_app(adapter, secrets: str) -> FastAPI:
    """secrets: one, or two separated by a comma. While a secret is being changed, both work."""
    accepted = [s.strip() for s in secrets.split(",")]
    if any(len(s) < 16 for s in accepted):
        raise ValueError("an adapter secret must have at least 16 characters")
    build = build_of(adapter)
    app = FastAPI(title="RejoinGuard adapter", docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(BodyLimit, limit=100_000)

    def trusted(authorization: str = Header(default="")) -> bool:
        if not any([hmac.compare_digest(authorization.encode(), f"Bearer {s}".encode()) for s in accepted]):
            raise HTTPException(401, "wrong secret")
        return True

    def same_build(body: Request):
        if body.build != build:
            raise HTTPException(409, "this is a different build")

    def checked(body: CancelRequest):
        same_build(body)
        if operation_digest(body.operation) != body.digest:
            raise HTTPException(422, "digest does not match the operation")
        return body.operation, body.digest

    def answer(result):
        return result.model_dump() | {"build": build}

    @app.post("/describe")
    def describe(ok: bool = Depends(trusted)):
        return adapter.describe() | {"build": build}

    @app.post("/snapshot")
    def snapshot(body: SnapshotRequest, ok: bool = Depends(trusted)):
        same_build(body)
        return answer(adapter.read_snapshot(body.resource_type, body.resource_id))

    @app.post("/apply")
    def apply(body: ApplyRequest, ok: bool = Depends(trusted)):
        return answer(adapter.check_and_apply(*checked(body), body.snapshot_version))

    @app.post("/cancel")
    def cancel(body: CancelRequest, ok: bool = Depends(trusted)):
        return answer(adapter.cancel(*checked(body)))

    return app
