import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from threading import Barrier
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from app.core.db import SessionLocal
from app.main import app
from app.models.audit import AuditLog
from app.models.auth import User
from app.models.execution import ExecutionEvent, NodeExecution, WorkflowExecution
from app.models.workspace import Workspace, WorkspaceMember


@dataclass
class WorkflowActor:
    client: TestClient
    workspace_id: str
    headers: dict[str, str]
    emails: set[str] = field(default_factory=set)


def register_user(client: TestClient, email: str) -> tuple[str, str]:
    response = client.post(
        "/api/v1/auth/register",
        json={"email": email, "full_name": "Phase Three Tester", "password": "ValidPassword-2026!"},
    )
    assert response.status_code == 201
    result = response.json()
    return result["access_token"], result["user"]["id"]


@pytest.fixture
def workflow_actor() -> Iterator[WorkflowActor]:
    with TestClient(app) as client:
        email = f"phase3-{uuid4().hex}@example.com"
        access_token, _user_id = register_user(client, email)
        headers = {"Authorization": f"Bearer {access_token}"}
        workspace_response = client.post(
            "/api/v1/workspaces",
            json={"name": f"Phase Three {uuid4().hex[:8]}"},
            headers=headers,
        )
        assert workspace_response.status_code == 201
        actor = WorkflowActor(
            client=client,
            workspace_id=workspace_response.json()["id"],
            headers=headers,
            emails={email},
        )
        try:
            yield actor
        finally:
            with SessionLocal() as db:
                db.execute(delete(Workspace).where(Workspace.id == UUID(actor.workspace_id)))
                db.execute(delete(User).where(User.email.in_(actor.emails)))
                db.commit()


def valid_definition(trigger_label: str = "Start") -> dict[str, object]:
    return {
        "nodes": [
            {
                "id": "trigger",
                "type": "manual_trigger",
                "label": trigger_label,
                "config": {},
                "position": {"x": 20, "y": 30},
            },
            {
                "id": "finish",
                "type": "end",
                "label": "Finish",
                "config": {},
                "position": {"x": 220, "y": 30},
            },
        ],
        "edges": [{"id": "start-finish", "source": "trigger", "target": "finish"}],
        "variables": [],
    }


def workflow_url(actor: WorkflowActor, workflow_id: str = "") -> str:
    base = f"/api/v1/workspaces/{actor.workspace_id}/workflows"
    return f"{base}/{workflow_id}" if workflow_id else base


def _published_workflow(
    actor: WorkflowActor,
    name: str,
    definition: dict[str, object],
) -> tuple[str, str]:
    created = actor.client.post(
        workflow_url(actor),
        json={"name": name},
        headers=actor.headers,
    )
    assert created.status_code == 201, created.text
    workflow_id = created.json()["id"]
    root = workflow_url(actor, workflow_id)
    saved = actor.client.put(
        f"{root}/draft",
        json={**definition, "expected_revision": 1},
        headers=actor.headers,
    )
    assert saved.status_code == 200, saved.text
    published = actor.client.post(
        f"{root}/publish",
        json={"expected_revision": saved.json()["draft"]["revision"]},
        headers=actor.headers,
    )
    assert published.status_code == 200, published.text
    return workflow_id, root


def _wait_for_execution(
    actor: WorkflowActor,
    root: str,
    execution_id: str,
) -> dict[str, object]:
    for _ in range(100):
        response = actor.client.get(
            f"{root}/executions/{execution_id}",
            headers=actor.headers,
        )
        assert response.status_code == 200, response.text
        execution = response.json()
        if execution["status"] in {"succeeded", "failed", "cancelled"}:
            return execution
        time.sleep(0.05)
    raise AssertionError("Execution did not reach a terminal state")


def _node(
    node_id: str,
    node_type: str,
    config: dict[str, object] | None = None,
) -> dict[str, object]:
    return {
        "id": node_id,
        "type": node_type,
        "config": config or {},
        "position": {"x": 0, "y": 0},
    }


def _edge(
    edge_id: str,
    source: str,
    target: str,
    *,
    source_handle: str | None = None,
) -> dict[str, object]:
    edge: dict[str, object] = {"id": edge_id, "source": source, "target": target}
    if source_handle is not None:
        edge["sourceHandle"] = source_handle
    return edge


