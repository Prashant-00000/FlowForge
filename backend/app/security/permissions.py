from enum import StrEnum

from app.schemas.workspace import Role


class Permission(StrEnum):
    WORKSPACE_READ = "workspace.read"
    WORKSPACE_UPDATE = "workspace.update"
    WORKSPACE_ARCHIVE = "workspace.archive"
    MEMBERS_READ = "members.read"
    MEMBERS_INVITE = "members.invite"
    MEMBERS_MANAGE = "members.manage"
    WORKFLOWS_READ = "workflows.read"
    WORKFLOWS_CREATE = "workflows.create"
    WORKFLOWS_EDIT = "workflows.edit"
    WORKFLOWS_PUBLISH = "workflows.publish"
    WORKFLOWS_ARCHIVE = "workflows.archive"
    WORKFLOWS_EXECUTE = "workflows.execute"


PERMISSION_MATRIX: dict[Role, frozenset[Permission]] = {
    Role.OWNER: frozenset(Permission),
    Role.ADMINISTRATOR: frozenset(
        {
            Permission.WORKSPACE_READ,
            Permission.WORKSPACE_UPDATE,
            Permission.MEMBERS_READ,
            Permission.MEMBERS_INVITE,
            Permission.MEMBERS_MANAGE,
            Permission.WORKFLOWS_READ,
            Permission.WORKFLOWS_CREATE,
            Permission.WORKFLOWS_EDIT,
            Permission.WORKFLOWS_PUBLISH,
            Permission.WORKFLOWS_ARCHIVE,
            Permission.WORKFLOWS_EXECUTE,
        }
    ),
    Role.EDITOR: frozenset(
        {
            Permission.WORKSPACE_READ,
            Permission.WORKFLOWS_READ,
            Permission.WORKFLOWS_CREATE,
            Permission.WORKFLOWS_EDIT,
        }
    ),
    Role.OPERATOR: frozenset(
        {
            Permission.WORKSPACE_READ,
            Permission.WORKFLOWS_READ,
            Permission.WORKFLOWS_EXECUTE,
        }
    ),
    Role.VIEWER: frozenset(
        {
            Permission.WORKSPACE_READ,
            Permission.MEMBERS_READ,
            Permission.WORKFLOWS_READ,
        }
    ),
}


def has_permission(role: str, permission: Permission) -> bool:
    try:
        return permission in PERMISSION_MATRIX[Role(role)]
    except ValueError:
        return False


def may_assign_role(actor_role: str, target_role: Role) -> bool:
    if actor_role == Role.OWNER:
        return True
    return actor_role == Role.ADMINISTRATOR and target_role in {
        Role.EDITOR,
        Role.OPERATOR,
        Role.VIEWER,
    }
