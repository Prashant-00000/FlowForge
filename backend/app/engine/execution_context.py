import json
import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from threading import Event
from typing import Any

MAX_EXECUTION_INPUT_BYTES = 256 * 1024
MAX_NODE_OUTPUT_BYTES = 1024 * 1024
MAX_REFERENCE_DEPTH = 32
_MISSING = object()
_FIELD = re.compile(r"[A-Za-z_][A-Za-z0-9_-]*")
_SENSITIVE_KEY = re.compile(
    r"(?:password|passwd|passcode|secret|private[_-]?key|api[_-]?(?:key|token)|"
    r"(?:access|refresh|id|session|bearer|auth(?:entication)?|x[-_]?access|security)[_-]?token|"
    r"authorization|credential|cookie)",
    re.IGNORECASE,
)


class ExecutionDataError(ValueError):
    pass


@dataclass(frozen=True)
class ExecutionContext:
    workflow_input: dict[str, Any]
    variables: dict[str, Any]
    node_outputs: Mapping[str, Any]
    current_input: Any
    cancellation: Event


def validate_json_data(value: Any, *, limit_bytes: int, max_depth: int = MAX_REFERENCE_DEPTH) -> Any:
    def visit(item: Any, depth: int) -> None:
        if depth > max_depth:
            raise ExecutionDataError("Execution data exceeds the maximum nesting depth")
        if item is None or isinstance(item, (str, bool, int)):
            return
        if isinstance(item, float):
            if not math.isfinite(item):
                raise ExecutionDataError("Execution data must contain only finite numbers")
            return
        if isinstance(item, dict):
            for key, nested in item.items():
                if not isinstance(key, str):
                    raise ExecutionDataError("Execution data object keys must be strings")
                visit(nested, depth + 1)
            return
        if isinstance(item, list):
            for nested in item:
                visit(nested, depth + 1)
            return
        raise ExecutionDataError("Execution data must contain only JSON values")

    visit(value, 0)
    try:
        serialized = json.dumps(value, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ExecutionDataError("Execution data must contain only JSON values") from exc
    if len(serialized.encode("utf-8")) > limit_bytes:
        raise ExecutionDataError("Execution data exceeds the configured size limit")
    return value


def _tokens(path: str) -> list[str | int]:
    tokens: list[str | int] = []
    position = 0
    while position < len(path):
        if path[position] == ".":
            position += 1
            match = _FIELD.match(path, position)
            if match is None:
                raise ExecutionDataError("Reference path is invalid")
            tokens.append(match.group())
            position = match.end()
        elif path[position] == "[":
            end = path.find("]", position + 1)
            if end < 0 or not path[position + 1 : end].isdigit():
                raise ExecutionDataError("Reference array index is invalid")
            tokens.append(int(path[position + 1 : end]))
            position = end + 1
        else:
            match = _FIELD.match(path, position)
            if match is None:
                raise ExecutionDataError("Reference path is invalid")
            tokens.append(match.group())
            position = match.end()
    return tokens


def _read_path(root: Any, path: str) -> Any:
    current = root
    for token in _tokens(path):
        if isinstance(token, int):
            if not isinstance(current, list) or token >= len(current):
                return _MISSING
            current = current[token]
        else:
            if not isinstance(current, Mapping) or token not in current:
                return _MISSING
            current = current[token]
    return current


def resolve_reference(reference: str, context: ExecutionContext) -> Any:
    if reference.startswith("$."):
        root, suffix = context.current_input, reference[1:]
    elif reference.startswith("input."):
        root, suffix = context.workflow_input, reference[5:]
    elif reference.startswith("variables."):
        root, suffix = context.variables, reference[9:]
    elif reference.startswith("nodes."):
        remainder = reference[6:]
        node_key, separator, suffix = remainder.partition(".output")
        if not separator or not node_key:
            raise ExecutionDataError("Node references must use nodes.<id>.output")
        root = context.node_outputs.get(node_key, _MISSING)
        if suffix and not suffix.startswith((".", "[")):
            raise ExecutionDataError("Node references must use nodes.<id>.output")
    else:
        raise ExecutionDataError("Reference must start with input., nodes., variables. or $.")

    value = root if not suffix else _read_path(root, suffix)
    if value is _MISSING:
        raise ExecutionDataError(f"Execution reference '{reference}' could not be resolved")
    return value


def resolve_value(value: Any, context: ExecutionContext, *, depth: int = 0) -> Any:
    if depth > MAX_REFERENCE_DEPTH:
        raise ExecutionDataError("Configuration nesting exceeds the maximum depth")
    if isinstance(value, str) and value.startswith(("input.", "nodes.", "variables.", "$.")):
        return resolve_reference(value, context)
    if isinstance(value, dict):
        return {
            key: resolve_value(nested, context, depth=depth + 1)
            for key, nested in value.items()
        }
    if isinstance(value, list):
        return [resolve_value(nested, context, depth=depth + 1) for nested in value]
    return value


def redact_sensitive_data(value: Any, *, depth: int = 0) -> Any:
    if depth > MAX_REFERENCE_DEPTH:
        return "[REDACTED:MAX_DEPTH]"
    if isinstance(value, dict):
        return {
            key: "[REDACTED]"
            if _SENSITIVE_KEY.search(key)
            else redact_sensitive_data(nested, depth=depth + 1)
            for key, nested in value.items()
        }
    if isinstance(value, list):
        return [redact_sensitive_data(item, depth=depth + 1) for item in value]
    return value
