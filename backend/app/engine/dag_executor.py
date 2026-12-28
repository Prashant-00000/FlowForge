import json
import logging
import re
from collections import defaultdict, deque
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.db import SessionLocal
from app.engine.execution_context import (
    MAX_EXECUTION_INPUT_BYTES,
    MAX_NODE_OUTPUT_BYTES,
    ExecutionContext,
    ExecutionDataError,
    validate_json_data,
)
from app.engine.execution_persistence import (
    append_execution_audit,
    fail_stale_execution,
    transition_execution,
    transition_node,
)
from app.engine.execution_state import (
    ExecutionStatus,
    InvalidStateTransition,
    NodeExecutionStatus,
    is_execution_terminal,
    is_node_terminal,
)
from app.engine.node_executors import (
    ExecutionCancelled,
    ExecutionFailure,
    NodeResult,
    execute_node,
    unsupported_nodes,
)
from app.engine.node_registry import TRIGGER_TYPES, NodeType
from app.engine.validation import validate_workflow_definition
from app.models.execution import (
    ExecutionArtifact,
    NodeExecution,
    WorkflowExecution,
)
from app.models.workflow import (
    Workflow,
    WorkflowEdge,
    WorkflowNode,
    WorkflowVariable,
    WorkflowVersion,
)
from app.schemas.workflow import GraphEdge, GraphNode, WorkflowDefinition

logger = logging.getLogger(__name__)
_NODE_REFERENCE = re.compile(r"^nodes\.([A-Za-z0-9_-]+)\.output(?:\.|\[|$)")
_VARIABLE_REFERENCE = re.compile(r"^variables\.([A-Za-z_][A-Za-z0-9_]*)")
NODE_CONCURRENCY = 4
MAX_CONTEXT_OUTPUT_BYTES = 10 * 1024 * 1024


def load_workflow_definition(db: Session, version: WorkflowVersion) -> WorkflowDefinition:
    nodes = db.scalars(
        select(WorkflowNode)
        .where(WorkflowNode.version_id == version.id)
        .order_by(WorkflowNode.id)
    )
    edges = db.scalars(
        select(WorkflowEdge)
        .where(WorkflowEdge.version_id == version.id)
        .order_by(WorkflowEdge.id)
    )
    variables = db.scalars(
        select(WorkflowVariable)
        .where(WorkflowVariable.version_id == version.id)
        .order_by(WorkflowVariable.variable_key)
    )
    return WorkflowDefinition.model_validate(
        {
            "nodes": [
                {
                    "id": node.node_key,
                    "type": node.node_type,
                    "label": node.label,
                    "config": node.config,
                    "position": {"x": node.position_x, "y": node.position_y},
                }
                for node in nodes
            ],
            "edges": [
                {
                    "id": edge.edge_key,
                    "source": edge.source_node_key,
                    "target": edge.target_node_key,
                    "sourceHandle": edge.source_handle,
                    "targetHandle": edge.target_handle,
                    "label": edge.label,
                }
                for edge in edges
            ],
            "variables": [
                {
                    "key": variable.variable_key,
                    "value_type": variable.value_type,
                    "value": variable.value_json,
                }
                for variable in variables
            ],
        }
    )


def _references(value: Any) -> list[str]:
    found: list[str] = []
    if isinstance(value, str):
        if value.startswith(("input.", "nodes.", "variables.", "$.")):
            found.append(value)
    elif isinstance(value, dict):
        for nested in value.values():
            found.extend(_references(nested))
    elif isinstance(value, list):
        for nested in value:
            found.extend(_references(nested))
    return found


def _has_path(adjacency: Mapping[str, list[str]], source: str, target: str) -> bool:
    pending = [source]
    visited: set[str] = set()
    while pending:
        current = pending.pop()
        if current == target:
            return True
        if current in visited:
            continue
        visited.add(current)
        pending.extend(adjacency.get(current, []))
    return False


