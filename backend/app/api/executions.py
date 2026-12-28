import hashlib
import json
import re
from datetime import UTC, datetime
from typing import Annotated, Literal, cast
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response, status
from sqlalchemy import String, func, or_, select
from sqlalchemy import cast as sql_cast
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.engine.dag_executor import load_workflow_definition, preflight_execution
from app.engine.execution_context import (
    MAX_EXECUTION_INPUT_BYTES,
    ExecutionDataError,
    redact_sensitive_data,
    validate_json_data,
)
from app.engine.execution_persistence import (
    append_event,
    append_execution_audit,
    transition_execution,
)
from app.engine.execution_runtime import execution_adapter
from app.engine.execution_state import ExecutionStatus, is_execution_terminal
from app.models.execution import ExecutionEvent, NodeExecution, WorkflowExecution
from app.models.workflow import Workflow, WorkflowVersion
from app.schemas.execution import (
    ExecutionDetailResponse,
    ExecutionEventResponse,
    ExecutionOutputResponse,
    ExecutionPage,
    ExecutionStartRequest,
    ExecutionStatusValue,
    ExecutionSummary,
    NodeExecutionResponse,
    NodeExecutionStatusValue,
)
from app.security.dependencies import (
    AuthContext,
    WorkspaceAccess,
    api_error,
    get_current_auth,
    require_workspace_permission,
)
from app.security.permissions import Permission

router = APIRouter(tags=["executions"])
_IDEMPOTENCY_KEY = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")


def _summary(
    execution: WorkflowExecution,
    workflow_name: str,
    version_number: int,
) -> ExecutionSummary:
    return ExecutionSummary(
        id=execution.id,
        workspace_id=execution.workspace_id,
        workflow_id=execution.workflow_id,
        workflow_name=workflow_name,
        workflow_version_id=execution.workflow_version_id,
        version_number=version_number,
        status=cast(ExecutionStatusValue, execution.status),
        trigger_type=execution.trigger_type,
        input=redact_sensitive_data(execution.input_json),
        output=redact_sensitive_data(execution.output_json),
        error_category=execution.error_category,
        error_message=execution.error_message,
        created_at=execution.created_at,
        started_at=execution.started_at,
        completed_at=execution.completed_at,
        duration_ms=execution.duration_ms,
        cancellation_requested=execution.cancel_requested_at is not None,
    )


def _execution_row(
    db: Session,
    workspace_id: UUID,
    execution_id: UUID,
    workflow_id: UUID | None = None,
) -> tuple[WorkflowExecution, str, int]:
    statement = (
        select(WorkflowExecution, Workflow.name, WorkflowVersion.version_number)
        .join(Workflow, Workflow.id == WorkflowExecution.workflow_id)
        .join(WorkflowVersion, WorkflowVersion.id == WorkflowExecution.workflow_version_id)
        .where(
            WorkflowExecution.id == execution_id,
            WorkflowExecution.workspace_id == workspace_id,
        )
    )
    if workflow_id is not None:
        statement = statement.where(WorkflowExecution.workflow_id == workflow_id)
    row = db.execute(statement).first()
    if row is None:
        raise api_error(404, "execution_not_found", "Execution not found")
    execution, workflow_name, version_number = row
    return execution, workflow_name, version_number


def _existing_idempotent_execution(
    db: Session,
    workspace_id: UUID,
    actor_id: UUID,
    key: str,
    fingerprint: str,
) -> WorkflowExecution | None:
    existing = db.scalar(
        select(WorkflowExecution).where(
            WorkflowExecution.workspace_id == workspace_id,
            WorkflowExecution.requested_by_id == actor_id,
            WorkflowExecution.idempotency_key == key,
        )
    )
    if existing is not None and existing.request_fingerprint != fingerprint:
        raise api_error(
            409,
            "idempotency_conflict",
            "Idempotency key has already been used with a different request",
        )
    return existing


