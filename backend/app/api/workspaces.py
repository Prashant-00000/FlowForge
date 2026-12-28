import re
from datetime import UTC, datetime, timedelta
from secrets import token_urlsafe
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy import func, select
from sqlalchemy.engine import Row
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.models.auth import User
from app.models.workspace import Workspace, WorkspaceInvitation, WorkspaceMember
from app.schemas.workspace import (
    InvitationAccept,
    InvitationCreate,
    InvitationResponse,
    MemberResponse,
    MemberRoleUpdate,
    Role,
    WorkspaceCreate,
    WorkspaceDetailResponse,
    WorkspaceResponse,
    WorkspaceUpdate,
)
from app.security.dependencies import (
    AuthContext,
    WorkspaceAccess,
    api_error,
    get_current_auth,
    require_workspace_permission,
)
from app.security.permissions import Permission, may_assign_role
from app.security.tokens import hash_refresh_token
from app.services.audit import record_audit
from app.services.email import InvitationDeliveryError, send_workspace_invitation

router = APIRouter(tags=["workspaces"])
INVITATION_LIFETIME = timedelta(days=7)


def _slugify(name: str) -> str:
    stem = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:120] or "workspace"
    return f"{stem}-{uuid4().hex[:8]}"


def _workspace_response(workspace: Workspace, role: str) -> WorkspaceResponse:
    return WorkspaceResponse(
        id=workspace.id,
        name=workspace.name,
        slug=workspace.slug,
        role=Role(role),
        created_at=workspace.created_at,
    )


def _member_response(member: WorkspaceMember, user: User) -> MemberResponse:
    return MemberResponse(
        member_id=member.id,
        user_id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=Role(member.role),
        joined_at=member.joined_at,
    )


def _get_member(
    db: Session,
    workspace_id: UUID,
    member_id: UUID,
) -> Row[tuple[WorkspaceMember, User]]:
    row = db.execute(
        select(WorkspaceMember, User)
        .join(User, User.id == WorkspaceMember.user_id)
        .where(
            WorkspaceMember.id == member_id,
            WorkspaceMember.workspace_id == workspace_id,
        )
        .with_for_update()
    ).first()
    if row is None:
        raise api_error(404, "member_not_found", "Workspace member not found")
    return row


def _lock_workspace(db: Session, workspace_id: UUID) -> None:
    db.scalar(select(Workspace.id).where(Workspace.id == workspace_id).with_for_update())


def _owner_count(db: Session, workspace_id: UUID) -> int:
    return int(
        db.scalar(
            select(func.count())
            .select_from(WorkspaceMember)
            .where(
                WorkspaceMember.workspace_id == workspace_id,
                WorkspaceMember.role == Role.OWNER.value,
            )
        )
        or 0
    )


@router.post("/workspaces", response_model=WorkspaceResponse, status_code=status.HTTP_201_CREATED)
def create_workspace(
    payload: WorkspaceCreate,
    request: Request,
    current: AuthContext = Depends(get_current_auth),
    db: Session = Depends(get_db),
) -> WorkspaceResponse:
    workspace = Workspace(
        name=payload.name,
        slug=_slugify(payload.name),
        created_by_id=current.user.id,
    )
    db.add(workspace)
    db.flush()
    owner = WorkspaceMember(
        workspace_id=workspace.id,
        user_id=current.user.id,
        role=Role.OWNER.value,
    )
    db.add(owner)
    record_audit(
        db,
        request,
        "workspace.created",
        "workspace",
        actor_user_id=current.user.id,
        workspace_id=workspace.id,
        resource_id=workspace.id,
        metadata={"name": workspace.name},
    )
    db.commit()
    db.refresh(workspace)
    return _workspace_response(workspace, owner.role)


@router.get("/workspaces", response_model=list[WorkspaceResponse])
def list_workspaces(
    current: AuthContext = Depends(get_current_auth),
    db: Session = Depends(get_db),
) -> list[WorkspaceResponse]:
    rows = db.execute(
        select(Workspace, WorkspaceMember)
        .join(WorkspaceMember, WorkspaceMember.workspace_id == Workspace.id)
        .where(
            WorkspaceMember.user_id == current.user.id,
            Workspace.archived_at.is_(None),
        )
        .order_by(Workspace.created_at)
    )
    return [_workspace_response(workspace, member.role) for workspace, member in rows]


@router.get("/workspaces/{workspace_id}", response_model=WorkspaceDetailResponse)
def get_workspace(
    access: WorkspaceAccess = Depends(
        require_workspace_permission(Permission.WORKSPACE_READ)
    ),
) -> WorkspaceDetailResponse:
    return WorkspaceDetailResponse(
        id=access.workspace.id,
        name=access.workspace.name,
        slug=access.workspace.slug,
        role=Role(access.membership.role),
        created_at=access.workspace.created_at,
        archived_at=access.workspace.archived_at,
    )


