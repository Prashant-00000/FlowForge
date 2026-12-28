import copy
import itertools
import math
import operator
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError

from app.engine.execution_context import (
    ExecutionContext,
    ExecutionDataError,
    resolve_reference,
    resolve_value,
    validate_json_data,
)
from app.engine.node_registry import NODE_CONFIG_MODELS, NodeType
from app.engine.safe_http import SafeHTTPError, request_json
from app.schemas.workflow import GraphNode, WorkflowDefinition

MAX_SUPPORTED_DELAY_SECONDS = 1.0
_COMPARATORS: dict[str, Callable[[Any, Any], bool]] = {
    "equals": operator.eq,
    "not_equals": operator.ne,
    "greater_than": operator.gt,
    "less_than": operator.lt,
}


class ExecutionFailure(Exception):
    def __init__(self, category: str, message: str) -> None:
        super().__init__(message)
        self.category = category
        self.message = message


class ExecutionCancelled(Exception):
    pass


@dataclass(frozen=True)
class NodeResult:
    output: Any
    active_handle: str | None = None


def _configuration(node: GraphNode) -> Any:
    try:
        node_type = NodeType(node.type)
        model = NODE_CONFIG_MODELS[node_type]
        return model.model_validate(node.config)
    except (ValueError, KeyError, ValidationError) as exc:
        raise ExecutionFailure("invalid_configuration", "Node configuration is invalid") from exc


def _ensure_not_cancelled(context: ExecutionContext) -> None:
    if context.cancellation.is_set():
        raise ExecutionCancelled


def _current_object(context: ExecutionContext) -> dict[str, Any]:
    if not isinstance(context.current_input, dict):
        raise ExecutionFailure("invalid_input", "This node requires an object input")
    return copy.deepcopy(context.current_input)


def _math(node: GraphNode, context: ExecutionContext) -> NodeResult:
    config = _configuration(node)
    values: list[int | float] = []
    try:
        for raw in config.operands:
            value = resolve_reference(raw, context) if isinstance(raw, str) else raw
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ExecutionFailure("invalid_input", "Math operands must resolve to numbers")
            if not math.isfinite(float(value)):
                raise ExecutionFailure("invalid_input", "Math operands must be finite numbers")
            values.append(value)
    except ExecutionDataError as exc:
        raise ExecutionFailure("invalid_input", str(exc)) from exc

    operation = config.operation
    try:
        if operation == "add":
            result: Any = sum(values)
        elif operation == "subtract":
            result = values[0] - sum(values[1:])
        elif operation == "multiply":
            result = math.prod(values)
        elif operation == "divide":
            if any(value == 0 for value in values[1:]):
                raise ExecutionFailure("invalid_input", "Division by zero is not allowed")
            result = values[0]
            for value in values[1:]:
                result /= value
        elif operation == "modulo":
            if any(value == 0 for value in values[1:]):
                raise ExecutionFailure("invalid_input", "Modulo by zero is not allowed")
            result = values[0]
            for value in values[1:]:
                result %= value
        elif operation == "average":
            result = sum(values) / len(values)
        elif operation == "min":
            result = min(values)
        elif operation == "max":
            result = max(values)
        elif operation == "equals":
            result = all(value == values[0] for value in values[1:])
        elif operation == "greater_than":
            result = all(left > right for left, right in itertools.pairwise(values))
        else:
            result = all(left < right for left, right in itertools.pairwise(values))
    except (ArithmeticError, OverflowError) as exc:
        raise ExecutionFailure("invalid_input", "Mathematical operation could not be completed") from exc

    if isinstance(result, float) and not math.isfinite(result):
        raise ExecutionFailure("invalid_input", "Mathematical result is not finite")
    return NodeResult({"value": result})


def _extract_json(node: GraphNode, context: ExecutionContext) -> NodeResult:
    config = _configuration(node)
    try:
        value = resolve_reference(config.json_path, context)
    except ExecutionDataError as exc:
        raise ExecutionFailure("invalid_input", str(exc)) from exc
    return NodeResult({config.output_key: value})