def preflight_execution(definition: WorkflowDefinition) -> list[dict[str, str]]:
    issues: list[dict[str, str]] = []
    validation = validate_workflow_definition(definition)
    issues.extend(issue.model_dump() for issue in validation.errors)
    for node_id, message in unsupported_nodes(definition):
        issues.append(
            {
                "code": "unsupported_node_type",
                "message": message,
                "node_id": node_id,
            }
        )

    triggers = [node for node in definition.nodes if node.type in TRIGGER_TYPES]
    if len(triggers) == 1 and triggers[0].type != NodeType.MANUAL_TRIGGER:
        issues.append(
            {
                "code": "unsupported_trigger",
                "message": "The local adapter starts manual-trigger workflows only",
                "node_id": triggers[0].id,
            }
        )

    node_by_id = {node.id: node for node in definition.nodes}
    variable_keys = {variable.key for variable in definition.variables}
    adjacency: dict[str, list[str]] = defaultdict(list)
    for edge in definition.edges:
        adjacency[edge.source].append(edge.target)
    checked_paths: dict[tuple[str, str], bool] = {}
    for node in definition.nodes:
        for reference in _references(node.config):
            variable_match = _VARIABLE_REFERENCE.match(reference)
            if variable_match and variable_match.group(1) not in variable_keys:
                issues.append(
                    {
                        "code": "invalid_reference",
                        "message": "Workflow variable reference does not exist",
                        "node_id": node.id,
                    }
                )
                continue
            node_match = _NODE_REFERENCE.match(reference)
            if reference.startswith("nodes.") and node_match is None:
                issues.append(
                    {
                        "code": "invalid_reference",
                        "message": "Node references must use nodes.<id>.output",
                        "node_id": node.id,
                    }
                )
                continue
            if node_match is None:
                continue
            source = node_match.group(1)
            path = checked_paths.get((source, node.id))
            if path is None:
                path = _has_path(adjacency, source, node.id)
                checked_paths[(source, node.id)] = path
            if source not in node_by_id or not path:
                issues.append(
                    {
                        "code": "invalid_reference",
                        "message": "Node output reference must name an upstream node",
                        "node_id": node.id,
                    }
                )
    return issues


def _execution_is_cancelled(
    execution_id: UUID,
    cancellation: Any,
) -> bool:
    if cancellation.is_set():
        return True
    with SessionLocal() as db:
        execution = db.get(WorkflowExecution, execution_id)
        return execution is None or execution.cancel_requested_at is not None


def _persist_start(
    execution_id: UUID,
) -> tuple[WorkflowDefinition, dict[str, Any], dict[str, Any]] | None:
    with SessionLocal() as db:
        execution = db.scalar(
            select(WorkflowExecution)
            .where(WorkflowExecution.id == execution_id)
            .with_for_update()
        )
        if execution is None or execution.status != ExecutionStatus.PENDING:
            return None
        if execution.cancel_requested_at is not None:
            transition_execution(
                db,
                execution,
                ExecutionStatus.CANCELLED,
                "execution.cancelled",
                "Execution was cancelled before it started.",
            )
            append_execution_audit(db, execution, "workflow.execution_cancelled")
            db.commit()
            return None
        workflow = db.get(Workflow, execution.workflow_id)
        version = db.get(WorkflowVersion, execution.workflow_version_id)
        if workflow is None or version is None or version.status != "published":
            transition_execution(
                db,
                execution,
                ExecutionStatus.FAILED,
                "execution.failed",
                "The published workflow version is unavailable.",
                error_category="internal_execution_error",
                error_message="The published workflow version is unavailable.",
            )
            append_execution_audit(db, execution, "workflow.execution_failed")
            db.commit()
            return None

        definition = load_workflow_definition(db, version)
        issues = preflight_execution(definition)
        if issues:
            message = "Workflow definition is not executable by the local adapter."
            transition_execution(
                db,
                execution,
                ExecutionStatus.FAILED,
                "execution.failed",
                message,
                error_category="unsupported_node_type",
                error_message=message,
            )
            append_execution_audit(db, execution, "workflow.execution_failed")
            db.commit()
            return None

        input_value = validate_json_data(
            execution.input_json,
            limit_bytes=MAX_EXECUTION_INPUT_BYTES,
        )
        variables = {variable.key: variable.value for variable in definition.variables}
        node_rows = [
            NodeExecution(
                execution_id=execution.id,
                workflow_version_id=version.id,
                node_key=node.id,
                node_type=node.type,
                status=NodeExecutionStatus.PENDING.value,
                attempt_number=1,
            )
            for node in definition.nodes
        ]
        db.add_all(node_rows)
        transition_execution(
            db,
            execution,
            ExecutionStatus.RUNNING,
            "execution.started",
            "Local workflow execution started.",
            now=datetime.now(UTC),
        )
        append_execution_audit(db, execution, "workflow.execution_started")
        db.commit()
        return definition, input_value, variables


