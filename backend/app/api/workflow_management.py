from datetime import UTC, datetime
from typing import Literal, cast
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.engine.node_registry import node_type_catalog
from app.engine.validation import validate_workflow_definition
from app.models.auth import User
from app.models.workflow import (
    Workflow,
    WorkflowEdge,
    WorkflowNode,
    WorkflowVariable,
    WorkflowVersion,
)
from app.schemas.workflow import (
    GraphEdge,
    GraphNode,
    GraphValidationResponse,
    GraphVariable,
    WorkflowCreate,
    WorkflowDefinition,
    WorkflowDetailResponse,
    WorkflowDraftCreate,
    WorkflowDraftSave,
    WorkflowDuplicateRequest,
    WorkflowMetadataUpdate,
    WorkflowPage,
    WorkflowPublishRequest,
    WorkflowPublishResponse,
    WorkflowRestoreRequest,
    WorkflowSummary,
    WorkflowVersionResponse,
)
from app.security.dependencies import (
    AuthContext,
    WorkspaceAccess,
    api_error,
    get_current_auth,
    require_workspace_permission,
)
from app.security.permissions import Permission
from app.services.audit import record_audit

router = APIRouter(prefix="/workspaces/{workspace_id}/workflows", tags=["workflows"])


def _workflow(
    db: Session,
    workspace_id: UUID,
    workflow_id: UUID,
    *,
    lock: bool = False,
) -> Workflow:
    statement = select(Workflow).where(
        Workflow.id == workflow_id,
        Workflow.workspace_id == workspace_id,
    )
    if lock:
        statement = statement.with_for_update()
    workflow = db.scalar(statement)
    if workflow is None:
        raise api_error(404, "workflow_not_found", "Workflow not found")
    return workflow


def _draft(db: Session, workflow_id: UUID, *, lock: bool = False) -> WorkflowVersion | None:
    statement = select(WorkflowVersion).where(
        WorkflowVersion.workflow_id == workflow_id,
        WorkflowVersion.status == "draft",
    )
    if lock:
        statement = statement.with_for_update()
    return db.scalar(statement)


def _latest_published(db: Session, workflow_id: UUID) -> WorkflowVersion | None:
    return db.scalar(
        select(WorkflowVersion)
        .where(
            WorkflowVersion.workflow_id == workflow_id,
            WorkflowVersion.status == "published",
        )
        .order_by(WorkflowVersion.version_number.desc())
        .limit(1)
    )


def _workflow_summary(db: Session, workflow: Workflow) -> WorkflowSummary:
    latest = _latest_published(db, workflow.id)
    draft = _draft(db, workflow.id)
    creator = db.get(User, workflow.created_by_id) if workflow.created_by_id else None
    return WorkflowSummary(
        id=workflow.id,
        workspace_id=workflow.workspace_id,
        name=workflow.name,
        description=workflow.description,
        status=cast(Literal["draft", "published", "archived"], workflow.status),
        latest_version_number=latest.version_number if latest else None,
        draft_revision=draft.revision if draft else None,
        workflow_revision=workflow.revision,
        creator_name=creator.full_name if creator else None,
        created_at=workflow.created_at,
        updated_at=workflow.updated_at,
    )


def _version_response(db: Session, version: WorkflowVersion) -> WorkflowVersionResponse:
    creator = db.get(User, version.created_by_id) if version.created_by_id else None
    publisher = db.get(User, version.published_by_id) if version.published_by_id else None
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
    return WorkflowVersionResponse(
        id=version.id,
        workflow_id=version.workflow_id,
        version_number=version.version_number,
        status=cast(Literal["draft", "published"], version.status),
        revision=version.revision,
        created_by_id=version.created_by_id,
        created_by_name=creator.full_name if creator else None,
        published_by_id=version.published_by_id,
        published_by_name=publisher.full_name if publisher else None,
        published_at=version.published_at,
        created_at=version.created_at,
        updated_at=version.updated_at,
        nodes=[
            GraphNode(
                id=node.node_key,
                type=node.node_type,
                label=node.label,
                config=node.config,
                position={"x": node.position_x, "y": node.position_y},
            )
            for node in nodes
        ],
        edges=[
            GraphEdge.model_validate(
                {
                    "id": edge.edge_key,
                    "source": edge.source_node_key,
                    "target": edge.target_node_key,
                    "sourceHandle": edge.source_handle,
                    "targetHandle": edge.target_handle,
                    "label": edge.label,
                }
            )
            for edge in edges
        ],
        variables=[
            GraphVariable(
                key=variable.variable_key,
                value_type=cast(
                    Literal["string", "number", "boolean", "object", "array"],
                    variable.value_type,
                ),
                value=variable.value_json,
            )
            for variable in variables
        ],
    )


