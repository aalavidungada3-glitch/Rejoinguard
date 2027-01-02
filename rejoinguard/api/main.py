import json
import os
from functools import lru_cache
from typing import Annotated, Literal
from uuid import UUID
from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse, PlainTextResponse
from pydantic import AfterValidator, BaseModel, Field
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from rejoinguard import registry
from rejoinguard.api import limits, metrics
from rejoinguard.api.limits import BodyLimit, OpenLimit
from rejoinguard.bootstrap import register_apps
from rejoinguard.contracts.canonical import MAX_OPERATION
from rejoinguard.db.audit import audit
from rejoinguard.db.engine import connect
from rejoinguard.engine import review
from rejoinguard.intake import daily_limit, epochs
from rejoinguard.intake.admission import submit
from rejoinguard.intake.auth import find_principal
from rejoinguard.intake.enroll import (
    contain_device, enroll_client, replace_grants, replace_token, revoke_key, set_client_status)
from rejoinguard.risk.forest import Signals
from rejoinguard.risk.reasons import reasons

def without_nul(value):
    """PostgreSQL cannot store the NUL character, so it is refused here instead of crashing later."""
    if "\\u0000" in json.dumps(value):
        raise ValueError("the NUL character is not allowed")
    return value

Text = Annotated[str, AfterValidator(without_nul)]
NO_STORE = {"Cache-Control": "no-store"}        # after an update, the browser must not show the old page