def _persist_node_states(
    execution_id: UUID,
    changes: list[tuple[str, NodeExecutionStatus, str, str, Any, Any, str | None, str | None]],
) -> None:
    if not changes:
        return
    with SessionLocal() as db:
        execution = db.scalar(
            select(WorkflowExecution)
            .where(WorkflowExecution.id == execution_id)
            .with_for_update()
        )
        if execution is None or is_execution_terminal(execution.status):
            return
        for node_key, target, event_type, message, input_value, output_value, category, error in changes:
            node_execution = db.scalar(
                select(NodeExecution).where(
                    NodeExecution.execution_id == execution_id,
                    NodeExecution.node_key == node_key,
                    NodeExecution.attempt_number == 1,
                )
            )
            if node_execution is None or is_node_terminal(node_execution.status):
                continue
            transition_node(
                db,
                execution,
                node_execution,
                target,
                event_type,
                message,
                input_value=input_value,
                output_value=output_value,
                error_category=category,
                error_message=error,
            )
        execution.updated_at = datetime.now(UTC)
        db.commit()


def _persist_workflow_terminal(
    execution_id: UUID,
    target: ExecutionStatus,
    *,
    output: Any = None,
    error_category: str | None = None,
    error_message: str | None = None,
) -> None:
    with SessionLocal() as db:
        execution = db.scalar(
            select(WorkflowExecution)
            .where(WorkflowExecution.id == execution_id)
            .with_for_update()
        )
        if execution is None or is_execution_terminal(execution.status):
            return
        if target is ExecutionStatus.SUCCEEDED and execution.cancel_requested_at is not None:
            target = ExecutionStatus.CANCELLED
        transition_execution(
            db,
            execution,
            target,
            f"execution.{target.value}",
            {
                ExecutionStatus.SUCCEEDED: "Workflow execution completed.",
                ExecutionStatus.FAILED: "Workflow execution failed.",
                ExecutionStatus.CANCELLED: "Workflow execution was cancelled.",
            }.get(target, "Workflow execution state changed."),
            error_category=error_category,
            error_message=error_message,
            output=output,
        )
        if target is ExecutionStatus.SUCCEEDED:
            db.add(
                ExecutionArtifact(
                    execution_id=execution.id,
                    workspace_id=execution.workspace_id,
                    name="workflow-output",
                    content_type="application/json",
                    data_json=output,
                )
            )
            audit_action = "workflow.execution_completed"
        elif target is ExecutionStatus.CANCELLED:
            audit_action = "workflow.execution_cancelled"
        else:
            audit_action = "workflow.execution_failed"
        append_execution_audit(db, execution, audit_action)
        db.commit()


def _mark_remaining(
    execution_id: UUID,
    states: dict[str, NodeExecutionStatus],
    target: NodeExecutionStatus,
    reason: str,
) -> None:
    pending = [node_key for node_key, state in states.items() if not is_node_terminal(state.value)]
    changes = [
        (
            node_key,
            target,
            f"node.{target.value}",
            reason,
            None,
            None,
            "dependency_failure" if target is NodeExecutionStatus.SKIPPED else None,
            reason if target is NodeExecutionStatus.SKIPPED else None,
        )
        for node_key in pending
    ]
    _persist_node_states(execution_id, changes)
    for node_key in pending:
        states[node_key] = target