def test_workflow_draft_publish_history_restore_duplicate_and_archive(
    workflow_actor: WorkflowActor,
) -> None:
    actor = workflow_actor
    created = actor.client.post(
        workflow_url(actor),
        json={"name": "Customer onboarding", "description": "Set up a new account"},
        headers=actor.headers,
    )
    assert created.status_code == 201
    workflow_id = created.json()["id"]
    draft_url = workflow_url(actor, workflow_id)

    listed = actor.client.get(workflow_url(actor), headers=actor.headers)
    assert listed.status_code == 200
    assert listed.json()["total"] == 1
    assert listed.json()["items"][0]["name"] == "Customer onboarding"

    saved = actor.client.put(
        f"{draft_url}/draft",
        json={**valid_definition(), "expected_revision": 1},
        headers=actor.headers,
    )
    assert saved.status_code == 200
    assert saved.json()["draft"]["revision"] == 2
    assert actor.client.post(f"{draft_url}/validate", headers=actor.headers).json()["valid"] is True

    published = actor.client.post(
        f"{draft_url}/publish",
        json={"expected_revision": 2},
        headers=actor.headers,
    )
    assert published.status_code == 200
    assert published.json()["version"]["version_number"] == 1
    assert published.json()["version"]["published_by_name"] == "Phase Three Tester"

    published_version_url = f"{draft_url}/versions/1"
    original = actor.client.get(published_version_url, headers=actor.headers).json()
    assert next(node["label"] for node in original["nodes"] if node["id"] == "trigger") == "Start"
    assert actor.client.put(
        published_version_url,
        json={**valid_definition("Mutated"), "expected_revision": 2},
        headers=actor.headers,
    ).status_code in {404, 405}

    created_draft = actor.client.post(
        f"{draft_url}/draft",
        json={"expected_workflow_revision": published.json()["workflow"]["workflow_revision"]},
        headers=actor.headers,
    )
    assert created_draft.status_code == 200
    assert next(
        node for node in created_draft.json()["draft"]["nodes"] if node["id"] == "trigger"
    )["label"] == "Start"
    changed = actor.client.put(
        f"{draft_url}/draft",
        json={**valid_definition("Changed draft"), "expected_revision": 1},
        headers=actor.headers,
    )
    assert changed.status_code == 200
    immutable = actor.client.get(published_version_url, headers=actor.headers).json()
    assert next(node for node in immutable["nodes"] if node["id"] == "trigger")["label"] == "Start"

    duplicate = actor.client.post(
        f"{draft_url}/duplicate",
        json={"name": "Onboarding copy"},
        headers=actor.headers,
    )
    assert duplicate.status_code == 201
    assert duplicate.json()["name"] == "Onboarding copy"
    assert next(
        node for node in duplicate.json()["draft"]["nodes"] if node["id"] == "trigger"
    )["label"] == "Changed draft"

    assert actor.client.delete(draft_url, headers=actor.headers).status_code == 204
    archived = actor.client.get(f"{draft_url}?status=archived", headers=actor.headers)
    assert archived.status_code == 200

    with SessionLocal() as db:
        actions = set(
            db.scalars(
                select(AuditLog.action).where(
                    AuditLog.workspace_id == UUID(actor.workspace_id),
                )
            )
        )
    assert {"workflow.created", "workflow.published", "workflow.archived"} <= actions


def test_invalid_publish_and_optimistic_revision_conflict(workflow_actor: WorkflowActor) -> None:
    actor = workflow_actor
    created = actor.client.post(
        workflow_url(actor),
        json={"name": "Invalid draft", "description": ""},
        headers=actor.headers,
    )
    workflow_id = created.json()["id"]
    url = workflow_url(actor, workflow_id)
    invalid = {
        "nodes": [
            {"id": "trigger", "type": "manual_trigger", "config": {}, "position": {"x": 0, "y": 0}},
        ],
        "edges": [],
        "variables": [],
    }
    saved = actor.client.put(
        f"{url}/draft",
        json={**invalid, "expected_revision": 1},
        headers=actor.headers,
    )
    assert saved.status_code == 200
    invalid_publish = actor.client.post(
        f"{url}/publish",
        json={"expected_revision": 2},
        headers=actor.headers,
    )
    assert invalid_publish.status_code == 422
    assert invalid_publish.json()["detail"]["code"] == "workflow_invalid"

    stale_save = actor.client.put(
        f"{url}/draft",
        json={**valid_definition(), "expected_revision": 1},
        headers=actor.headers,
    )
    assert stale_save.status_code == 409
    assert stale_save.json()["detail"]["code"] == "revision_conflict"


