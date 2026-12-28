import logging
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.engine.execution_state import (
    ExecutionStatus,
    InvalidStateTransition,
    NodeExecutionStatus,
    ensure_execution_transition,
    ensure_node_transition,
)
from app.models.audit import AuditLog
from app.models.execution import ExecutionEvent, NodeExecution, WorkflowExecution

logger = logging.getLogger(__name__)


def append_event(
    db: Session,
    execution: WorkflowExecution,
    event_type: str,
    message: str,
    *,
    status: str | None = None,
    node_execution: NodeExecution | None = None,
    metadata: dict[str, Any] | None = None,
) -> None:
    event = ExecutionEvent(
        execution_id=execution.id,
        workspace_id=execution.workspace_id,
        node_execution_id=node_execution.id if node_execution else None,
        node_key=node_execution.node_key if node_execution else None,
        event_type=event_type,
        status=status,
        message=message,
        metadata_json=metadata or {},
    )
    db.add(event)
    logger.info(
        "workflow_execution_event",
        extra={
            "workspace_id": str(execution.workspace_id),
            "workflow_id": str(execution.workflow_id),
            "workflow_version_id": str(execution.workflow_version_id),
            "execution_id": str(execution.id),
            "node_id": node_execution.node_key if node_execution else None,
            "event_type": event_type,
            "status": status,
        },
    )


def append_execution_audit(
    db: Session,
    execution: WorkflowExecution,
    action: str,
    *,
    actor_user_id: UUID | None = None,
    metadata: dict[str, Any] | None = None,
) -> None:
    db.add(
        AuditLog(
            actor_user_id=actor_user_id,
            workspace_id=execution.workspace_id,
            action=action,
            resource_type="workflow_execution",
            resource_id=execution.id,
            metadata_json=metadata or {},
        )
    )


def transition_execution(
    db: Session,
    execution: WorkflowExecution,
    target: ExecutionStatus,
    event_type: str,
    message: str,
    *,
    error_category: str | None = None,
    error_message: str | None = None,
    output: Any = None,
    now: datetime | None = None,
) -> None:
    ensure_execution_transition(execution.status, target)
    timestamp = now or datetime.now(UTC)
    execution.status = target.value
    execution.updated_at = timestamp
    if target is ExecutionStatus.RUNNING and execution.started_at is None:
        execution.started_at = timestamp
    if target in {
        ExecutionStatus.SUCCEEDED,
        ExecutionStatus.FAILED,
        ExecutionStatus.CANCELLED,
    }:
        execution.completed_at = timestamp
        if execution.started_at is not None:
            execution.duration_ms = max(
                0, int((timestamp - execution.started_at).total_seconds() * 1000)
            )
    execution.error_category = error_category
    execution.error_message = error_message
    if target is ExecutionStatus.SUCCEEDED:
        execution.output_json = output
    append_event(
        db,
        execution,
        event_type,
        message,
        status=target.value,
        metadata={"duration_ms": execution.duration_ms} if execution.duration_ms is not None else {},
    )


def transition_node(
    db: Session,
    execution: WorkflowExecution,
    node_execution: NodeExecution,
    target: NodeExecutionStatus,
    event_type: str,
    message: str,
    *,
    input_value: Any = None,
    output_value: Any = None,
    error_category: str | None = None,
    error_message: str | None = None,
    now: datetime | None = None,
) -> None:
    ensure_node_transition(node_execution.status, target)
    timestamp = now or datetime.now(UTC)
    node_execution.status = target.value
    node_execution.updated_at = timestamp
    if target is NodeExecutionStatus.RUNNING:
        node_execution.started_at = timestamp
        node_execution.input_json = input_value
    if target in {
        NodeExecutionStatus.SUCCEEDED,
        NodeExecutionStatus.FAILED,
        NodeExecutionStatus.SKIPPED,
        NodeExecutionStatus.CANCELLED,
    }:
        node_execution.completed_at = timestamp
        if node_execution.started_at is not None:
            node_execution.duration_ms = max(
                0, int((timestamp - node_execution.started_at).total_seconds() * 1000)
            )
    if target is NodeExecutionStatus.SUCCEEDED:
        node_execution.output_json = output_value
    node_execution.error_category = error_category
    node_execution.error_message = error_message
    append_event(
        db,
        execution,
        event_type,
        message,
        status=target.value,
        node_execution=node_execution,
        metadata={"duration_ms": node_execution.duration_ms}
        if node_execution.duration_ms is not None
        else {},
    )


def fail_stale_execution(
    db: Session,
    execution: WorkflowExecution,
    *,
    message: str = "Local execution lease expired; the in-process runner stopped.",
) -> bool:
    if execution.status not in {ExecutionStatus.PENDING, ExecutionStatus.RUNNING}:
        return False
    try:
        transition_execution(
            db,
            execution,
            ExecutionStatus.FAILED,
            "execution.interrupted",
            message,
            error_category="internal_execution_error",
            error_message=message,
        )
    except InvalidStateTransition:
        return False
    for node_execution in db.query(NodeExecution).filter(
        NodeExecution.execution_id == execution.id,
        NodeExecution.status.in_(["pending", "ready", "running"]),
    ):
        try:
            transition_node(
                db,
                execution,
                node_execution,
                NodeExecutionStatus.FAILED
                if node_execution.status == NodeExecutionStatus.RUNNING
                else NodeExecutionStatus.SKIPPED,
                "node.interrupted",
                "Node execution was interrupted by a local runner shutdown.",
                error_category="internal_execution_error",
                error_message=message,
            )
        except InvalidStateTransition:
            continue
    append_execution_audit(db, execution, "workflow.execution_interrupted")
    return True