@router.post(
    "/workspaces/{workspace_id}/workflows/{workflow_id}/executions",
    response_model=ExecutionSummary,
    status_code=status.HTTP_202_ACCEPTED,
)
def start_workflow_execution(
    workspace_id: UUID,
    workflow_id: UUID,
    payload: ExecutionStartRequest,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    access: WorkspaceAccess = Depends(
        require_workspace_permission(Permission.WORKFLOWS_EXECUTE)
    ),
    current: AuthContext = Depends(get_current_auth),
    db: Session = Depends(get_db),
) -> ExecutionSummary:
    key = idempotency_key or uuid4().hex
    if not _IDEMPOTENCY_KEY.fullmatch(key):
        raise api_error(422, "invalid_idempotency_key", "Idempotency-Key is invalid")

    workflow = db.scalar(
        select(Workflow).where(
            Workflow.id == workflow_id,
            Workflow.workspace_id == access.workspace.id,
        )
    )
    if workflow is None:
        raise api_error(404, "workflow_not_found", "Workflow not found")
    if workflow.status == "archived":
        raise api_error(409, "workflow_archived", "Archived workflows cannot be executed")
    try:
        validate_json_data(payload.input, limit_bytes=MAX_EXECUTION_INPUT_BYTES)
    except ExecutionDataError as exc:
        raise api_error(422, "invalid_execution_input", str(exc)) from exc

    version_query = select(WorkflowVersion).where(
        WorkflowVersion.workflow_id == workflow.id,
        WorkflowVersion.status == "published",
    )
    if payload.version_number is not None:
        version_query = version_query.where(
            WorkflowVersion.version_number == payload.version_number
        )
    else:
        version_query = version_query.order_by(WorkflowVersion.version_number.desc())
    version = db.scalar(version_query.limit(1))
    if version is None:
        raise api_error(409, "workflow_not_published", "Workflow has no published version")

    definition = load_workflow_definition(db, version)
    issues = preflight_execution(definition)
    if issues:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "workflow_not_executable",
                "message": "Workflow cannot be executed by the local adapter",
                "issues": issues,
            },
        )

    canonical = json.dumps(
        {
            "workflow_version_id": str(version.id),
            "input": payload.input,
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )
    fingerprint = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    existing = _existing_idempotent_execution(
        db,
        access.workspace.id,
        current.user.id,
        key,
        fingerprint,
    )
    if existing is not None:
        response.status_code = status.HTTP_200_OK
        return _summary(existing, workflow.name, version.version_number)

    reservation = execution_adapter.reserve()
    if reservation is None:
        raise api_error(
            503,
            "execution_capacity_exceeded",
            "Local execution capacity is temporarily unavailable",
        )

    execution = WorkflowExecution(
        workspace_id=access.workspace.id,
        workflow_id=workflow.id,
        workflow_version_id=version.id,
        requested_by_id=current.user.id,
        idempotency_key=key,
        request_fingerprint=fingerprint,
        trigger_type="manual",
        status=ExecutionStatus.PENDING.value,
        input_json=payload.input,
    )
    try:
        db.add(execution)
        db.flush()
        append_event(
            db,
            execution,
            "execution.created",
            "Workflow execution was queued.",
            status=ExecutionStatus.PENDING.value,
        )
        append_execution_audit(
            db,
            execution,
            "workflow.execution_created",
            actor_user_id=current.user.id,
        )
        db.commit()
        db.refresh(execution)
    except IntegrityError:
        db.rollback()
        execution_adapter.release(reservation)
        existing = _existing_idempotent_execution(
            db,
            access.workspace.id,
            current.user.id,
            key,
            fingerprint,
        )
        if existing is None:
            raise
        response.status_code = status.HTTP_200_OK
        return _summary(existing, workflow.name, version.version_number)
    except SQLAlchemyError:
        db.rollback()
        execution_adapter.release(reservation)
        raise

    try:
        execution_adapter.submit(reservation, execution.id)
    except RuntimeError as exc:
        message = "Local execution adapter could not accept the queued execution."
        transition_execution(
            db,
            execution,
            ExecutionStatus.FAILED,
            "execution.failed",
            message,
            error_category="internal_execution_error",
            error_message=message,
        )
        append_execution_audit(db, execution, "workflow.execution_failed")
        db.commit()
        raise api_error(503, "execution_unavailable", message) from exc
    return _summary(execution, workflow.name, version.version_number)


@router.get(
    "/workspaces/{workspace_id}/workflows/{workflow_id}/executions",
    response_model=ExecutionPage,
)
def list_executions(
    workspace_id: UUID,
    workflow_id: UUID,
    status_filter: Annotated[
        Literal["pending", "running", "paused", "succeeded", "failed", "cancelled"] | None,
        Query(alias="status"),
    ] = None,
    search: Annotated[str | None, Query(min_length=1, max_length=100)] = None,
    created_after: Annotated[datetime | None, Query()] = None,
    created_before: Annotated[datetime | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    access: WorkspaceAccess = Depends(
        require_workspace_permission(Permission.WORKFLOWS_READ)
    ),
    db: Session = Depends(get_db),
) -> ExecutionPage:
    filters = [
        WorkflowExecution.workspace_id == access.workspace.id,
        WorkflowExecution.workflow_id == workflow_id,
    ]
    if status_filter is not None:
        filters.append(WorkflowExecution.status == status_filter)
    if created_after is not None:
        filters.append(WorkflowExecution.created_at >= created_after)
    if created_before is not None:
        filters.append(WorkflowExecution.created_at <= created_before)
    if search is not None:
        search_pattern = f"%{search.strip()}%"
        filters.append(
            or_(
                WorkflowExecution.status.ilike(search_pattern),
                WorkflowExecution.trigger_type.ilike(search_pattern),
                sql_cast(WorkflowExecution.id, String).ilike(search_pattern),
            )
        )
    total = int(
        db.scalar(select(func.count(WorkflowExecution.id)).where(*filters)) or 0
    )
    rows = db.execute(
        select(WorkflowExecution, Workflow.name, WorkflowVersion.version_number)
        .join(Workflow, Workflow.id == WorkflowExecution.workflow_id)
        .join(WorkflowVersion, WorkflowVersion.id == WorkflowExecution.workflow_version_id)
        .where(*filters)
        .order_by(WorkflowExecution.created_at.desc(), WorkflowExecution.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return ExecutionPage(
        items=[
            _summary(execution, workflow_name, version_number)
            for execution, workflow_name, version_number in rows
        ],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/workspaces/{workspace_id}/workflows/{workflow_id}/executions/{execution_id}",
    response_model=ExecutionDetailResponse,
)
def get_execution(
    workspace_id: UUID,
    workflow_id: UUID,
    execution_id: UUID,
    access: WorkspaceAccess = Depends(
        require_workspace_permission(Permission.WORKFLOWS_READ)
    ),
    db: Session = Depends(get_db),
) -> ExecutionDetailResponse:
    execution, workflow_name, version_number = _execution_row(
        db,
        access.workspace.id,
        execution_id,
        workflow_id,
    )
    nodes = db.scalars(
        select(NodeExecution)
        .where(NodeExecution.execution_id == execution.id)
        .order_by(NodeExecution.created_at, NodeExecution.node_key)
    )
    return ExecutionDetailResponse(
        **_summary(execution, workflow_name, version_number).model_dump(),
        nodes=[
            NodeExecutionResponse(
                id=node.id,
                execution_id=node.execution_id,
                node_key=node.node_key,
                node_type=node.node_type,
                status=cast(NodeExecutionStatusValue, node.status),
                attempt_number=node.attempt_number,
                input=redact_sensitive_data(node.input_json),
                output=redact_sensitive_data(node.output_json),
                error_category=node.error_category,
                error_message=node.error_message,
                started_at=node.started_at,
                completed_at=node.completed_at,
                duration_ms=node.duration_ms,
            )
            for node in nodes
        ],
    )


@router.get(
    "/workspaces/{workspace_id}/workflows/{workflow_id}/executions/{execution_id}/events",
    response_model=list[ExecutionEventResponse],
)
def list_execution_events(
    workspace_id: UUID,
    workflow_id: UUID,
    execution_id: UUID,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
    access: WorkspaceAccess = Depends(
        require_workspace_permission(Permission.WORKFLOWS_READ)
    ),
    db: Session = Depends(get_db),
) -> list[ExecutionEventResponse]:
    _execution_row(db, access.workspace.id, execution_id, workflow_id)
    events = db.scalars(
        select(ExecutionEvent)
        .where(
            ExecutionEvent.execution_id == execution_id,
            ExecutionEvent.workspace_id == access.workspace.id,
        )
        .order_by(ExecutionEvent.created_at, ExecutionEvent.id)
        .limit(limit)
        .offset(offset)
    )
    return [
        ExecutionEventResponse(
            id=event.id,
            execution_id=event.execution_id,
            node_execution_id=event.node_execution_id,
            node_key=event.node_key,
            event_type=event.event_type,
            status=event.status,
            message=event.message,
            metadata=redact_sensitive_data(event.metadata_json),
            occurred_at=event.created_at,
        )
        for event in events
    ]


@router.get(
    "/workspaces/{workspace_id}/workflows/{workflow_id}/executions/{execution_id}/output",
    response_model=ExecutionOutputResponse,
)
def get_execution_output(
    workspace_id: UUID,
    workflow_id: UUID,
    execution_id: UUID,
    access: WorkspaceAccess = Depends(
        require_workspace_permission(Permission.WORKFLOWS_READ)
    ),
    db: Session = Depends(get_db),
) -> ExecutionOutputResponse:
    execution, _workflow_name, _version_number = _execution_row(
        db,
        access.workspace.id,
        execution_id,
        workflow_id,
    )
    return ExecutionOutputResponse(
        status=cast(ExecutionStatusValue, execution.status),
        output=redact_sensitive_data(execution.output_json),
    )


@router.get(
    "/workspaces/{workspace_id}/workflows/{workflow_id}/executions/{execution_id}/nodes/{node_key}",
    response_model=NodeExecutionResponse,
)
def get_node_execution(
    workspace_id: UUID,
    workflow_id: UUID,
    execution_id: UUID,
    node_key: str,
    access: WorkspaceAccess = Depends(
        require_workspace_permission(Permission.WORKFLOWS_READ)
    ),
    db: Session = Depends(get_db),
) -> NodeExecutionResponse:
    _execution_row(db, access.workspace.id, execution_id, workflow_id)
    node = db.scalar(
        select(NodeExecution).where(
            NodeExecution.execution_id == execution_id,
            NodeExecution.node_key == node_key,
        )
    )
    if node is None:
        raise api_error(404, "node_execution_not_found", "Node execution not found")
    return NodeExecutionResponse(
        id=node.id,
        execution_id=node.execution_id,
        node_key=node.node_key,
        node_type=node.node_type,
        status=cast(NodeExecutionStatusValue, node.status),
        attempt_number=node.attempt_number,
        input=redact_sensitive_data(node.input_json),
        output=redact_sensitive_data(node.output_json),
        error_category=node.error_category,
        error_message=node.error_message,
        started_at=node.started_at,
        completed_at=node.completed_at,
        duration_ms=node.duration_ms,
    )


@router.post(
    "/workspaces/{workspace_id}/workflows/{workflow_id}/executions/{execution_id}/cancel",
    response_model=ExecutionSummary,
)
def cancel_execution(
    workspace_id: UUID,
    workflow_id: UUID,
    execution_id: UUID,
    access: WorkspaceAccess = Depends(
        require_workspace_permission(Permission.WORKFLOWS_EXECUTE)
    ),
    current: AuthContext = Depends(get_current_auth),
    db: Session = Depends(get_db),
) -> ExecutionSummary:
    execution, workflow_name, version_number = _execution_row(
        db,
        access.workspace.id,
        execution_id,
        workflow_id,
    )
    locked_execution = db.scalar(
        select(WorkflowExecution)
        .where(
            WorkflowExecution.id == execution.id,
            WorkflowExecution.workspace_id == access.workspace.id,
            WorkflowExecution.workflow_id == workflow_id,
        )
        .with_for_update()
    )
    if locked_execution is None:
        raise api_error(404, "execution_not_found", "Execution not found")
    execution = locked_execution
    if is_execution_terminal(execution.status):
        raise api_error(409, "execution_already_finished", "Execution is already finished")
    if execution.cancel_requested_at is None:
        execution.cancel_requested_at = datetime.now(UTC)
        execution.cancelled_by_id = current.user.id
        append_event(
            db,
            execution,
            "execution.cancel_requested",
            "Execution cancellation was requested.",
            status=execution.status,
        )
        append_execution_audit(
            db,
            execution,
            "workflow.execution_cancel_requested",
            actor_user_id=current.user.id,
        )
        db.commit()
        execution_adapter.request_cancel(execution.id)
    return _summary(execution, workflow_name, version_number)