def _detail(db: Session, workflow: Workflow) -> WorkflowDetailResponse:
    summary = _workflow_summary(db, workflow)
    draft = _draft(db, workflow.id)
    return WorkflowDetailResponse(
        **summary.model_dump(),
        draft=_version_response(db, draft) if draft else None,
        latest_published_version=summary.latest_version_number,
    )


def _definition(db: Session, version: WorkflowVersion) -> WorkflowDefinition:
    response = _version_response(db, version)
    return WorkflowDefinition.model_validate(
        {
            "nodes": [node.model_dump(mode="json") for node in response.nodes],
            "edges": [edge.model_dump(mode="json") for edge in response.edges],
            "variables": [variable.model_dump(mode="json") for variable in response.variables],
        }
    )


def _save_definition(
    db: Session,
    version_id: UUID,
    definition: WorkflowDefinition,
) -> None:
    db.execute(delete(WorkflowEdge).where(WorkflowEdge.version_id == version_id))
    db.execute(delete(WorkflowNode).where(WorkflowNode.version_id == version_id))
    db.execute(delete(WorkflowVariable).where(WorkflowVariable.version_id == version_id))
    db.add_all(
        [
            WorkflowNode(
                version_id=version_id,
                node_key=node.id,
                node_type=node.type,
                label=node.label,
                config=node.config,
                position_x=node.position["x"],
                position_y=node.position["y"],
            )
            for node in definition.nodes
        ]
    )
    db.add_all(
        [
            WorkflowEdge(
                version_id=version_id,
                edge_key=edge.id,
                source_node_key=edge.source,
                target_node_key=edge.target,
                source_handle=edge.source_handle,
                target_handle=edge.target_handle,
                label=edge.label,
            )
            for edge in definition.edges
        ]
    )
    db.add_all(
        [
            WorkflowVariable(
                version_id=version_id,
                variable_key=variable.key,
                value_type=variable.value_type,
                value_json=variable.value,
            )
            for variable in definition.variables
        ]
    )


def _next_version_number(db: Session, workflow_id: UUID) -> int:
    return int(
        db.scalar(
            select(func.coalesce(func.max(WorkflowVersion.version_number), 0)).where(
                WorkflowVersion.workflow_id == workflow_id
            )
        )
        or 0
    ) + 1


def _copy_graph(db: Session, source: WorkflowVersion, target: WorkflowVersion) -> None:
    _save_definition(db, target.id, _definition(db, source))


def _ensure_not_archived(workflow: Workflow) -> None:
    if workflow.status == "archived":
        raise api_error(409, "workflow_archived", "Archived workflows cannot be changed")


@router.post("", response_model=WorkflowDetailResponse, status_code=status.HTTP_201_CREATED)
def create_workflow(
    payload: WorkflowCreate,
    request: Request,
    access: WorkspaceAccess = Depends(
        require_workspace_permission(Permission.WORKFLOWS_CREATE)
    ),
    current: AuthContext = Depends(get_current_auth),
    db: Session = Depends(get_db),
) -> WorkflowDetailResponse:
    workflow = Workflow(
        workspace_id=access.workspace.id,
        created_by_id=current.user.id,
        name=payload.name,
        description=payload.description,
        status="draft",
        revision=1,
    )
    db.add(workflow)
    db.flush()
    draft = WorkflowVersion(
        workflow_id=workflow.id,
        version_number=1,
        status="draft",
        revision=1,
        created_by_id=current.user.id,
    )
    db.add(draft)
    record_audit(
        db,
        request,
        "workflow.created",
        "workflow",
        actor_user_id=current.user.id,
        workspace_id=access.workspace.id,
        resource_id=workflow.id,
        metadata={"name": workflow.name},
    )
    db.commit()
    db.refresh(workflow)
    db.refresh(draft)
    return _detail(db, workflow)


