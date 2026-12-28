import re
from enum import StrEnum
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import (
    AnyHttpUrl,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    field_validator,
    model_validator,
)

from app.engine.safe_http import SafeHTTPError, validate_url_credentials

NodeKey = Annotated[str, StringConstraints(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")]
CredentialReference = Annotated[
    str, StringConstraints(min_length=1, max_length=120, pattern=r"^[A-Za-z0-9._:-]+$")
]


class NodeType(StrEnum):
    MANUAL_TRIGGER = "manual_trigger"
    SCHEDULED_TRIGGER = "scheduled_trigger"
    WEBHOOK_TRIGGER = "webhook_trigger"
    HTTP_REQUEST = "http_request"
    TRANSFORM = "transform"
    EXTRACT_JSON = "extract_json"
    MATH = "math"
    DELAY = "delay"
    NOTIFICATION = "notification"
    DATABASE_OPERATION = "create_record"
    DATABASE_OPERATION_NODE = "database_operation"
    CONDITION = "condition"
    PARALLEL = "parallel"
    JOIN = "join"
    APPROVAL = "approval"
    END = "end"


class NodeConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ManualTriggerConfig(NodeConfig):
    pass


class ScheduledTriggerConfig(NodeConfig):
    cron: str = Field(pattern=r"^[\d*/,\- ]{9,64}$")
    timezone: str = Field(default="UTC", min_length=1, max_length=64)

    @field_validator("cron")
    @classmethod
    def require_five_cron_fields(cls, value: str) -> str:
        parts = value.split()
        if len(parts) != 5:
            raise ValueError("Cron schedule must contain five fields")
        ranges = ((0, 59), (0, 23), (1, 31), (1, 12), (0, 7))
        for field, (minimum, maximum) in zip(parts, ranges, strict=True):
            for segment in field.split(","):
                base, separator, step_text = segment.partition("/")
                if separator and (not step_text.isdigit() or int(step_text) < 1):
                    raise ValueError("Cron step values must be positive integers")
                if base == "*":
                    continue
                range_parts = base.split("-")
                if len(range_parts) > 2 or not all(item.isdigit() for item in range_parts):
                    raise ValueError("Cron fields must use numbers, ranges, lists, steps or *")
                numbers = [int(item) for item in range_parts]
                if any(number < minimum or number > maximum for number in numbers):
                    raise ValueError("Cron field value is out of range")
                if len(numbers) == 2 and numbers[0] > numbers[1]:
                    raise ValueError("Cron range start must not exceed its end")
        return value


class WebhookTriggerConfig(NodeConfig):
    path: str = Field(min_length=1, max_length=120, pattern=r"^/[A-Za-z0-9/_-]+$")
    method: Literal["GET", "POST", "PUT", "PATCH"] = "POST"

    @field_validator("path")
    @classmethod
    def reject_dot_segments(cls, value: str) -> str:
        if any(segment in {".", ".."} for segment in value.split("/")):
            raise ValueError("Webhook path cannot contain dot segments")
        return value


class HttpRequestConfig(NodeConfig):
    method: Literal["GET", "POST", "PUT", "PATCH", "DELETE"]
    url: AnyHttpUrl
    timeout_seconds: int = Field(default=30, ge=1, le=120)
    headers: dict[str, str] = Field(default_factory=dict, max_length=32)
    json_body: object | None = None
    credential_ref: CredentialReference | None = None

    @field_validator("url")
    @classmethod
    def reject_embedded_credentials(cls, value: AnyHttpUrl) -> AnyHttpUrl:
        parts = urlsplit(str(value))
        if parts.username or parts.password:
            raise ValueError("URLs cannot contain embedded credentials")
        try:
            validate_url_credentials(str(value))
        except SafeHTTPError as exc:
            raise ValueError("URLs cannot contain credential query parameters") from exc
        if parts.fragment:
            raise ValueError("URLs cannot contain fragments")
        return value

    @field_validator("headers")
    @classmethod
    def validate_request_headers(cls, value: dict[str, str]) -> dict[str, str]:
        allowed = {
            "accept",
            "accept-language",
            "content-type",
            "user-agent",
            "x-correlation-id",
            "x-request-id",
        }
        name_pattern = re.compile(r"^[!#$%&'*+.^_`|~0-9A-Za-z-]{1,80}$")
        for name, header_value in value.items():
            if (
                not name_pattern.fullmatch(name)
                or name.lower() not in allowed
                or "\r" in header_value
                or "\n" in header_value
            ):
                raise ValueError("HTTP request headers must use the non-sensitive allowlist")
        return value


class TransformConfig(NodeConfig):
    operation: Literal["map", "set", "rename", "remove", "merge"]
    mappings: dict[str, object] = Field(default_factory=dict, max_length=64)
    input_path: str | None = Field(default=None, max_length=256)
    output_key: str | None = Field(default=None, max_length=100)

    @model_validator(mode="after")
    def validate_operation_fields(self) -> "TransformConfig":
        if self.operation == "map" and not self.mappings:
            raise ValueError("Map operations require at least one mapping")
        if self.operation in {"set", "remove", "rename"} and not self.input_path:
            raise ValueError(f"{self.operation} operations require an input_path")
        if self.operation in {"set", "rename"} and not self.output_key:
            raise ValueError(f"{self.operation} operations require an output_key")
        return self


class ExtractJsonConfig(NodeConfig):
    json_path: str = Field(
        min_length=2,
        max_length=256,
        pattern=r"^\$(\.[A-Za-z_][A-Za-z0-9_]*|\[\d+\])+$",
    )
    output_key: NodeKey


class MathConfig(NodeConfig):
    operation: Literal[
        "add",
        "subtract",
        "multiply",
        "divide",
        "modulo",
        "average",
        "min",
        "max",
        "equals",
        "greater_than",
        "less_than",
    ]
    operands: list[float | str] = Field(min_length=2, max_length=16)

    @field_validator("operands")
    @classmethod
    def validate_reference_operands(cls, value: list[float | str]) -> list[float | str]:
        if any(isinstance(item, str) and not _DATA_REFERENCE.fullmatch(item) for item in value):
            raise ValueError("Text operands must be JSON field references")
        return value

    @field_validator("operands", mode="before")
    @classmethod
    def reject_boolean_input(cls, value: object) -> object:
        if isinstance(value, list) and any(isinstance(item, bool) for item in value):
            raise ValueError("Boolean values are not numeric operands")
        return value

    @model_validator(mode="after")
    def reject_constant_zero_divisors(self) -> "MathConfig":
        if self.operation in {"divide", "modulo"} and any(
            isinstance(item, (int, float)) and item == 0 for item in self.operands[1:]
        ):
            raise ValueError("Divide and modulo operations cannot use a zero divisor")
        return self


class DelayConfig(NodeConfig):
    seconds: float = Field(ge=0, le=86_400)


class NotificationConfig(NodeConfig):
    channel: Literal["email", "slack", "in_app"]
    target: str = Field(min_length=1, max_length=256)
    message: str = Field(min_length=1, max_length=4_000)


class DatabaseOperationConfig(NodeConfig):
    operation: Literal["get_record", "list_records", "create_record", "update_record"]
    collection: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z][A-Za-z0-9_-]*$")
    credential_ref: CredentialReference
    fields: dict[str, object] = Field(default_factory=dict, max_length=64)


class ConditionConfig(NodeConfig):
    field: str = Field(min_length=1, max_length=256)
    operator: Literal["equals", "not_equals", "contains", "greater_than", "less_than", "exists"]
    value: object | None = None

    @field_validator("field")
    @classmethod
    def require_field_reference(cls, value: str) -> str:
        if not _DATA_REFERENCE.fullmatch(value):
            raise ValueError("Condition field must be an execution data reference")
        return value


class ParallelConfig(NodeConfig):
    branch_count: int = Field(ge=2, le=16)


class JoinConfig(NodeConfig):
    parallel_node_id: NodeKey


class ApprovalConfig(NodeConfig):
    title: str = Field(min_length=1, max_length=160)
    approver_role: Literal["owner", "administrator", "editor", "operator"]
    instructions: str = Field(default="", max_length=2_000)


class EndConfig(NodeConfig):
    pass


NODE_CONFIG_MODELS: dict[NodeType, type[NodeConfig]] = {
    NodeType.MANUAL_TRIGGER: ManualTriggerConfig,
    NodeType.SCHEDULED_TRIGGER: ScheduledTriggerConfig,
    NodeType.WEBHOOK_TRIGGER: WebhookTriggerConfig,
    NodeType.HTTP_REQUEST: HttpRequestConfig,
    NodeType.TRANSFORM: TransformConfig,
    NodeType.EXTRACT_JSON: ExtractJsonConfig,
    NodeType.MATH: MathConfig,
    NodeType.DELAY: DelayConfig,
    NodeType.NOTIFICATION: NotificationConfig,
    NodeType.DATABASE_OPERATION: DatabaseOperationConfig,
    NodeType.DATABASE_OPERATION_NODE: DatabaseOperationConfig,
    NodeType.CONDITION: ConditionConfig,
    NodeType.PARALLEL: ParallelConfig,
    NodeType.JOIN: JoinConfig,
    NodeType.APPROVAL: ApprovalConfig,
    NodeType.END: EndConfig,
}

TRIGGER_TYPES = frozenset(
    {NodeType.MANUAL_TRIGGER, NodeType.SCHEDULED_TRIGGER, NodeType.WEBHOOK_TRIGGER}
)
MAX_CONFIG_BYTES = 16_384
_SENSITIVE_FIELD = re.compile(
    r"(?:password|passwd|secret|api[_-]?key|access[_-]?token|refresh[_-]?token|authorization)",
    re.IGNORECASE,
)
_CREDENTIAL_REFERENCE = re.compile(r"^[A-Za-z0-9._:-]{1,120}$")
_REFERENCE_TAIL = r"(?:\.[A-Za-z_][A-Za-z0-9_-]*|\[\d+\])*"
_DATA_REFERENCE = re.compile(
    rf"^(?:(?:input|variables)\.[A-Za-z_][A-Za-z0-9_-]*{_REFERENCE_TAIL}"
    rf"|nodes\.[A-Za-z0-9_-]+\.output{_REFERENCE_TAIL}"
    rf"|\$(?:\.[A-Za-z_][A-Za-z0-9_-]*|\[\d+\])+)$"
)


def has_plaintext_secret(value: object) -> bool:
    if isinstance(value, dict):
        for key, nested in value.items():
            if not isinstance(key, str):
                return True
            if _SENSITIVE_FIELD.search(key):
                if (
                    key.lower() == "credential_ref"
                    and isinstance(nested, str)
                    and _CREDENTIAL_REFERENCE.fullmatch(nested)
                ):
                    continue
                return True
            if has_plaintext_secret(nested):
                return True
    elif isinstance(value, list):
        return any(has_plaintext_secret(item) for item in value)
    return False


def validate_node_config(node_type: str, config: dict[str, object]) -> list[str]:
    try:
        node_key = NodeType(node_type)
    except ValueError:
        return [f"Unsupported node type: {node_type}"]
    if has_plaintext_secret(config):
        return ["Workflow configuration cannot contain plaintext credentials"]
    try:
        NODE_CONFIG_MODELS[node_key].model_validate(config)
    except ValidationError as exc:
        return [
            f"{'.'.join(str(part) for part in error['loc']) or 'config'}: {error['msg']}"
            for error in exc.errors()
        ]
    return []


def node_type_values() -> tuple[str, ...]:
    return tuple(node_type.value for node_type in NodeType)


def node_type_catalog() -> list[dict[str, object]]:
    action_types = {
        NodeType.HTTP_REQUEST,
        NodeType.TRANSFORM,
        NodeType.EXTRACT_JSON,
        NodeType.MATH,
        NodeType.DELAY,
        NodeType.NOTIFICATION,
        NodeType.DATABASE_OPERATION,
        NodeType.DATABASE_OPERATION_NODE,
    }
    entries: list[dict[str, object]] = []
    for node_type, config_model in NODE_CONFIG_MODELS.items():
        if node_type in TRIGGER_TYPES:
            category = "trigger"
        elif node_type in action_types:
            category = "action"
        else:
            category = "control"
        entries.append(
            {
                "type": node_type.value,
                "title": node_type.value.replace("_", " ").title(),
                "category": category,
                "config_schema": config_model.model_json_schema(),
            }
        )
    return entries