def test_workspace_isolation_and_editor_publish_permission(workflow_actor: WorkflowActor) -> None:
    actor = workflow_actor
    email = f"phase3-editor-{uuid4().hex}@example.com"
    editor_token, editor_id = register_user(actor.client, email)
    actor.emails.add(email)
    with SessionLocal() as db:
        db.add(
            WorkspaceMember(
                workspace_id=UUID(actor.workspace_id),
                user_id=UUID(editor_id),
                role="editor",
            )
        )
        db.commit()

    editor_headers = {"Authorization": f"Bearer {editor_token}"}
    created = actor.client.post(
        workflow_url(actor),
        json={"name": "Editor draft", "description": ""},
        headers=editor_headers,
    )
    assert created.status_code == 201
    workflow_id = created.json()["id"]
    publish = actor.client.post(
        f"{workflow_url(actor, workflow_id)}/publish",
        json={"expected_revision": 1},
        headers=editor_headers,
    )
    assert publish.status_code == 403

    stranger_email = f"phase3-stranger-{uuid4().hex}@example.com"
    stranger_token, _stranger_id = register_user(actor.client, stranger_email)
    actor.emails.add(stranger_email)
    stranger_headers = {"Authorization": f"Bearer {stranger_token}"}
    isolated = actor.client.get(
        workflow_url(actor, workflow_id),
        headers=stranger_headers,
    )
    assert isolated.status_code == 404


def test_version_restore_creates_new_draft_and_records_audit(workflow_actor: WorkflowActor) -> None:
    actor = workflow_actor
    created = actor.client.post(
        workflow_url(actor),
        json={"name": "Restore test", "description": ""},
        headers=actor.headers,
    )
    workflow_id = created.json()["id"]
    url = workflow_url(actor, workflow_id)
    actor.client.put(
        f"{url}/draft",
        json={**valid_definition("Published source"), "expected_revision": 1},
        headers=actor.headers,
    )
    published = actor.client.post(
        f"{url}/publish",
        json={"expected_revision": 2},
        headers=actor.headers,
    )
    assert published.status_code == 200

    restored = actor.client.post(
        f"{url}/versions/1/restore",
        json={"expected_revision": published.json()["workflow"]["workflow_revision"]},
        headers=actor.headers,
    )
    assert restored.status_code == 200
    assert restored.json()["draft"]["version_number"] == 2
    assert next(
        node for node in restored.json()["draft"]["nodes"] if node["id"] == "trigger"
    )["label"] == "Published source"
    with SessionLocal() as db:
        event = db.scalar(
            select(AuditLog).where(
                AuditLog.action == "workflow.version_restored",
                AuditLog.workspace_id == UUID(actor.workspace_id),
            )
        )
    assert event is not None


def test_concurrent_publish_requests_create_only_one_published_version(
    workflow_actor: WorkflowActor,
) -> None:
    actor = workflow_actor
    created = actor.client.post(
        workflow_url(actor),
        json={"name": "Concurrent publish", "description": ""},
        headers=actor.headers,
    )
    workflow_id = created.json()["id"]
    url = workflow_url(actor, workflow_id)
    actor.client.put(
        f"{url}/draft",
        json={**valid_definition(), "expected_revision": 1},
        headers=actor.headers,
    )
    barrier = Barrier(2)

    def publish_once() -> int:
        with TestClient(app) as client:
            barrier.wait(timeout=10)
            response = client.post(
                f"{url}/publish",
                json={"expected_revision": 2},
                headers=actor.headers,
            )
            return response.status_code

    with ThreadPoolExecutor(max_workers=2) as executor:
        statuses = list(executor.map(lambda _index: publish_once(), range(2)))

    assert sorted(statuses) == [200, 409]
    versions = actor.client.get(f"{url}/versions", headers=actor.headers)
    assert versions.status_code == 200
    assert [version["version_number"] for version in versions.json()] == [1]