def _node_input(
    node: GraphNode,
    incoming: Mapping[str, list[GraphEdge]],
    active_edges: Mapping[str, bool],
    outputs: Mapping[str, Any],
    workflow_input: dict[str, Any],
) -> Any:
    if node.type == NodeType.MANUAL_TRIGGER:
        return workflow_input
    parents = {
        edge.source
        for edge in incoming.get(node.id, [])
        if active_edges.get(edge.id, False) and edge.source in outputs
    }
    ordered = sorted(parents)
    if len(ordered) == 1:
        return outputs[ordered[0]]
    return {parent: outputs[parent] for parent in ordered}


def _dispatch_batch(
    execution_id: UUID,
    ready_nodes: list[GraphNode],
    context_inputs: dict[str, Any],
    workflow_input: dict[str, Any],
    variables: dict[str, Any],
    outputs: dict[str, Any],
    cancellation: Any,
) -> dict[str, NodeResult | ExecutionFailure | ExecutionCancelled]:
    if _execution_is_cancelled(execution_id, cancellation):
        return {
            node.id: ExecutionCancelled()
            for node in ready_nodes
        }

    running_changes: list[
        tuple[str, NodeExecutionStatus, str, str, Any, Any, str | None, str | None]
    ] = []
    for node in ready_nodes:
        running_changes.extend(
            [
                (
                    node.id,
                    NodeExecutionStatus.READY,
                    "node.ready",
                    "Node dependencies are satisfied.",
                    None,
                    None,
                    None,
                    None,
                ),
                (
                    node.id,
                    NodeExecutionStatus.RUNNING,
                    "node.started",
                    "Node execution started.",
                    context_inputs[node.id],
                    None,
                    None,
                    None,
                ),
            ]
        )
    _persist_node_states(execution_id, running_changes)

    results: dict[str, NodeResult | ExecutionFailure | ExecutionCancelled] = {}

    def run(node: GraphNode) -> NodeResult:
        try:
            context = ExecutionContext(
                workflow_input=workflow_input,
                variables=variables,
                node_outputs=outputs,
                current_input=context_inputs[node.id],
                cancellation=cancellation,
            )
            return execute_node(node, context)
        except ExecutionCancelled:
            raise
        except ExecutionFailure:
            raise
        except Exception as exc:
            raise ExecutionFailure(
                "internal_execution_error",
                "Node execution failed due to an internal error.",
            ) from exc

    with ThreadPoolExecutor(max_workers=min(NODE_CONCURRENCY, len(ready_nodes))) as pool:
        futures = {pool.submit(run, node): node.id for node in ready_nodes}
        for future, node_key in futures.items():
            try:
                results[node_key] = future.result()
            except ExecutionCancelled:
                results[node_key] = ExecutionCancelled()
            except ExecutionFailure as exc:
                results[node_key] = exc
    return results


