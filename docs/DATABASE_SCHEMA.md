# Database schema: workflows

The Phase 3 migration is `20261224_0002_workflow_management`, following the
Phase 2 identity/workspace migration `20261224_0001`. Phase 4 execution records
are introduced by `20261224_0003_execution_records`.

| Table | Purpose and important constraints |
|---|---|
| `workflows` | Workspace-owned metadata, creator, `draft`/`published`/`archived` status, optimistic `revision`, timestamps and workspace/status/update index. Workspace deletion cascades; deleted creators are set to `NULL`. |
| `workflow_versions` | Snapshot version number, mutable draft/published state, revision, creator/publisher, publication timestamp and unique `(workflow_id, version_number)`. A partial unique index permits at most one draft per workflow. |
| `workflow_nodes` | Version-owned node ID/type, JSON configuration, optional label and canvas coordinates. Indexed by version plus node key/type. |
| `workflow_edges` | Version-owned edge ID, source/target node keys, optional handles and label. Indexed by version plus source and target. |
| `workflow_variables` | Version-owned key, value type and JSON value. Unique `(version_id, variable_key)`. |
| `workflow_executions` | Workspace/workflow/published-version scoped input, output, status, idempotency fingerprint/key, cancellation metadata, errors and timestamps. Unique `(workspace_id, requested_by_id, idempotency_key)`; indexed for workspace/status and workflow history. |
| `node_executions` | Per-execution node state, attempt number, input/output, error and duration. Unique `(execution_id, node_key, attempt_number)`. |
| `execution_events` | Ordered execution and node lifecycle events, workspace-scoped for reads and indexed by execution/workspace plus creation time. |
| `execution_artifacts` | JSON output artifacts associated with an execution and workspace; unique artifact name per execution. |

All rows use UUID primary keys and UTC-aware timestamps. Node/edge keys are
deliberately not database-unique: draft graphs must be able to persist duplicate
IDs so the graph validator can report them to the editor. Duplicate IDs prevent
publication. Node and edge foreign references are validated against the
definition at publish time rather than with relational foreign keys because
they are keys inside a version-owned graph document.

The application prevents published snapshots from being edited through
workflow APIs. Version publishing, draft creation and restoration are
transactional; workflow row locking serializes version allocation and
publication, and revision compare-and-swap prevents stale draft overwrites.
Run `alembic upgrade head` to apply the schema and `alembic check` to detect
model/migration drift. The Phase 4 application writes execution status
transitions and their event rows in the same PostgreSQL transaction. The
in-process runner itself is not durable; migration/schema persistence does not
make queued work survive process restarts. See
[EXECUTION_ENGINE.md](./EXECUTION_ENGINE.md).