@router.patch("/workspaces/{workspace_id}", response_model=WorkspaceDetailResponse)
def update_workspace(
    payload: WorkspaceUpdate,
    request: Request,
    access: WorkspaceAccess = Depends(
        require_workspace_permission(Permission.WORKSPACE_UPDATE)
    ),
    db: Session = Depends(get_db),
) -> WorkspaceDetailResponse:
    access.workspace.name = payload.name
    record_audit(
        db,
        request,
        "workspace.updated",
        "workspace",
        actor_user_id=access.membership.user_id,
        workspace_id=access.workspace.id,
        resource_id=access.workspace.id,
        metadata={"name": payload.name},
    )
    db.commit()
    db.refresh(access.workspace)
    return WorkspaceDetailResponse(
        id=access.workspace.id,
        name=access.workspace.name,
        slug=access.workspace.slug,
        role=Role(access.membership.role),
        created_at=access.workspace.created_at,
        archived_at=access.workspace.archived_at,
    )


@router.delete("/workspaces/{workspace_id}", status_code=status.HTTP_204_NO_CONTENT)
def archive_workspace(
    request: Request,
    access: WorkspaceAccess = Depends(
        require_workspace_permission(Permission.WORKSPACE_ARCHIVE)
    ),
    current: AuthContext = Depends(get_current_auth),
    db: Session = Depends(get_db),
) -> None:
    access.workspace.archived_at = datetime.now(UTC)
    record_audit(
        db,
        request,
        "workspace.archived",
        "workspace",
        actor_user_id=current.user.id,
        workspace_id=access.workspace.id,
        resource_id=access.workspace.id,
    )
    db.commit()


@router.get(
    "/workspaces/{workspace_id}/members",
    response_model=list[MemberResponse],
)
def list_members(
    access: WorkspaceAccess = Depends(
        require_workspace_permission(Permission.MEMBERS_READ)
    ),
    db: Session = Depends(get_db),
) -> list[MemberResponse]:
    rows = db.execute(
        select(WorkspaceMember, User)
        .join(User, User.id == WorkspaceMember.user_id)
        .where(WorkspaceMember.workspace_id == access.workspace.id)
        .order_by(WorkspaceMember.joined_at)
    )
    return [_member_response(member, user) for member, user in rows]


