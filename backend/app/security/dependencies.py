from collections.abc import Callable
from dataclasses import dataclass
from uuid import UUID

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import InvalidTokenError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.models.auth import User
from app.models.workspace import Workspace, WorkspaceMember
from app.security.permissions import Permission, has_permission
from app.security.tokens import active_refresh_family, decode_access_token

bearer_scheme = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class AuthContext:
    user: User
    family_id: UUID


@dataclass(frozen=True)
class WorkspaceAccess:
    workspace: Workspace
    membership: WorkspaceMember


def api_error(status_code: int, code: str, message: str) -> HTTPException:
    return HTTPException(
        status_code=status_code,
        detail={"code": code, "message": message},
    )


def get_current_auth(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> AuthContext:
    if credentials is None:
        raise api_error(401, "unauthorized", "Authentication is required")
    try:
        claims = decode_access_token(credentials.credentials)
        user_id = UUID(claims["sub"])
        family_id = UUID(claims["sid"])
        token_version = int(claims["ver"])
    except (InvalidTokenError, KeyError, TypeError, ValueError):
        raise api_error(401, "invalid_token", "Access token is invalid or expired")

    user = db.get(User, user_id)
    if (
        user is None
        or not user.is_active
        or user.token_version != token_version
        or not active_refresh_family(db, family_id)
    ):
        raise api_error(401, "invalid_session", "Session is no longer active")
    return AuthContext(user=user, family_id=family_id)


def require_workspace_permission(permission: Permission) -> Callable[..., WorkspaceAccess]:
    def dependency(
        workspace_id: UUID,
        current: AuthContext = Depends(get_current_auth),
        db: Session = Depends(get_db),
    ) -> WorkspaceAccess:
        row = db.execute(
            select(Workspace, WorkspaceMember)
            .join(WorkspaceMember, WorkspaceMember.workspace_id == Workspace.id)
            .where(
                Workspace.id == workspace_id,
                Workspace.archived_at.is_(None),
                WorkspaceMember.user_id == current.user.id,
            )
        ).first()
        if row is None:
            raise api_error(404, "workspace_not_found", "Workspace not found")
        workspace, membership = row
        if not has_permission(membership.role, permission):
            raise api_error(403, "permission_denied", "You do not have permission to do this")
        return WorkspaceAccess(workspace=workspace, membership=membership)

    return dependency
