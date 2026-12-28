# Workspace Permission Matrix

Roles are enforced by backend dependencies in `backend/app/security/permissions.py`.
Hidden or disabled frontend actions do not grant or deny access.

| Capability | Owner | Administrator | Editor | Operator | Viewer |
|---|---:|---:|---:|---:|---:|
| List own workspaces / read workspace details | Yes | Yes | Yes | Yes | Yes |
| Update workspace name | Yes | Yes | No | No | No |
| Archive workspace | Yes | No | No | No | No |
| Read workspace members | Yes | Yes | No | No | Yes |
| Invite Editor, Operator or Viewer | Yes | Yes | No | No | No |
| Invite Administrator | Yes | No | No | No | No |
| Change member role / remove member | Yes | Yes | No | No | No |
| Assign or change Owner role | Yes | No | No | No | No |
| List and read workflow definitions and published history | Yes | Yes | Yes | Yes | Yes |
| Create or duplicate workflows | Yes | Yes | Yes | No | No |
| Edit workflow metadata and drafts / restore a version as a draft | Yes | Yes | Yes | No | No |
| Publish workflow versions | Yes | Yes | No | No | No |
| Archive workflows | Yes | Yes | No | No | No |
| Start or cancel workflow executions | Yes | Yes | No | Yes | No |

Additional invariants:

- A workspace creator is inserted as its Owner in the same transaction.
- Administrators cannot grant Administrator/Owner or change/remove an Owner.
- An Owner cannot demote or remove the last Owner.
- Workspace IDs are resolved together with the caller's membership; a non-member
  receives the same 404 response as an unknown or archived workspace.
- Invitation acceptance requires an authenticated account with the invited email.
  Invitation tokens are one-use, expire after seven days, and only their hashes
  are stored. Invitations are sent using configured SMTP; local Compose routes
  mail to Mailpit at `http://localhost:8025`. The API does not return the raw
  token, and the invitation link uses a URL fragment so the token is not sent
  in request paths or referrer headers.
- Role changes and member removal lock the workspace row before checking owner
  count, serializing concurrent owner changes.

Workflow execution permission is limited to Owner, Administrator and Operator.
The backend verifies workspace membership and workflow ownership for each
execution request; the UI's Run and Cancel controls are not an authorization
boundary.