def test_published_execution_persists_outputs_events_and_idempotency(
    workflow_actor: WorkflowActor,
) -> None:
    actor = workflow_actor
    definition: dict[str, object] = {
        "nodes": [
            _node("trigger", "manual_trigger"),
            _node(
                "map",
                "transform",
                {"operation": "map", "mappings": {"amount": "input.amount"}},
            ),
            _node(
                "multiply",
                "math",
                {"operation": "multiply", "operands": ["nodes.map.output.amount", 2]},
            ),
            _node("finish", "end"),
        ],
        "edges": [
            _edge("trigger-map", "trigger", "map"),
            _edge("map-multiply", "map", "multiply"),
            _edge("multiply-finish", "multiply", "finish"),
        ],
        "variables": [],
    }
    workflow_id, root = _published_workflow(actor, "Persisted run", definition)
    key = f"execution-{uuid4().hex}"
    request_body = {"version_number": 1, "input": {"amount": 21}}
    started = actor.client.post(
        f"{root}/executions",
        json=request_body,
        headers={**actor.headers, "Idempotency-Key": key},
    )
    assert started.status_code == 202, started.text
    duplicate = actor.client.post(
        f"{root}/executions",
        json=request_body,
        headers={**actor.headers, "Idempotency-Key": key},
    )
    assert duplicate.status_code == 200, duplicate.text
    assert duplicate.json()["id"] == started.json()["id"]

    execution = _wait_for_execution(actor, root, started.json()["id"])
    assert execution["status"] == "succeeded"
    assert execution["output"] == {"value": 42}
    assert {node["node_key"]: node["status"] for node in execution["nodes"]} == {
        "trigger": "succeeded",
        "map": "succeeded",
        "multiply": "succeeded",
        "finish": "succeeded",
    }

    events = actor.client.get(
        f"{root}/executions/{started.json()['id']}/events",
        headers=actor.headers,
    )
    assert events.status_code == 200
    assert any(event["event_type"] == "execution.succeeded" for event in events.json())
    filtered = actor.client.get(
        f"{root}/executions",
        params={"status": "succeeded", "search": started.json()["id"][:8]},
        headers=actor.headers,
    )
    assert filtered.status_code == 200
    assert filtered.json()["total"] == 1
    assert filtered.json()["items"][0]["id"] == started.json()["id"]

    conflicting = actor.client.post(
        f"{root}/executions",
        json={"version_number": 1, "input": {"amount": 22}},
        headers={**actor.headers, "Idempotency-Key": key},
    )
    assert conflicting.status_code == 409
    assert conflicting.json()["detail"]["code"] == "idempotency_conflict"

    with SessionLocal() as db:
        persisted = db.get(WorkflowExecution, UUID(started.json()["id"]))
        assert persisted is not None
        assert persisted.workflow_id == UUID(workflow_id)
        assert db.scalar(
            select(NodeExecution.id).where(
                NodeExecution.execution_id == persisted.id,
                NodeExecution.node_key == "multiply",
                NodeExecution.status == "succeeded",
            )
        )
        assert db.scalar(
            select(ExecutionEvent.id).where(
                ExecutionEvent.execution_id == persisted.id,
                ExecutionEvent.event_type == "node.succeeded",
            )
        )


def test_conditional_execution_skips_the_inactive_path(
    workflow_actor: WorkflowActor,
) -> None:
    actor = workflow_actor
    definition: dict[str, object] = {
        "nodes": [
            _node("trigger", "manual_trigger"),
            _node(
                "condition",
                "condition",
                {"field": "input.approved", "operator": "equals", "value": True},
            ),
            _node(
                "approved",
                "transform",
                {"operation": "map", "mappings": {"result": "yes"}},
            ),
            _node(
                "rejected",
                "transform",
                {"operation": "map", "mappings": {"result": "no"}},
            ),
            _node("finish", "end"),
        ],
        "edges": [
            _edge("trigger-condition", "trigger", "condition"),
            _edge("condition-approved", "condition", "approved", source_handle="true"),
            _edge("condition-rejected", "condition", "rejected", source_handle="false"),
            _edge("approved-finish", "approved", "finish"),
            _edge("rejected-finish", "rejected", "finish"),
        ],
        "variables": [],
    }
    _workflow_id, root = _published_workflow(actor, "Conditional run", definition)
    started = actor.client.post(
        f"{root}/executions",
        json={"input": {"approved": True}},
        headers={**actor.headers, "Idempotency-Key": f"condition-{uuid4().hex}"},
    )
    assert started.status_code == 202, started.text
    execution = _wait_for_execution(actor, root, started.json()["id"])
    assert execution["status"] == "succeeded"
    assert execution["output"] == {"result": "yes"}
    states = {node["node_key"]: node["status"] for node in execution["nodes"]}
    assert states["approved"] == "succeeded"
    assert states["rejected"] == "skipped"


