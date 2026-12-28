from typing import Annotated, Any, Literal
from pydantic import BaseModel, ConfigDict, Field

Id = Annotated[str, Field(min_length=1, max_length=200)]     # short enough for a database index

class Dep(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    client_id: Id
    operation_id: Id

class Envelope(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    protocol_version: Literal["1"]
    payload_schema_version: int
    tenant_id: Id
    application_id: Id
    client_id: Id
    operation_id: Id
    epoch: int = Field(ge=1)
    sequence: int = Field(ge=1)
    action: Id
    resource_type: Id
    resource_id: Id
    payload: dict[str, Any]
    previous_operation_hash: str = Field(max_length=64)
    key_id: Id
    declared_dependencies: list[Dep] = []
    supersedes_operation_id: Id | None = None
    client_precondition_version: int | None = None
    signature: str = Field(max_length=128)