@router.get("", response_model=WorkflowPage)
def list_workflows(
    status_filter: Literal["draft", "published", "archived"] | None = Query(
        default=None, alias="status"
    ),
    search: str | None = Query(default=None, min_length=1, max_length=100),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    access: WorkspaceAccess = Depends(
        require_workspace_permission(Permission.WORKFLOWS_READ)
    ),
    db: Session = Depends(get_db),
) -> WorkflowPage:
    filters = [Workflow.workspace_id == access.workspace.id]
    if status_filter is None:
        filters.append(Workflow.status != "archived")
    else:
        filters.append(Workflow.status == status_filter)
    if search:
        filters.append(Workflow.name.ilike(f"%{search}%"))
    total = int(db.scalar(select(func.count()).select_from(Workflow).where(*filters)) or 0)
    workflows = db.scalars(
        select(Workflow)
        .where(*filters)
        .order_by(Workflow.updated_at.desc(), Workflow.id)
        .limit(limit)
        .offset(offset)
    )
    return WorkflowPage(
        items=[_workflow_summary(db, workflow) for workflow in workflows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post("/validate", response_model=GraphValidationResponse)
def validate_unsaved_workflow(
    definition: WorkflowDefinition,
    access: WorkspaceAccess = Depends(
        require_workspace_permission(Permission.WORKFLOWS_READ)
    ),
) -> GraphValidationResponse:
    del access
    return validate_workflow_definition(definition)


@router.get("/node-types", response_model=list[dict[str, object]])
def list_node_types(
    access: WorkspaceAccess = Depends(
        require_workspace_permission(Permission.WORKFLOWS_READ)
    ),
) -> list[dict[str, object]]:
    del access
    return node_type_catalog()


@router.get("/{workflow_id}", response_model=WorkflowDetailResponse)
def get_workflow(
    workflow_id: UUID,
    access: WorkspaceAccess = Depends(
        require_workspace_permission(Permission.WORKFLOWS_READ)
    ),
    db: Session = Depends(get_db),
) -> WorkflowDetailResponse:
    return _detail(db, _workflow(db, access.workspace.id, workflow_id))


@router.patch("/{workflow_id}", response_model=WorkflowDetailResponse)
def update_workflow_metadata(
    workflow_id: UUID,
    payload: WorkflowMetadataUpdate,
    request: Request,
    access: WorkspaceAccess = Depends(
        require_workspace_permission(Permission.WORKFLOWS_EDIT)
    ),
    current: AuthContext = Depends(get_current_auth),
    db: Session = Depends(get_db),
) -> WorkflowDetailResponse:
    workflow = _workflow(db, access.workspace.id, workflow_id)
    _ensure_not_archived(workflow)
    result = db.execute(
        update(Workflow)
        .where(
            Workflow.id == workflow.id,
            Workflow.revision == payload.expected_revision,
            Workflow.status != "archived",
        )
        .values(
            name=payload.name,
            description=payload.description,
            revision=Workflow.revision + 1,
            updated_at=datetime.now(UTC),
        )
        .returning(Workflow.id)
        .execution_options(synchronize_session=False)
    )
    if result.scalar_one_or_none() is None:
        raise api_error(409, "revision_conflict", "Workflow metadata changed; reload before saving")
    record_audit(
        db,
        request,
        "workflow.updated",
        "workflow",
        actor_user_id=current.user.id,
        workspace_id=access.workspace.id,
        resource_id=workflow.id,
        metadata={"name": payload.name},
    )
    db.commit()
    db.expire(workflow)
    return _detail(db, workflow)


@router.put("/{workflow_id}/draft", response_model=WorkflowDetailResponse)
def save_workflow_draft(
    workflow_id: UUID,
    payload: WorkflowDraftSave,
    request: Request,
    access: WorkspaceAccess = Depends(
        require_workspace_permission(Permission.WORKFLOWS_EDIT)
    ),
    current: AuthContext = Depends(get_current_auth),
    db: Session = Depends(get_db),
) -> WorkflowDetailResponse:
    workflow = _workflow(db, access.workspace.id, workflow_id)
    _ensure_not_archived(workflow)
    draft = _draft(db, workflow.id)
    if draft is None:
        raise api_error(409, "draft_not_found", "Create a draft before saving workflow changes")
    now = datetime.now(UTC)
    result = db.execute(
        update(WorkflowVersion)
        .where(
            WorkflowVersion.id == draft.id,
            WorkflowVersion.status == "draft",
            WorkflowVersion.revision == payload.expected_revision,
        )
        .values(revision=WorkflowVersion.revision + 1, updated_at=now)
        .returning(WorkflowVersion.id)
        .execution_options(synchronize_session=False)
    )
    if result.scalar_one_or_none() is None:
        raise api_error(409, "revision_conflict", "Draft changed; reload before saving")
    draft.revision = payload.expected_revision + 1
    draft.updated_at = now
    _save_definition(db, draft.id, payload)
    workflow.updated_at = now
    record_audit(
        db,
        request,
        "workflow.draft_saved",
        "workflow_version",
        actor_user_id=current.user.id,
        workspace_id=access.workspace.id,
        resource_id=draft.id,
        metadata={"workflow_id": str(workflow.id), "revision": draft.revision},
    )
    db.commit()
    db.refresh(workflow)
    db.refresh(draft)
    return _detail(db, workflow)


@router.post("/{workflow_id}/draft", response_model=WorkflowDetailResponse)
def create_editing_draft(
    workflow_id: UUID,
    payload: WorkflowDraftCreate,
    request: Request,
    access: WorkspaceAccess = Depends(
        require_workspace_permission(Permission.WORKFLOWS_EDIT)
    ),
    current: AuthContext = Depends(get_current_auth),
    db: Session = Depends(get_db),
) -> WorkflowDetailResponse:
    workflow = _workflow(db, access.workspace.id, workflow_id, lock=True)
    _ensure_not_archived(workflow)
    if workflow.revision != payload.expected_workflow_revision:
        raise api_error(409, "revision_conflict", "Workflow changed; reload before editing")
    if _draft(db, workflow.id, lock=True) is not None:
        raise api_error(409, "draft_exists", "This workflow already has an editable draft")

    published = _latest_published(db, workflow.id)
    draft = WorkflowVersion(
        workflow_id=workflow.id,
        version_number=_next_version_number(db, workflow.id),
        status="draft",
        revision=1,
        created_by_id=current.user.id,
    )
    db.add(draft)
    db.flush()
    if published is not None:
        _copy_graph(db, published, draft)
    workflow.status = "draft"
    workflow.revision += 1
    workflow.updated_at = datetime.now(UTC)
    record_audit(
        db,
        request,
        "workflow.draft_created",
        "workflow_version",
        actor_user_id=current.user.id,
        workspace_id=access.workspace.id,
        resource_id=draft.id,
        metadata={"workflow_id": str(workflow.id), "version_number": draft.version_number},
    )
    db.commit()
    db.refresh(workflow)
    db.refresh(draft)
    return _detail(db, workflow)


@router.post("/{workflow_id}/duplicate", response_model=WorkflowDetailResponse, status_code=201)
def duplicate_workflow(
    workflow_id: UUID,
    payload: WorkflowDuplicateRequest,
    request: Request,
    access: WorkspaceAccess = Depends(
        require_workspace_permission(Permission.WORKFLOWS_CREATE)
    ),
    current: AuthContext = Depends(get_current_auth),
    db: Session = Depends(get_db),
) -> WorkflowDetailResponse:
    source = _workflow(db, access.workspace.id, workflow_id)
    _ensure_not_archived(source)
    source_version = _draft(db, source.id) or _latest_published(db, source.id)
    name = payload.name or f"Copy of {source.name}"[:160]
    duplicate = Workflow(
        workspace_id=access.workspace.id,
        created_by_id=current.user.id,
        name=name,
        description=source.description,
        status="draft",
        revision=1,
    )
    db.add(duplicate)
    db.flush()
    draft = WorkflowVersion(
        workflow_id=duplicate.id,
        version_number=1,
        status="draft",
        revision=1,
        created_by_id=current.user.id,
    )
    db.add(draft)
    db.flush()
    if source_version is not None:
        _copy_graph(db, source_version, draft)
    record_audit(
        db,
        request,
        "workflow.duplicated",
        "workflow",
        actor_user_id=current.user.id,
        workspace_id=access.workspace.id,
        resource_id=duplicate.id,
        metadata={"source_workflow_id": str(source.id), "name": name},
    )
    db.commit()
    db.refresh(duplicate)
    db.refresh(draft)
    return _detail(db, duplicate)


@router.post("/{workflow_id}/validate", response_model=GraphValidationResponse)
def validate_saved_workflow(
    workflow_id: UUID,
    access: WorkspaceAccess = Depends(
        require_workspace_permission(Permission.WORKFLOWS_READ)
    ),
    db: Session = Depends(get_db),
) -> GraphValidationResponse:
    workflow = _workflow(db, access.workspace.id, workflow_id)
    version = _draft(db, workflow.id) or _latest_published(db, workflow.id)
    if version is None:
        raise api_error(404, "workflow_version_not_found", "Workflow version not found")
    return validate_workflow_definition(_definition(db, version))


@router.post("/{workflow_id}/publish", response_model=WorkflowPublishResponse)
def publish_workflow(
    workflow_id: UUID,
    payload: WorkflowPublishRequest,
    request: Request,
    access: WorkspaceAccess = Depends(
        require_workspace_permission(Permission.WORKFLOWS_PUBLISH)
    ),
    current: AuthContext = Depends(get_current_auth),
    db: Session = Depends(get_db),
) -> WorkflowPublishResponse:
    workflow = _workflow(db, access.workspace.id, workflow_id, lock=True)
    _ensure_not_archived(workflow)
    draft = _draft(db, workflow.id, lock=True)
    if draft is None:
        raise api_error(409, "draft_not_found", "There is no draft to publish")
    if draft.revision != payload.expected_revision:
        raise api_error(409, "revision_conflict", "Draft changed; reload before publishing")
    validation = validate_workflow_definition(_definition(db, draft))
    if not validation.valid:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "workflow_invalid",
                "message": "Workflow draft must pass validation before publishing",
                "errors": [error.model_dump() for error in validation.errors],
            },
        )
    now = datetime.now(UTC)
    draft.status = "published"
    draft.published_by_id = current.user.id
    draft.published_at = now
    draft.updated_at = now
    workflow.status = "published"
    workflow.revision += 1
    workflow.updated_at = now
    record_audit(
        db,
        request,
        "workflow.published",
        "workflow_version",
        actor_user_id=current.user.id,
        workspace_id=access.workspace.id,
        resource_id=draft.id,
        metadata={"workflow_id": str(workflow.id), "version_number": draft.version_number},
    )
    db.commit()
    db.refresh(workflow)
    db.refresh(draft)
    return WorkflowPublishResponse(
        workflow=_workflow_summary(db, workflow),
        version=_version_response(db, draft),
        validation=validation,
    )


