import json
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import Field, field_validator

from app.engine.execution_context import MAX_EXECUTION_INPUT_BYTES
from app.schemas.auth import StrictRequest

ExecutionStatusValue = Literal[
    "pending",
    "running",
    "paused",
    "succeeded",
    "failed",
    "cancelled",
]
NodeExecutionStatusValue = Literal[
    "pending",
    "ready",
    "running",
    "succeeded",
    "failed",
    "skipped",
    "cancelled",
]


class ExecutionStartRequest(StrictRequest):
    version_number: int | None = Field(default=None, ge=1)
    input: dict[str, Any] = Field(default_factory=dict)

    @field_validator("input")
    @classmethod
    def bound_input(cls, value: dict[str, Any]) -> dict[str, Any]:
        try:
            serialized = json.dumps(value, separators=(",", ":"), allow_nan=False)
        except (RecursionError, TypeError, ValueError) as exc:
            raise ValueError("Execution input must contain only JSON data") from exc
        if len(serialized.encode("utf-8")) > MAX_EXECUTION_INPUT_BYTES:
            raise ValueError("Execution input exceeds 256 KiB")
        return value


class ExecutionSummary(StrictRequest):
    id: UUID
    workspace_id: UUID
    workflow_id: UUID
    workflow_name: str
    workflow_version_id: UUID
    version_number: int
    status: ExecutionStatusValue
    trigger_type: str
    input: dict[str, Any]
    output: Any = None
    error_category: str | None
    error_message: str | None
    created_at: datetime
    started_at: datetime | None
    completed_at: datetime | None
    duration_ms: int | None
    cancellation_requested: bool


class NodeExecutionResponse(StrictRequest):
    id: UUID
    execution_id: UUID
    node_key: str
    node_type: str
    status: NodeExecutionStatusValue
    attempt_number: int
    input: Any = None
    output: Any = None
    error_category: str | None
    error_message: str | None
    started_at: datetime | None
    completed_at: datetime | None
    duration_ms: int | None


class ExecutionDetailResponse(ExecutionSummary):
    nodes: list[NodeExecutionResponse]


class ExecutionEventResponse(StrictRequest):
    id: UUID
    execution_id: UUID
    node_execution_id: UUID | None
    node_key: str | None
    event_type: str
    status: str | None
    message: str
    metadata: dict[str, Any]
    occurred_at: datetime


class ExecutionPage(StrictRequest):
    items: list[ExecutionSummary]
    total: int
    limit: int
    offset: int


class ExecutionOutputResponse(StrictRequest):
    status: ExecutionStatusValue
    output: Any = None
