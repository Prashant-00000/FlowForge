import json
import math
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.engine.node_registry import MAX_CONFIG_BYTES, has_plaintext_secret
from app.schemas.auth import StrictRequest


class GraphNode(StrictRequest):
    id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    type: str = Field(min_length=1, max_length=50)
    label: str | None = Field(default=None, max_length=120)
    config: dict[str, Any] = Field(default_factory=dict)
    position: dict[str, float] = Field(
        default_factory=lambda: {"x": 0.0, "y": 0.0},
    )

    @field_validator("config")
    @classmethod
    def bound_config(cls, value: dict[str, Any]) -> dict[str, Any]:
        try:
            serialized = json.dumps(value, separators=(",", ":"), allow_nan=False)
        except (TypeError, ValueError) as exc:
            raise ValueError("Node configuration must be JSON data") from exc
        if len(serialized.encode("utf-8")) > MAX_CONFIG_BYTES:
            raise ValueError("Node configuration exceeds 16 KiB")
        if has_plaintext_secret(value):
            raise ValueError("Workflow configuration cannot contain plaintext credentials")
        return value

    @field_validator("position")
    @classmethod
    def validate_position(cls, value: dict[str, float]) -> dict[str, float]:
        if set(value) != {"x", "y"}:
            raise ValueError("Position must contain only x and y coordinates")
        if any(not math.isfinite(number) or abs(number) > 100_000 for number in value.values()):
            raise ValueError("Position coordinates must be finite and within ±100000")
        return value


class GraphEdge(StrictRequest):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    source: str = Field(min_length=1, max_length=100)
    target: str = Field(min_length=1, max_length=100)
    source_handle: str | None = Field(default=None, max_length=100, alias="sourceHandle")
    target_handle: str | None = Field(default=None, max_length=100, alias="targetHandle")
    label: str | None = Field(default=None, max_length=120)


class GraphVariable(StrictRequest):
    key: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")
    value_type: Literal["string", "number", "boolean", "object", "array"]
    value: Any = None

    @field_validator("value")
    @classmethod
    def reject_secret_variable_names(cls, value: Any, info: Any) -> Any:
        key = str(info.data.get("key", ""))
        if has_plaintext_secret({key: value}):
            raise ValueError("Workflow variables cannot contain plaintext credentials")
        return value

    @model_validator(mode="after")
    def validate_value_type(self) -> "GraphVariable":
        valid = {
            "string": isinstance(self.value, str),
            "number": isinstance(self.value, (int, float)) and not isinstance(self.value, bool),
            "boolean": isinstance(self.value, bool),
            "object": isinstance(self.value, dict),
            "array": isinstance(self.value, list),
        }[self.value_type]
        if not valid:
            raise ValueError(f"Variable value does not match type '{self.value_type}'")
        return self


class WorkflowDefinition(StrictRequest):
    nodes: list[GraphNode] = Field(default_factory=list, max_length=500)
    edges: list[GraphEdge] = Field(default_factory=list, max_length=1_500)
    variables: list[GraphVariable] = Field(default_factory=list, max_length=100)

    @model_validator(mode="before")
    @classmethod
    def bound_graph_payload(cls, value: Any) -> Any:
        try:
            payload_size = len(
                json.dumps(value, separators=(",", ":"), allow_nan=False).encode("utf-8")
            )
        except (TypeError, ValueError) as exc:
            raise ValueError("Workflow graph must be JSON data") from exc
        if payload_size > 1_048_576:
            raise ValueError("Workflow graph exceeds 1 MiB")
        return value

    @model_validator(mode="after")
    def reject_duplicate_variable_keys(self) -> "WorkflowDefinition":
        keys = [variable.key for variable in self.variables]
        if len(keys) != len(set(keys)):
            raise ValueError("Workflow variable keys must be unique")
        return self

class GraphValidationIssue(BaseModel):
    code: str
    message: str
    node_id: str | None = None
    edge_id: str | None = None


class GraphValidationResponse(BaseModel):
    valid: bool
    topological_order: list[str] = Field(default_factory=list)
    errors: list[GraphValidationIssue] = Field(default_factory=list)


class WorkflowValidationResponse(BaseModel):
    valid: bool
    topological_order: list[str] = Field(default_factory=list)
    error: str | None = None


class WorkflowCreate(StrictRequest):
    name: str = Field(min_length=1, max_length=160)
    description: str = Field(default="", max_length=2_000)

    @field_validator("name")
    @classmethod
    def trim_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Workflow name cannot be blank")
        return value


class WorkflowMetadataUpdate(StrictRequest):
    name: str = Field(min_length=1, max_length=160)
    description: str = Field(default="", max_length=2_000)
    expected_revision: int = Field(ge=1)

    @field_validator("name")
    @classmethod
    def trim_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Workflow name cannot be blank")
        return value


class WorkflowDraftSave(WorkflowDefinition):
    expected_revision: int = Field(ge=1)


class WorkflowSummary(BaseModel):
    id: UUID
    workspace_id: UUID
    name: str
    description: str
    status: Literal["draft", "published", "archived"]
    latest_version_number: int | None
    draft_revision: int | None
    workflow_revision: int
    creator_name: str | None
    created_at: datetime
    updated_at: datetime


class WorkflowVersionResponse(BaseModel):
    id: UUID
    workflow_id: UUID
    version_number: int
    status: Literal["draft", "published"]
    revision: int
    created_by_id: UUID | None
    created_by_name: str | None
    published_by_id: UUID | None
    published_by_name: str | None
    published_at: datetime | None
    created_at: datetime
    updated_at: datetime
    nodes: list[GraphNode]
    edges: list[GraphEdge]
    variables: list[GraphVariable]


class WorkflowDetailResponse(WorkflowSummary):
    draft: WorkflowVersionResponse | None
    latest_published_version: int | None


class WorkflowPage(BaseModel):
    items: list[WorkflowSummary]
    total: int
    limit: int
    offset: int


class WorkflowDuplicateRequest(StrictRequest):
    name: str | None = Field(default=None, min_length=1, max_length=160)


class WorkflowRestoreRequest(StrictRequest):
    expected_revision: int = Field(ge=1)


class WorkflowDraftCreate(StrictRequest):
    expected_workflow_revision: int = Field(ge=1)


class WorkflowPublishRequest(StrictRequest):
    expected_revision: int = Field(ge=1)


class WorkflowPublishResponse(BaseModel):
    workflow: WorkflowSummary
    version: WorkflowVersionResponse
    validation: GraphValidationResponse


class LegacyWorkflowDefinition(StrictRequest):
    nodes: list[dict[str, Any]] = Field(min_length=1)
    edges: list[dict[str, Any]] = Field(default_factory=list)