@router.get("/{workflow_id}/versions", response_model=list[WorkflowVersionResponse])
def list_workflow_versions(
    workflow_id: UUID,
    access: WorkspaceAccess = Depends(
        require_workspace_permission(Permission.WORKFLOWS_READ)
    ),
    db: Session = Depends(get_db),
) -> list[WorkflowVersionResponse]:
    workflow = _workflow(db, access.workspace.id, workflow_id)
    versions = db.scalars(
        select(WorkflowVersion)
        .where(
            WorkflowVersion.workflow_id == workflow.id,
            WorkflowVersion.status == "published",
        )
        .order_by(WorkflowVersion.version_number.desc())
    )
    return [_version_response(db, version) for version in versions]


@router.get(
    "/{workflow_id}/versions/{version_number}",
    response_model=WorkflowVersionResponse,
)
def get_workflow_version(
    workflow_id: UUID,
    version_number: int,
    access: WorkspaceAccess = Depends(
        require_workspace_permission(Permission.WORKFLOWS_READ)
    ),
    db: Session = Depends(get_db),
) -> WorkflowVersionResponse:
    workflow = _workflow(db, access.workspace.id, workflow_id)
    version = db.scalar(
        select(WorkflowVersion).where(
            WorkflowVersion.workflow_id == workflow.id,
            WorkflowVersion.version_number == version_number,
            WorkflowVersion.status == "published",
        )
    )
    if version is None:
        raise api_error(404, "workflow_version_not_found", "Workflow version not found")
    return _version_response(db, version)