def test_parallel_join_and_runtime_failure_are_recorded(
    workflow_actor: WorkflowActor,
) -> None:
    actor = workflow_actor
    parallel_definition: dict[str, object] = {
        "nodes": [
            _node("trigger", "manual_trigger"),
            _node("parallel", "parallel", {"branch_count": 2}),
            _node(
                "left",
                "transform",
                {"operation": "map", "mappings": {"left": 1}},
            ),
            _node(
                "right",
                "transform",
                {"operation": "map", "mappings": {"right": 2}},
            ),
            _node("join", "join", {"parallel_node_id": "parallel"}),
            _node("finish", "end"),
        ],
        "edges": [
            _edge("trigger-parallel", "trigger", "parallel"),
            _edge("parallel-left", "parallel", "left", source_handle="branch_1"),
            _edge("parallel-right", "parallel", "right", source_handle="branch_2"),
            _edge("left-join", "left", "join"),
            _edge("right-join", "right", "join"),
            _edge("join-finish", "join", "finish"),
        ],
        "variables": [],
    }
    _workflow_id, parallel_root = _published_workflow(
        actor,
        "Parallel run",
        parallel_definition,
    )
    started = actor.client.post(
        f"{parallel_root}/executions",
        json={"input": {}},
        headers={**actor.headers, "Idempotency-Key": f"parallel-{uuid4().hex}"},
    )
    assert started.status_code == 202, started.text
    parallel_result = _wait_for_execution(actor, parallel_root, started.json()["id"])
    assert parallel_result["status"] == "succeeded"
    assert parallel_result["output"] == {"left": {"left": 1}, "right": {"right": 2}}

    failure_definition: dict[str, object] = {
        "nodes": [
            _node("trigger", "manual_trigger"),
            _node(
                "divide",
                "math",
                {"operation": "divide", "operands": [10, "input.divisor"]},
            ),
            _node("finish", "end"),
        ],
        "edges": [
            _edge("trigger-divide", "trigger", "divide"),
            _edge("divide-finish", "divide", "finish"),
        ],
        "variables": [],
    }
    _workflow_id, failure_root = _published_workflow(
        actor,
        "Runtime failure",
        failure_definition,
    )
    failure_start = actor.client.post(
        f"{failure_root}/executions",
        json={"input": {"divisor": 0}},
        headers={**actor.headers, "Idempotency-Key": f"failure-{uuid4().hex}"},
    )
    assert failure_start.status_code == 202, failure_start.text
    failed = _wait_for_execution(actor, failure_root, failure_start.json()["id"])
    assert failed["status"] == "failed"
    assert failed["error_category"] == "invalid_input"
    node_states = {node["node_key"]: node for node in failed["nodes"]}
    assert node_states["divide"]["status"] == "failed"
    assert node_states["finish"]["status"] == "skipped"


def test_execution_api_enforces_role_and_tenant_isolation(
    workflow_actor: WorkflowActor,
) -> None:
    actor = workflow_actor
    workflow_id, root = _published_workflow(actor, "Execution permissions", valid_definition())
    viewer_email = f"execution-viewer-{uuid4().hex}@example.com"
    viewer_token, viewer_id = register_user(actor.client, viewer_email)
    actor.emails.add(viewer_email)
    with SessionLocal() as db:
        db.add(
            WorkspaceMember(
                workspace_id=UUID(actor.workspace_id),
                user_id=UUID(viewer_id),
                role="viewer",
            )
        )
        db.commit()
    denied = actor.client.post(
        f"{root}/executions",
        json={"input": {}},
        headers={"Authorization": f"Bearer {viewer_token}"},
    )
    assert denied.status_code == 403

    outsider_email = f"execution-outsider-{uuid4().hex}@example.com"
    outsider_token, _outsider_id = register_user(actor.client, outsider_email)
    actor.emails.add(outsider_email)
    isolated = actor.client.get(
        f"/api/v1/workspaces/{actor.workspace_id}/workflows/{workflow_id}/executions",
        headers={"Authorization": f"Bearer {outsider_token}"},
    )
    assert isolated.status_code == 404