def _persist_batch_results(
    execution_id: UUID,
    results: Mapping[str, NodeResult | ExecutionFailure | ExecutionCancelled],
    inputs: Mapping[str, Any],
    states: dict[str, NodeExecutionStatus],
    outputs: dict[str, Any],
) -> tuple[ExecutionFailure | None, bool]:
    changes: list[
        tuple[str, NodeExecutionStatus, str, str, Any, Any, str | None, str | None]
    ] = []
    failure: ExecutionFailure | None = None
    cancelled = False
    output_size = 2 + sum(
        len(
            json.dumps(
                key,
                separators=(",", ":"),
                ensure_ascii=False,
                allow_nan=False,
            ).encode("utf-8")
        )
        + len(
            json.dumps(
                value,
                separators=(",", ":"),
                ensure_ascii=False,
                allow_nan=False,
            ).encode("utf-8")
        )
        + 1
        for key, value in outputs.items()
    )
    for node_key, result in results.items():
        if isinstance(result, NodeResult):
            entry_size = (
                len(
                    json.dumps(
                        node_key,
                        separators=(",", ":"),
                        ensure_ascii=False,
                        allow_nan=False,
                    ).encode("utf-8")
                )
                + len(
                    json.dumps(
                        result.output,
                        separators=(",", ":"),
                        ensure_ascii=False,
                        allow_nan=False,
                    ).encode("utf-8")
                )
                + 1
            )
            try:
                if output_size + entry_size > MAX_CONTEXT_OUTPUT_BYTES:
                    raise ExecutionDataError(
                        "Execution output context exceeds the configured size limit"
                    )
                validate_json_data(result.output, limit_bytes=MAX_NODE_OUTPUT_BYTES)
            except ExecutionDataError as exc:
                failure = failure or ExecutionFailure(
                    "data_transformation_failure",
                    str(exc),
                )
                changes.append(
                    (
                        node_key,
                        NodeExecutionStatus.FAILED,
                        "node.failed",
                        "Node output exceeded execution context limits.",
                        inputs[node_key],
                        None,
                        "data_transformation_failure",
                        str(exc),
                    )
                )
                states[node_key] = NodeExecutionStatus.FAILED
            else:
                changes.append(
                    (
                        node_key,
                        NodeExecutionStatus.SUCCEEDED,
                        "node.succeeded",
                        "Node execution completed.",
                        inputs[node_key],
                        result.output,
                        None,
                        None,
                    )
                )
                outputs[node_key] = result.output
                output_size += entry_size
                states[node_key] = NodeExecutionStatus.SUCCEEDED
        elif isinstance(result, ExecutionCancelled):
            cancelled = True
            changes.append(
                (
                    node_key,
                    NodeExecutionStatus.CANCELLED,
                    "node.cancelled",
                    "Node execution was cancelled.",
                    inputs[node_key],
                    None,
                    "cancellation",
                    "Execution cancellation was requested.",
                )
            )
            states[node_key] = NodeExecutionStatus.CANCELLED
        else:
            failure = failure or result
            changes.append(
                (
                    node_key,
                    NodeExecutionStatus.FAILED,
                    "node.failed",
                    "Node execution failed.",
                    inputs[node_key],
                    None,
                    result.category,
                    result.message,
                )
            )
            states[node_key] = NodeExecutionStatus.FAILED
    _persist_node_states(execution_id, changes)
    return failure, cancelled