@router.post(
    "/{workflow_id}/versions/{version_number}/restore",
    response_model=WorkflowDetailResponse,
)
def restore_workflow_version(
    workflow_id: UUID,
    version_number: int,
    payload: WorkflowRestoreRequest,
    request: Request,
    access: WorkspaceAccess = Depends(
        require_workspace_permission(Permission.WORKFLOWS_EDIT)
    ),
    current: AuthContext = Depends(get_current_auth),
    db: Session = Depends(get_db),
) -> WorkflowDetailResponse:
    workflow = _workflow(db, access.workspace.id, workflow_id, lock=True)
    _ensure_not_archived(workflow)
    if workflow.revision != payload.expected_revision:
        raise api_error(409, "revision_conflict", "Workflow changed; reload before restoring")
    if _draft(db, workflow.id, lock=True) is not None:
        raise api_error(409, "draft_exists", "Save or publish the current draft before restoring")
    source = db.scalar(
        select(WorkflowVersion).where(
            WorkflowVersion.workflow_id == workflow.id,
            WorkflowVersion.version_number == version_number,
            WorkflowVersion.status == "published",
        )
    )
    if source is None:
        raise api_error(404, "workflow_version_not_found", "Workflow version not found")
    draft = WorkflowVersion(
        workflow_id=workflow.id,
        version_number=_next_version_number(db, workflow.id),
        status="draft",
        revision=1,
        created_by_id=current.user.id,
    )
    db.add(draft)
    db.flush()
    _copy_graph(db, source, draft)
    workflow.status = "draft"
    workflow.revision += 1
    workflow.updated_at = datetime.now(UTC)
    record_audit(
        db,
        request,
        "workflow.version_restored",
        "workflow_version",
        actor_user_id=current.user.id,
        workspace_id=access.workspace.id,
        resource_id=draft.id,
        metadata={
            "workflow_id": str(workflow.id),
            "restored_version": version_number,
            "draft_version": draft.version_number,
        },
    )
    db.commit()
    db.refresh(workflow)
    db.refresh(draft)
    return _detail(db, workflow)


@router.delete("/{workflow_id}", status_code=status.HTTP_204_NO_CONTENT)
def archive_workflow(
    workflow_id: UUID,
    request: Request,
    access: WorkspaceAccess = Depends(
        require_workspace_permission(Permission.WORKFLOWS_ARCHIVE)
    ),
    current: AuthContext = Depends(get_current_auth),
    db: Session = Depends(get_db),
) -> None:
    workflow = _workflow(db, access.workspace.id, workflow_id, lock=True)
    _ensure_not_archived(workflow)
    now = datetime.now(UTC)
    workflow.status = "archived"
    workflow.archived_at = now
    workflow.revision += 1
    workflow.updated_at = now
    record_audit(
        db,
        request,
        "workflow.archived",
        "workflow",
        actor_user_id=current.user.id,
        workspace_id=access.workspace.id,
        resource_id=workflow.id,
        metadata={"name": workflow.name},
    )
    db.commit()