app = FastAPI(title="RejoinGuard", docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(BodyLimit)
app.add_middleware(OpenLimit)           # the last one added runs first

@lru_cache
def get_db():
    register_apps(decide_only=True)      # the API never needs access to an application's data
    return connect(os.environ["RG_DB"])

def current_user(authorization: str = Header(default="")) -> dict:
    scheme, _, token = authorization.partition(" ")
    user = find_principal(get_db(), token) if scheme == "Bearer" and token else None
    if user is None:
        raise HTTPException(401, "invalid token")
    spend(user)
    return user

def spend(user, cost=1):
    if not limits.within_rate(get_db(), user["principal_id"], cost):
        raise HTTPException(429, "too many requests", headers={"Retry-After": "60"})

def log_denied(user, target, outcome):
    with get_db().begin() as c:
        audit(c, user["tenant_id"], user["principal_id"], "ACCESS", target, outcome)

class SyncRequest(BaseModel):
    # each item is the exact JSON text that the device signed and saved
    operations: list[Annotated[str, Field(max_length=MAX_OPERATION)]] = Field(min_length=1, max_length=100)

if os.environ.get("DEMO_PAGE") == "1":      # leave this off in production
    @app.get("/demo", include_in_schema=False)
    def demo_page():
        return FileResponse("apps/demo/index.html", media_type="text/html", headers=NO_STORE)

    @lru_cache
    def access_view():      # a database user that can only read
        return connect(os.environ["ACCESS_VIEW_DB"])

    @app.get("/demo/state", include_in_schema=False)
    def demo_state(user: dict = Depends(current_user)):
        """What the protected application looks like now. Only the demo page needs this."""
        need(user, "ADMIN", "REVIEWER")
        with access_view().connect() as c:
            systems = c.execute(text("SELECT system_id, admin_limit FROM systems ORDER BY system_id")).mappings().all()
            admins = c.execute(text("SELECT system_id, username, granted_by FROM system_admins"
                                    " ORDER BY granted_at, username")).mappings().all()
            codes = c.execute(text("SELECT code_id, used_by FROM access_codes ORDER BY code_id")).mappings().all()
        return {"systems": [dict(s) | {"admins": [dict(a) for a in admins if a["system_id"] == s["system_id"]]}
                            for s in systems], "codes": [dict(x) for x in codes]}

    @app.get("/demo/sdk.js", include_in_schema=False)
    def demo_sdk():
        return FileResponse("sdk/typescript/dist/index.js", media_type="text/javascript", headers=NO_STORE)

@app.get("/api/v1/health")
def health():
    return {"status": "ok"}

@app.get("/api/v1/ready")
def ready():
    """Health says the process runs. Ready says that it can also reach its database."""
    try:
        with get_db().connect() as c:
            c.execute(text("SELECT 1"))
    except Exception:
        raise HTTPException(503, "database not reachable") from None
    return {"status": "ready"}

@app.post("/api/v1/operations/sync")
def sync(body: SyncRequest, user: dict = Depends(current_user)):
    need(user, "CLIENT")
    spend(user, len(body.operations))
    return {"results": [metrics.measured(user["tenant_id"], lambda: submit(get_db(), user, raw)) for raw in body.operations]}

@app.get("/api/v1/operations/{uid}")
def status(uid: UUID, user: dict = Depends(current_user)):
    with get_db().connect() as c:
        row = c.execute(text("""
            SELECT operation_uid, operation_id, client_id, status, reason_code FROM operations
            WHERE operation_uid = :u AND tenant_id = :t"""),
            {"u": str(uid), "t": user["tenant_id"]}).mappings().first()
    if row is None or (user["role"] == "CLIENT" and row["client_id"] != user["client_id"]):
        log_denied(user, uid, "404")
        raise HTTPException(404, "not found")
    return {"operation_uid": str(row["operation_uid"]), "operation_id": row["operation_id"],
            "status": row["status"], "reason": row["reason_code"]}

@app.get("/api/v1/checkpoints/current")
def checkpoint(user: dict = Depends(current_user)):
    """last_verified_seq: received and trusted. settled_seq: finished in the application."""
    need(user, "CLIENT")
    with get_db().connect() as c:
        row = c.execute(text("""
            SELECT s.epoch, s.last_verified_seq, s.last_op_hash,
              coalesce(a.settled_seq, 0) AS settled_seq, a.settled_hash
            FROM submission_checkpoints s JOIN clients k
              ON k.tenant_id = s.tenant_id AND k.client_id = s.client_id AND k.current_epoch = s.epoch
            LEFT JOIN application_checkpoints a
              ON a.tenant_id = s.tenant_id AND a.client_id = s.client_id AND a.epoch = s.epoch
            WHERE s.tenant_id = :t AND s.client_id = :c"""),
            {"t": user["tenant_id"], "c": user["client_id"]}).mappings().one()
    # work the device must sign again if it has moved to a new epoch
    return dict(row) | {"replaceable": epochs.replaceable(get_db(), user["tenant_id"], user["client_id"])}

# ---- reviewers

def need(user, *roles):
    if user["role"] not in roles:
        log_denied(user, "endpoint for " + " or ".join(roles), "403")
        raise HTTPException(403, "not allowed for this role")

@app.get("/api/v1/quarantine")
def quarantine(user: dict = Depends(current_user)):
    need(user, "REVIEWER", "ADMIN")
    with get_db().connect() as c:
        rows = c.execute(text("""
            SELECT o.operation_uid, o.client_id, o.envelope ->> 'action' AS action,
                   o.envelope ->> 'resource_id' AS resource_id, o.envelope -> 'payload' AS payload,
                   q.reason_code, q.blocking_since IS NOT NULL AS blocking
            FROM operations o JOIN quarantine_records q USING (operation_uid)
            WHERE o.tenant_id = :t AND o.status = 'QUARANTINED'
            ORDER BY q.blocking_since NULLS LAST, q.created_at LIMIT 200"""),
            {"t": user["tenant_id"]}).mappings().all()
        # the oldest of each device and item come first, so one device cannot push the others off the list
        held = c.execute(text("""
            SELECT operation_uid, client_id, action, resource_id, payload, reason_code, resource_key, application_id, r.features FROM (
              SELECT operation_uid, client_id, envelope ->> 'action' AS action, envelope ->> 'resource_id' AS resource_id,
                envelope -> 'payload' AS payload, reason_code, resource_key, application_id, chain_verified_at,
                row_number() OVER (PARTITION BY client_id, resource_key ORDER BY epoch, sequence) AS place
              FROM operations WHERE tenant_id = :t AND status = 'WAITING_DEPENDENCY' AND reason_code = ANY(:holds)) x
            LEFT JOIN risk_scores r USING (operation_uid)
            ORDER BY place, chain_verified_at LIMIT 200"""),
            {"t": user["tenant_id"], "holds": list(daily_limit.HOLDS)}).mappings().all()
        line = lambda r: (r["client_id"], r["resource_key"], r["action"])
        used = {x: daily_limit.usage(c, user["tenant_id"], *x) for x in {line(r) for r in held}}
    quarantined = [dict(r) | {"operation_uid": str(r["operation_uid"]), "before_queue": False} for r in rows]
    before = [{k: v for k, v in r.items() if k not in ("resource_key", "application_id", "features")} | unusual(r) | {"operation_uid": str(r["operation_uid"]), "blocking": False,
        "before_queue": True, "free_used_24h": used[line(r)].committed, "allowed_24h": used[line(r)].allowed} for r in held]
    return {"operations": quarantined + before}

def unusual(row) -> dict:
    """What is unusual about a request that its risk score holds, in words. The score itself is not shown."""
    if row["reason_code"] != daily_limit.RISK:
        return {}
    policy = registry.lookup(row["application_id"])[0] if registry.known(row["application_id"]) else None
    return {"unusual": reasons(Signals(**row["features"]) if row["features"] else None, row["action"], getattr(policy, "words", {}).get(row["action"]))}

class ReviewRequest(BaseModel):
    kind: Literal["CONFIRMATION", "CLOSURE"]
    satisfied: bool = False         # used only for CONFIRMATION
    justification: Text = Field(min_length=1, max_length=1000)

@app.post("/api/v1/review/{uid}")
def add_review(uid: UUID, body: ReviewRequest, user: dict = Depends(current_user)):
    try:
        if body.kind == "CLOSURE":
            review.close(get_db(), user, str(uid), body.justification)
        else:
            review.confirm(get_db(), user, str(uid), body.satisfied, body.justification)
    except review.ReviewError as e:
        code = {"FORBIDDEN": 403, "NOT_FOUND": 404}.get(e.code, 409)
        raise HTTPException(code, "not found" if code == 404 else e.code) from None
    return {"recorded": True}

# ---- administrators

def usable_limits(limits: dict) -> dict:
    daily_limit.strictest([limits])
    return limits

class Grant(BaseModel):
    action: Text
    resource_type: Text
    resource_scope: Text
    limits: Annotated[dict, AfterValidator(without_nul), AfterValidator(usable_limits)] = {}

    def row(self):
        return (self.action, self.resource_type, self.resource_scope, self.limits)

class NewClient(BaseModel):
    application_id: Text
    client_id: str = Field(pattern=r"^[A-Za-z0-9._-]{1,64}$")
    public_key: str = Field(pattern=r"^[0-9a-f]{64}$")
    grants: list[Grant]

@app.post("/api/v1/admin/clients")
def add_client(body: NewClient, user: dict = Depends(current_user)):
    need(user, "ADMIN")
    if not registry.known(body.application_id):
        raise HTTPException(422, "unknown application")
    try:
        token = enroll_client(get_db(), user["tenant_id"], body.application_id, body.client_id,
                              bytes.fromhex(body.public_key), [g.row() for g in body.grants],
                              actor=user["principal_id"])
    except IntegrityError:
        raise HTTPException(409, "client already exists") from None
    return {"token": token}         # shown only once

@app.post("/api/v1/admin/clients/{client_id}/grants")
def set_grants(client_id: Text, body: list[Grant], user: dict = Depends(current_user)):
    need(user, "ADMIN")
    if not replace_grants(get_db(), user["tenant_id"], client_id, [g.row() for g in body],
                          user["principal_id"]):
        raise HTTPException(404, "not found")
    return {"grants": len(body)}

@app.post("/api/v1/admin/clients/{client_id}/keys/{key_id}/revoke")
def revoke(client_id: Text, key_id: Text, user: dict = Depends(current_user)):
    need(user, "ADMIN")
    if not revoke_key(get_db(), user["tenant_id"], client_id, key_id, user["principal_id"]):
        raise HTTPException(404, "not found")
    return {"revoked": True}

@app.post("/api/v1/admin/clients/{client_id}/contain")
def contain(client_id: Text, user: dict = Depends(current_user)):
    """One step for a stolen device. Its unfinished work then waits for a reviewer."""
    need(user, "ADMIN")
    unfinished = contain_device(get_db(), user["tenant_id"], client_id, user["principal_id"])
    if unfinished is None:
        raise HTTPException(404, "not found")
    return {"contained": True, "unfinished_operations": unfinished}

@app.get("/api/v1/admin/audit")
def audit_log(user: dict = Depends(current_user)):
    """The newest 100 security events of this tenant."""
    need(user, "ADMIN")
    with get_db().connect() as c:
        rows = c.execute(text("""
            SELECT a.created_at, coalesce(p.client_id, p.role, a.actor) AS actor, a.action, a.target, a.outcome
            FROM audit_logs a LEFT JOIN principals p ON CAST(p.principal_id AS text) = a.actor
            WHERE a.tenant_id = :t ORDER BY a.id DESC LIMIT 100"""), {"t": user["tenant_id"]}).mappings().all()
    return {"events": [dict(r) | {"created_at": r["created_at"].isoformat(timespec="milliseconds")} for r in rows]}

@app.get("/api/v1/admin/metrics")
def metrics_report(user: dict = Depends(current_user)):
    """For Prometheus: counts of accepted, refused and held requests, and how long they take."""
    need(user, "ADMIN")
    return PlainTextResponse(metrics.report(get_db(), user["tenant_id"]), media_type="text/plain; version=0.0.4", headers=NO_STORE)

@app.post("/api/v1/admin/clients/{client_id}/token")
def new_client_token(client_id: Text, user: dict = Depends(current_user)):
    need(user, "ADMIN")
    token = replace_token(get_db(), user["tenant_id"], client_id, user["principal_id"])
    if token is None:
        raise HTTPException(404, "not found")
    return {"token": token}         # shown only once

class ClientStatus(BaseModel):
    status: Literal["ACTIVE", "DISABLED"]

@app.post("/api/v1/admin/clients/{client_id}/status")
def client_status(client_id: Text, body: ClientStatus, user: dict = Depends(current_user)):
    need(user, "ADMIN")
    if not set_client_status(get_db(), user["tenant_id"], client_id, body.status, user["principal_id"]):
        raise HTTPException(404, "not found")
    return {"status": body.status}

class NewEpoch(BaseModel):
    reason: Text = Field(min_length=1, max_length=200)
    key_id: Text | None = None
    public_key: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")

@app.post("/api/v1/admin/clients/{client_id}/epoch")
def new_epoch(client_id: Text, body: NewEpoch, user: dict = Depends(current_user)):
    need(user, "ADMIN")
    if (body.key_id is None) != (body.public_key is None):
        raise HTTPException(422, "send key_id and public_key together")
    key = (body.key_id, bytes.fromhex(body.public_key)) if body.key_id else None
    epoch = epochs.open_epoch(get_db(), user["tenant_id"], client_id, body.reason,
                              str(user["principal_id"]), key)
    if epoch is None:
        raise HTTPException(404, "not found")
    return {"epoch": epoch}