def execute_persisted_workflow(execution_id: UUID, cancellation: Any) -> None:
    try:
        persisted = _persist_start(execution_id)
        if persisted is None:
            return
        definition, workflow_input, variables = persisted

        node_by_id = {node.id: node for node in definition.nodes}
        outgoing: dict[str, list[GraphEdge]] = defaultdict(list)
        incoming: dict[str, list[GraphEdge]] = defaultdict(list)
        for edge in definition.edges:
            outgoing[edge.source].append(edge)
            incoming[edge.target].append(edge)

        states = {node_id: NodeExecutionStatus.PENDING for node_id in node_by_id}
        remaining_dependencies = {
            node_id: len(incoming.get(node_id, []))
            for node_id in node_by_id
        }
        ready_queue = deque(
            node.id
            for node in definition.nodes
            if remaining_dependencies[node.id] == 0
            and node.type == NodeType.MANUAL_TRIGGER
        )
        outputs: dict[str, Any] = {}
        active_edges: dict[str, bool] = {}
        failure: ExecutionFailure | None = None
        cancelled = False

        while ready_queue:
            if _execution_is_cancelled(execution_id, cancellation):
                cancelled = True
                _mark_remaining(
                    execution_id,
                    states,
                    NodeExecutionStatus.CANCELLED,
                    "Node was cancelled before it became ready.",
                )
                break

            ready = [
                node_by_id[node_id]
                for node_id in ready_queue
                if states[node_id] is NodeExecutionStatus.PENDING
            ]
            ready_queue.clear()

            inputs = {
                node.id: _node_input(
                    node,
                    incoming,
                    active_edges,
                    outputs,
                    workflow_input,
                )
                for node in ready
            }
            for node in ready:
                try:
                    validate_json_data(
                        inputs[node.id],
                        limit_bytes=MAX_NODE_OUTPUT_BYTES,
                    )
                except ExecutionDataError as exc:
                    failure = ExecutionFailure("invalid_input", str(exc))
                    states[node.id] = NodeExecutionStatus.FAILED
                    _persist_node_states(
                        execution_id,
                        [
                            (
                                node.id,
                                NodeExecutionStatus.FAILED,
                                "node.failed",
                                "Node input exceeded execution limits.",
                                inputs[node.id],
                                None,
                                failure.category,
                                failure.message,
                            )
                        ],
                    )
                    break
            if failure is not None:
                break

            for node in ready:
                states[node.id] = NodeExecutionStatus.RUNNING
            results = _dispatch_batch(
                execution_id,
                ready,
                inputs,
                workflow_input,
                variables,
                outputs,
                cancellation,
            )
            batch_failure, batch_cancelled = _persist_batch_results(
                execution_id,
                results,
                inputs,
                states,
                outputs,
            )
            failure = failure or batch_failure
            cancelled = cancelled or batch_cancelled

            skipped_nodes: deque[str] = deque()
            for node in ready:
                result = results[node.id]
                if not isinstance(result, NodeResult):
                    continue
                for edge in outgoing.get(node.id, []):
                    if result.active_handle is None:
                        active_edges[edge.id] = True
                    else:
                        handle = edge.source_handle or edge.label
                        active_edges[edge.id] = handle == result.active_handle
                    remaining_dependencies[edge.target] -= 1
                    if remaining_dependencies[edge.target] < 0:
                        failure = ExecutionFailure(
                            "dependency_failure",
                            "Execution graph dependency count became inconsistent.",
                        )
                        break
                    if remaining_dependencies[edge.target] == 0:
                        if any(
                            active_edges.get(parent_edge.id, False)
                            for parent_edge in incoming[edge.target]
                        ):
                            ready_queue.append(edge.target)
                        else:
                            states[edge.target] = NodeExecutionStatus.SKIPPED
                            skipped_nodes.append(edge.target)
                if failure is not None:
                    break

            skip_changes: list[
                tuple[
                    str,
                    NodeExecutionStatus,
                    str,
                    str,
                    Any,
                    Any,
                    str | None,
                    str | None,
                ]
            ] = []
            while skipped_nodes and failure is None:
                skipped_id = skipped_nodes.popleft()
                skip_changes.append(
                    (
                        skipped_id,
                        NodeExecutionStatus.SKIPPED,
                        "node.skipped",
                        "Node was skipped because its incoming branch was inactive.",
                        None,
                        None,
                        None,
                        None,
                    )
                )
                for edge in outgoing.get(skipped_id, []):
                    active_edges[edge.id] = False
                    remaining_dependencies[edge.target] -= 1
                    if remaining_dependencies[edge.target] < 0:
                        failure = ExecutionFailure(
                            "dependency_failure",
                            "Execution graph dependency count became inconsistent.",
                        )
                        break
                    if remaining_dependencies[edge.target] == 0:
                        if any(
                            active_edges.get(parent_edge.id, False)
                            for parent_edge in incoming[edge.target]
                        ):
                            ready_queue.append(edge.target)
                        else:
                            states[edge.target] = NodeExecutionStatus.SKIPPED
                            skipped_nodes.append(edge.target)
            _persist_node_states(execution_id, skip_changes)

            if failure is not None:
                _mark_remaining(
                    execution_id,
                    states,
                    NodeExecutionStatus.SKIPPED,
                    "Node was skipped because an upstream node failed.",
                )
                _persist_workflow_terminal(
                    execution_id,
                    ExecutionStatus.FAILED,
                    error_category=failure.category,
                    error_message=failure.message,
                )
                return

            if cancelled or _execution_is_cancelled(execution_id, cancellation):
                _mark_remaining(
                    execution_id,
                    states,
                    NodeExecutionStatus.CANCELLED,
                    "Node was cancelled before it became ready.",
                )
                _persist_workflow_terminal(execution_id, ExecutionStatus.CANCELLED)
                return

        if failure is not None:
            _mark_remaining(
                execution_id,
                states,
                NodeExecutionStatus.SKIPPED,
                "Node was skipped because an upstream node failed.",
            )
            _persist_workflow_terminal(
                execution_id,
                ExecutionStatus.FAILED,
                error_category=failure.category,
                error_message=failure.message,
            )
            return
        if cancelled or _execution_is_cancelled(execution_id, cancellation):
            _persist_workflow_terminal(execution_id, ExecutionStatus.CANCELLED)
            return
        if any(not is_node_terminal(state.value) for state in states.values()):
            _mark_remaining(
                execution_id,
                states,
                NodeExecutionStatus.SKIPPED,
                "Node was skipped because its dependencies could not be resolved.",
            )
            _persist_workflow_terminal(
                execution_id,
                ExecutionStatus.FAILED,
                error_category="dependency_failure",
                error_message="Execution graph reached a deadlock with unresolved dependencies.",
            )
            return

        end_nodes = [
            node.id
            for node in definition.nodes
            if node.type == NodeType.END and states[node.id] is NodeExecutionStatus.SUCCEEDED
        ]
        if not end_nodes:
            _persist_workflow_terminal(
                execution_id,
                ExecutionStatus.FAILED,
                error_category="dependency_failure",
                error_message="Workflow completed without a successful End node.",
            )
            return
        output = outputs[end_nodes[0]] if len(end_nodes) == 1 else {
            node_id: outputs[node_id] for node_id in end_nodes
        }
        validate_json_data(output, limit_bytes=MAX_CONTEXT_OUTPUT_BYTES)
        _persist_workflow_terminal(execution_id, ExecutionStatus.SUCCEEDED, output=output)
    except (
        InvalidStateTransition,
        KeyError,
        SQLAlchemyError,
        TypeError,
        ValueError,
    ) as exc:
        logger.error(
            "workflow_execution_runner_failed",
            extra={"execution_id": str(execution_id), "exception_type": type(exc).__name__},
        )
        try:
            with SessionLocal() as db:
                execution = db.scalar(
                    select(WorkflowExecution)
                    .where(WorkflowExecution.id == execution_id)
                    .with_for_update()
                )
                if execution is not None and not is_execution_terminal(execution.status):
                    transition_execution(
                        db,
                        execution,
                        ExecutionStatus.FAILED,
                        "execution.failed",
                        "Execution stopped because of an internal runner error.",
                        error_category="internal_execution_error",
                        error_message="Execution stopped because of an internal runner error.",
                    )
                    append_execution_audit(db, execution, "workflow.execution_failed")
                    db.commit()
        except SQLAlchemyError as persistence_error:
            logger.error(
                "workflow_execution_failure_persist_failed",
                extra={
                    "execution_id": str(execution_id),
                    "exception_type": type(persistence_error).__name__,
                },
            )


def _topological_order(definition: WorkflowDefinition) -> list[str]:
    return validate_workflow_definition(definition).topological_order


def reconcile_stale_executions(older_than_seconds: int = 300) -> int:
    cutoff = datetime.now(UTC).timestamp() - older_than_seconds
    cutoff_at = datetime.fromtimestamp(cutoff, tz=UTC)
    reconciled = 0
    with SessionLocal() as db:
        executions = list(
            db.scalars(
                select(WorkflowExecution)
                .where(
                    WorkflowExecution.status.in_(
                        [ExecutionStatus.PENDING.value, ExecutionStatus.RUNNING.value]
                    ),
                    WorkflowExecution.updated_at < cutoff_at,
                )
                .with_for_update(skip_locked=True)
            )
        )
        for execution in executions:
            reconciled += int(fail_stale_execution(db, execution))
        db.commit()
    return reconciled

