# Workflow API

Workflow endpoints are authenticated and scoped to a workspace. A user must be
a current member of `{workspace_id}` for every operation; non-member resource
lookups return the same `404` as a missing workflow. Role grants are documented
in [PERMISSIONS.md](./PERMISSIONS.md). All paths below are relative to
`/api/v1`.

| Method and path | Permission | Purpose |
|---|---|---|
| `POST /workspaces/{workspace_id}/workflows` | `workflows.create` | Create workflow metadata and an empty draft. Body: `name`, optional `description`. |
| `GET /workspaces/{workspace_id}/workflows` | `workflows.read` | List workflows. Supports `limit` (1-100), `offset`, `search`, and `status` (`draft`, `published`, `archived`). Archived workflows are excluded unless selected. |
| `GET /workspaces/{workspace_id}/workflows/node-types` | `workflows.read` | Retrieve the typed node catalog and configuration JSON Schemas. |
| `GET /workspaces/{workspace_id}/workflows/{workflow_id}` | `workflows.read` | Read metadata and the current draft summary/graph. |
| `PATCH /workspaces/{workspace_id}/workflows/{workflow_id}` | `workflows.edit` | Update metadata with `name`, `description`, and `expected_revision`. Stale revisions receive `409 revision_conflict`. |
| `PUT /workspaces/{workspace_id}/workflows/{workflow_id}/draft` | `workflows.edit` | Replace the editable draft graph (`nodes`, `edges`, `variables`) and pass `expected_revision`. Drafts may be incomplete, but payloads are size-limited and secrets are rejected. |
| `POST /workspaces/{workspace_id}/workflows/{workflow_id}/draft` | `workflows.edit` | Create a draft from the latest published version. Requires `expected_workflow_revision`; returns `409` if a draft already exists. |
| `POST /workspaces/{workspace_id}/workflows/{workflow_id}/duplicate` | `workflows.create` | Duplicate the current draft or latest published version. Optional body: `name`. |
| `POST /workspaces/{workspace_id}/workflows/validate` | `workflows.read` | Validate a graph definition that has not yet been saved. |
| `POST /workspaces/{workspace_id}/workflows/{workflow_id}/validate` | `workflows.read` | Validate the current draft, or latest published version when no draft exists. |
| `POST /workspaces/{workspace_id}/workflows/{workflow_id}/publish` | `workflows.publish` | Validate and publish the current draft with `expected_revision`. Invalid definitions return `422 workflow_invalid` and structured issues. |
| `GET /workspaces/{workspace_id}/workflows/{workflow_id}/versions` | `workflows.read` | List immutable published snapshots, newest first. |
| `GET /workspaces/{workspace_id}/workflows/{workflow_id}/versions/{version_number}` | `workflows.read` | Read a particular immutable published snapshot. |
| `POST /workspaces/{workspace_id}/workflows/{workflow_id}/versions/{version_number}/restore` | `workflows.edit` | Create a new draft copied from a published version. Requires `expected_revision`; refuses to overwrite an existing draft. |
| `DELETE /workspaces/{workspace_id}/workflows/{workflow_id}` | `workflows.archive` | Archive a workflow without deleting its history. |

Graph node IDs and edge IDs must be unique for publication. Node IDs use
letters, digits, underscores and hyphens; each node includes `type`, optional
`label`, `config` and `{x, y}` `position`. Edges include `source`, `target`,
and optional `sourceHandle`, `targetHandle` and `label`. Variable keys are
unique within a version.

Optimistic revisions are distinct: `workflow_revision` protects metadata and
workflow lifecycle changes, while a draft's `revision` protects graph saves
and publication. A successful graph save increments the draft revision.
Publishing converts the active draft row to a published snapshot; it never
rewrites a prior published row. Editing after publication requires creating a
new draft. A restore is refused while another draft exists rather than
discarding unsaved work.

Validation errors have `code`, `message`, and optional `node_id` or `edge_id`.
The registry returns JSON Schema for required fields and allowed values. It
does not perform HTTP requests, execute SQL, run arbitrary scripts, or run
workflow tasks. `credential_ref` is a placeholder for a future secret manager;
plaintext credentials are not accepted.

## Workflow execution

Execution endpoints are workspace- and workflow-scoped. The caller must be a
workspace member with the listed backend permission; inaccessible executions
return `404`.

| Method and path | Permission | Purpose |
|---|---|---|
| `POST /workspaces/{workspace_id}/workflows/{workflow_id}/executions` | `workflows.execute` | Queue execution of a published version. Body: optional `version_number`, required JSON-object `input`; optional `Idempotency-Key` header. Returns `202` with the execution summary, or `200` when the key identifies an identical prior request. Reusing a key for a different request returns `409 idempotency_conflict`. |
| `GET /workspaces/{workspace_id}/workflows/{workflow_id}/executions` | `workflows.read` | List workflow executions. Supports `search` (execution ID, status or trigger), `status`, `created_after`, `created_before`, `limit` (1-100), and `offset`. |
| `GET /workspaces/{workspace_id}/workflows/{workflow_id}/executions/{execution_id}` | `workflows.read` | Read execution summary and node attempts. |
| `GET /workspaces/{workspace_id}/workflows/{workflow_id}/executions/{execution_id}/nodes/{node_key}` | `workflows.read` | Read one node execution. |
| `GET /workspaces/{workspace_id}/workflows/{workflow_id}/executions/{execution_id}/events` | `workflows.read` | Read ordered execution events with `limit` (1-500) and `offset`. |
| `GET /workspaces/{workspace_id}/workflows/{workflow_id}/executions/{execution_id}/output` | `workflows.read` | Read terminal status and final output. |
| `POST /workspaces/{workspace_id}/workflows/{workflow_id}/executions/{execution_id}/cancel` | `workflows.execute` | Request cooperative cancellation; returns the current summary. A running external HTTP call can continue until its configured timeout. |

The adapter executes manual-triggered published versions only. Unsupported
node types and credential references are rejected before queueing. Supported
handlers, state transitions, reference syntax, payload limits and local
process-restart behavior are described in
[EXECUTION_ENGINE.md](./EXECUTION_ENGINE.md). Execution start is asynchronous
relative to the HTTP request but is not durable queueing: a process restart can
interrupt an in-memory task. The Phase 5 Celery adapter, durable retry
scheduling and transactional outbox are not implemented.
