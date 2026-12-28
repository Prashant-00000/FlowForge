from enum import StrEnum


class ExecutionStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    PAUSED = "paused"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class NodeExecutionStatus(StrEnum):
    PENDING = "pending"
    READY = "ready"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    SKIPPED = "skipped"
    CANCELLED = "cancelled"


class InvalidStateTransition(ValueError):
    pass


EXECUTION_TRANSITIONS: dict[ExecutionStatus, frozenset[ExecutionStatus]] = {
    ExecutionStatus.PENDING: frozenset(
        {ExecutionStatus.RUNNING, ExecutionStatus.FAILED, ExecutionStatus.CANCELLED}
    ),
    ExecutionStatus.RUNNING: frozenset(
        {
            ExecutionStatus.PAUSED,
            ExecutionStatus.SUCCEEDED,
            ExecutionStatus.FAILED,
            ExecutionStatus.CANCELLED,
        }
    ),
    ExecutionStatus.PAUSED: frozenset(
        {ExecutionStatus.RUNNING, ExecutionStatus.FAILED, ExecutionStatus.CANCELLED}
    ),
    ExecutionStatus.SUCCEEDED: frozenset(),
    ExecutionStatus.FAILED: frozenset(),
    ExecutionStatus.CANCELLED: frozenset(),
}

NODE_EXECUTION_TRANSITIONS: dict[
    NodeExecutionStatus, frozenset[NodeExecutionStatus]
] = {
    NodeExecutionStatus.PENDING: frozenset(
        {
            NodeExecutionStatus.READY,
            NodeExecutionStatus.SKIPPED,
            NodeExecutionStatus.CANCELLED,
            NodeExecutionStatus.FAILED,
        }
    ),
    NodeExecutionStatus.READY: frozenset(
        {
            NodeExecutionStatus.RUNNING,
            NodeExecutionStatus.SKIPPED,
            NodeExecutionStatus.CANCELLED,
            NodeExecutionStatus.FAILED,
        }
    ),
    NodeExecutionStatus.RUNNING: frozenset(
        {
            NodeExecutionStatus.SUCCEEDED,
            NodeExecutionStatus.FAILED,
            NodeExecutionStatus.CANCELLED,
        }
    ),
    NodeExecutionStatus.SUCCEEDED: frozenset(),
    NodeExecutionStatus.FAILED: frozenset(),
    NodeExecutionStatus.SKIPPED: frozenset(),
    NodeExecutionStatus.CANCELLED: frozenset(),
}


def ensure_execution_transition(current: str, target: ExecutionStatus) -> None:
    try:
        source = ExecutionStatus(current)
    except ValueError as exc:
        raise InvalidStateTransition(f"Unknown workflow execution state: {current}") from exc
    if target not in EXECUTION_TRANSITIONS[source]:
        raise InvalidStateTransition(f"Invalid workflow execution transition: {source} -> {target}")


def ensure_node_transition(current: str, target: NodeExecutionStatus) -> None:
    try:
        source = NodeExecutionStatus(current)
    except ValueError as exc:
        raise InvalidStateTransition(f"Unknown node execution state: {current}") from exc
    if target not in NODE_EXECUTION_TRANSITIONS[source]:
        raise InvalidStateTransition(f"Invalid node execution transition: {source} -> {target}")


def is_execution_terminal(status: str) -> bool:
    return status in {
        ExecutionStatus.SUCCEEDED,
        ExecutionStatus.FAILED,
        ExecutionStatus.CANCELLED,
    }


def is_node_terminal(status: str) -> bool:
    return status in {
        NodeExecutionStatus.SUCCEEDED,
        NodeExecutionStatus.FAILED,
        NodeExecutionStatus.SKIPPED,
        NodeExecutionStatus.CANCELLED,
    }