def _mapping(config: Any, context: ExecutionContext) -> dict[str, Any]:
    try:
        result = resolve_value(config.mappings, context)
    except ExecutionDataError as exc:
        raise ExecutionFailure("invalid_input", str(exc)) from exc
    if not isinstance(result, dict):
        raise ExecutionFailure("invalid_configuration", "Transformation mappings must be an object")
    return result


def _path_tokens(path: str) -> list[str]:
    if not path.startswith("$."):
        raise ExecutionFailure("invalid_configuration", "Transformation paths must use $.field syntax")
    parts = path[2:].split(".")
    if any(not part or part.startswith("[") for part in parts):
        raise ExecutionFailure("invalid_configuration", "Transformation path is invalid")
    return parts


def _transform(node: GraphNode, context: ExecutionContext) -> NodeResult:
    config = _configuration(node)
    source = context.current_input
    if config.input_path is not None:
        try:
            source = resolve_reference(config.input_path, context)
        except ExecutionDataError as exc:
            raise ExecutionFailure("invalid_input", str(exc)) from exc

    if config.operation == "map":
        output: Any = _mapping(config, context)
    elif config.operation == "merge":
        if not isinstance(source, dict):
            raise ExecutionFailure("invalid_input", "Merge transformation requires object input")
        output = {**copy.deepcopy(source), **_mapping(config, context)}
    elif config.operation in {"set", "remove", "rename"}:
        if not isinstance(source, dict):
            raise ExecutionFailure("invalid_input", "Field transformation requires object input")
        output = copy.deepcopy(source)
        try:
            value = resolve_reference(config.input_path or "", context)
        except ExecutionDataError as exc:
            raise ExecutionFailure("invalid_input", str(exc)) from exc
        path = _path_tokens(config.input_path or "")
        parent: dict[str, Any] = output
        for key in path[:-1]:
            nested = parent.get(key)
            if not isinstance(nested, dict):
                raise ExecutionFailure("invalid_input", "Transformation path does not point to an object")
            parent = nested
        source_key = path[-1]
        if config.operation == "set":
            output[config.output_key] = value
        elif config.operation == "remove":
            parent.pop(source_key, None)
        else:
            if source_key not in parent:
                raise ExecutionFailure("invalid_input", "Rename source field was not found")
            parent[config.output_key] = parent.pop(source_key)
    else:
        raise ExecutionFailure("unsupported_node_type", "Transformation operation is unsupported")

    try:
        validate_json_data(output, limit_bytes=1024 * 1024)
    except ExecutionDataError as exc:
        raise ExecutionFailure("data_transformation_failure", str(exc)) from exc
    return NodeResult(output)


def _condition(node: GraphNode, context: ExecutionContext) -> NodeResult:
    config = _configuration(node)
    try:
        actual = resolve_reference(config.field, context)
        expected = resolve_value(config.value, context)
    except ExecutionDataError as exc:
        if config.operator == "exists" and "could not be resolved" in str(exc):
            return NodeResult({"condition": False}, active_handle="false")
        raise ExecutionFailure("invalid_input", str(exc)) from exc

    if config.operator == "exists":
        matched = True
    elif config.operator == "contains":
        if (
            isinstance(actual, str)
            and isinstance(expected, str)
            or isinstance(actual, (list, dict))
        ):
            matched = expected in actual
        else:
            raise ExecutionFailure("invalid_input", "Contains requires a string, array or object")
    else:
        compare = _COMPARATORS.get(config.operator)
        if compare is None:
            raise ExecutionFailure("invalid_configuration", "Conditional operator is unsupported")
        if config.operator in {"greater_than", "less_than"} and (
            isinstance(actual, bool)
            or isinstance(expected, bool)
            or not isinstance(actual, (int, float, str))
            or not isinstance(expected, (int, float, str))
            or type(actual) is not type(expected)
        ):
            raise ExecutionFailure("invalid_input", "Ordered comparisons require matching scalar types")
        matched = compare(actual, expected)
    return NodeResult({"condition": matched}, active_handle="true" if matched else "false")