@router.post(
    "/workspaces/{workspace_id}/invitations",
    response_model=InvitationResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_invitation(
    payload: InvitationCreate,
    request: Request,
    access: WorkspaceAccess = Depends(
        require_workspace_permission(Permission.MEMBERS_INVITE)
    ),
    current: AuthContext = Depends(get_current_auth),
    db: Session = Depends(get_db),
) -> InvitationResponse:
    if payload.role is Role.OWNER or not may_assign_role(access.membership.role, payload.role):
        raise api_error(403, "role_assignment_denied", "You cannot invite a member with this role")

    existing_member = db.scalar(
        select(WorkspaceMember.id)
        .join(User, User.id == WorkspaceMember.user_id)
        .where(
            WorkspaceMember.workspace_id == access.workspace.id,
            User.email == payload.email,
        )
    )
    if existing_member is not None:
        raise api_error(409, "already_a_member", "This user is already a workspace member")

    invitation = db.scalar(
        select(WorkspaceInvitation)
        .where(
            WorkspaceInvitation.workspace_id == access.workspace.id,
            WorkspaceInvitation.email == payload.email,
        )
        .with_for_update()
    )
    now = datetime.now(UTC)
    if invitation is not None and invitation.accepted_at is None and invitation.expires_at > now:
        raise api_error(409, "invitation_pending", "An unexpired invitation already exists")

    raw_token = token_urlsafe(48)
    if invitation is None:
        invitation = WorkspaceInvitation(
            workspace_id=access.workspace.id,
            invited_by_id=current.user.id,
            email=payload.email,
            role=payload.role.value,
            token_hash=hash_refresh_token(raw_token),
            expires_at=now + INVITATION_LIFETIME,
        )
        db.add(invitation)
    else:
        invitation.invited_by_id = current.user.id
        invitation.role = payload.role.value
        invitation.token_hash = hash_refresh_token(raw_token)
        invitation.expires_at = now + INVITATION_LIFETIME
        invitation.accepted_at = None

    db.flush()
    record_audit(
        db,
        request,
        "workspace.invitation_created",
        "invitation",
        actor_user_id=current.user.id,
        workspace_id=access.workspace.id,
        resource_id=invitation.id,
        metadata={"email": payload.email, "role": payload.role.value},
    )
    try:
        send_workspace_invitation(
            recipient=payload.email,
            workspace_name=access.workspace.name,
            inviter_name=current.user.full_name,
            token=raw_token,
            expires_in_days=INVITATION_LIFETIME.days,
        )
        db.commit()
    except InvitationDeliveryError as exc:
        db.rollback()
        raise api_error(
            503,
            "invitation_delivery_failed",
            "Invitation email could not be delivered; please try again",
        ) from exc
    except IntegrityError as exc:
        db.rollback()
        raise api_error(409, "invitation_conflict", "An invitation could not be created") from exc
    db.refresh(invitation)
    return InvitationResponse(
        id=invitation.id,
        workspace_id=invitation.workspace_id,
        email=invitation.email,
        role=Role(invitation.role),
        expires_at=invitation.expires_at,
        delivery_status="sent",
    )


@router.post("/invitations/accept", response_model=MemberResponse)
def accept_invitation(
    payload: InvitationAccept,
    request: Request,
    current: AuthContext = Depends(get_current_auth),
    db: Session = Depends(get_db),
) -> MemberResponse:
    invitation = db.scalar(
        select(WorkspaceInvitation)
        .where(WorkspaceInvitation.token_hash == hash_refresh_token(payload.token))
        .with_for_update()
    )
    now = datetime.now(UTC)
    if (
        invitation is None
        or invitation.accepted_at is not None
        or invitation.expires_at <= now
        or invitation.email != current.user.email
    ):
        raise api_error(404, "invitation_not_found", "Invitation is invalid or expired")
    workspace = db.get(Workspace, invitation.workspace_id)
    if workspace is None or workspace.archived_at is not None:
        raise api_error(404, "invitation_not_found", "Invitation is invalid or expired")
    member = WorkspaceMember(
        workspace_id=workspace.id,
        user_id=current.user.id,
        role=invitation.role,
    )
    db.add(member)
    invitation.accepted_at = now
    record_audit(
        db,
        request,
        "workspace.invitation_accepted",
        "invitation",
        actor_user_id=current.user.id,
        workspace_id=workspace.id,
        resource_id=invitation.id,
    )
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise api_error(409, "already_a_member", "This user is already a workspace member") from exc
    db.refresh(member)
    return _member_response(member, current.user)


@router.patch(
    "/workspaces/{workspace_id}/members/{member_id}",
    response_model=MemberResponse,
)
def update_member_role(
    member_id: UUID,
    payload: MemberRoleUpdate,
    request: Request,
    access: WorkspaceAccess = Depends(
        require_workspace_permission(Permission.MEMBERS_MANAGE)
    ),
    current: AuthContext = Depends(get_current_auth),
    db: Session = Depends(get_db),
) -> MemberResponse:
    if not may_assign_role(access.membership.role, payload.role):
        raise api_error(403, "role_assignment_denied", "You cannot assign this role")

    _lock_workspace(db, access.workspace.id)
    member, user = _get_member(db, access.workspace.id, member_id)
    if member.role == Role.OWNER.value and access.membership.role != Role.OWNER.value:
        raise api_error(403, "owner_role_protected", "Only an owner can change an owner role")
    if (
        member.role == Role.OWNER.value
        and payload.role is not Role.OWNER
        and _owner_count(db, access.workspace.id) <= 1
    ):
        raise api_error(409, "last_owner", "A workspace must retain at least one owner")

    old_role = member.role
    member.role = payload.role.value
    record_audit(
        db,
        request,
        "workspace.member_role_changed",
        "workspace_member",
        actor_user_id=current.user.id,
        workspace_id=access.workspace.id,
        resource_id=member.id,
        metadata={"old_role": old_role, "new_role": member.role},
    )
    db.commit()
    db.refresh(member)
    return _member_response(member, user)


@router.delete(
    "/workspaces/{workspace_id}/members/{member_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def remove_member(
    member_id: UUID,
    request: Request,
    access: WorkspaceAccess = Depends(
        require_workspace_permission(Permission.MEMBERS_MANAGE)
    ),
    current: AuthContext = Depends(get_current_auth),
    db: Session = Depends(get_db),
) -> None:
    _lock_workspace(db, access.workspace.id)
    member, user = _get_member(db, access.workspace.id, member_id)
    if member.role == Role.OWNER.value and access.membership.role != Role.OWNER.value:
        raise api_error(403, "owner_role_protected", "Only an owner can remove an owner")
    if member.role == Role.OWNER.value and _owner_count(db, access.workspace.id) <= 1:
        raise api_error(409, "last_owner", "A workspace must retain at least one owner")

    record_audit(
        db,
        request,
        "workspace.member_removed",
        "workspace_member",
        actor_user_id=current.user.id,
        workspace_id=access.workspace.id,
        resource_id=member.id,
        metadata={"user_id": str(user.id), "email": user.email},
    )
    db.delete(member)
    db.commit()