def _http_request(node: GraphNode, context: ExecutionContext) -> NodeResult:
    config = _configuration(node)
    if config.credential_ref is not None:
        raise ExecutionFailure(
            "unsupported_node_type",
            "HTTP credential references cannot be resolved by the local execution adapter",
        )
    try:
        body = resolve_value(config.json_body, context)
        result = request_json(
            method=config.method,
            url=str(config.url),
            headers=config.headers,
            body=body,
            timeout_seconds=config.timeout_seconds,
        )
    except ExecutionDataError as exc:
        raise ExecutionFailure("invalid_input", str(exc)) from exc
    except SafeHTTPError as exc:
        raise ExecutionFailure(exc.category, exc.message) from exc
    return NodeResult(result)


def _delay(node: GraphNode, context: ExecutionContext) -> NodeResult:
    config = _configuration(node)
    if config.seconds > MAX_SUPPORTED_DELAY_SECONDS:
        raise ExecutionFailure(
            "unsupported_node_type",
            "Durable delays longer than one second are deferred to a later phase",
        )
    if context.cancellation.wait(config.seconds):
        raise ExecutionCancelled
    return NodeResult(context.current_input)


def _pass_through(node: GraphNode, context: ExecutionContext) -> NodeResult:
    del node
    return NodeResult(context.current_input)


def _unsupported(node: GraphNode, context: ExecutionContext) -> NodeResult:
    del context
    raise ExecutionFailure(
        "unsupported_node_type",
        f"Execution for node type '{node.type}' is not supported by the local adapter",
    )


_HANDLERS: dict[NodeType, Callable[[GraphNode, ExecutionContext], NodeResult]] = {
    NodeType.MANUAL_TRIGGER: _pass_through,
    NodeType.HTTP_REQUEST: _http_request,
    NodeType.TRANSFORM: _transform,
    NodeType.EXTRACT_JSON: _extract_json,
    NodeType.MATH: _math,
    NodeType.DELAY: _delay,
    NodeType.CONDITION: _condition,
    NodeType.PARALLEL: _pass_through,
    NodeType.JOIN: _pass_through,
    NodeType.END: _pass_through,
    NodeType.SCHEDULED_TRIGGER: _unsupported,
    NodeType.WEBHOOK_TRIGGER: _unsupported,
    NodeType.NOTIFICATION: _unsupported,
    NodeType.DATABASE_OPERATION: _unsupported,
    NodeType.DATABASE_OPERATION_NODE: _unsupported,
    NodeType.APPROVAL: _unsupported,
}


def unsupported_nodes(definition: WorkflowDefinition) -> list[tuple[str, str]]:
    unsupported: list[tuple[str, str]] = []
    for node in definition.nodes:
        try:
            node_type = NodeType(node.type)
        except ValueError:
            unsupported.append((node.id, "Unknown node type"))
            continue
        if _HANDLERS.get(node_type) is _unsupported:
            unsupported.append((node.id, "Node handler is deferred"))
            continue
        if node_type is NodeType.DELAY:
            try:
                config = _configuration(node)
                if config.seconds > MAX_SUPPORTED_DELAY_SECONDS:
                    unsupported.append((node.id, "Durable delays are deferred"))
            except ExecutionFailure:
                unsupported.append((node.id, "Invalid delay configuration"))
        if node_type is NodeType.HTTP_REQUEST:
            try:
                config = _configuration(node)
                if config.credential_ref is not None:
                    unsupported.append((node.id, "Credential references are not resolvable"))
            except ExecutionFailure:
                unsupported.append((node.id, "Invalid HTTP configuration"))
    return unsupported


def execute_node(node: GraphNode, context: ExecutionContext) -> NodeResult:
    _ensure_not_cancelled(context)
    try:
        node_type = NodeType(node.type)
        handler = _HANDLERS[node_type]
    except (ValueError, KeyError) as exc:
        raise ExecutionFailure("unsupported_node_type", "Node type is not supported") from exc
    result = handler(node, context)
    try:
        validate_json_data(result.output, limit_bytes=1024 * 1024)
    except ExecutionDataError as exc:
        raise ExecutionFailure("data_transformation_failure", str(exc)) from exc
    return result
