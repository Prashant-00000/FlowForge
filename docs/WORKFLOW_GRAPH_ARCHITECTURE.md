# Workflow graph architecture

## Persisted definition

A workflow consists of a workspace-scoped metadata row and one or more
versioned graph snapshots. The active draft is mutable and revisioned.
Publication changes the draft to `published`; published versions are immutable
through the API. Subsequent editing creates a separate draft cloned from the
latest published graph. Restoring history also creates a new draft and does
not alter the source snapshot.

Each graph stores typed nodes with JSON configuration and canvas coordinates,
directed edges with optional source/target handles and labels, and typed
variables. Model and migration constraints enforce workspace ownership,
version numbering, one active draft, allowed lifecycle values and unique
variable keys.

## Node registry

`backend/app/engine/node_registry.py` owns the supported node types, Pydantic
configuration models and JSON Schema catalog. It contains:

- Triggers: `manual_trigger`, `scheduled_trigger`, `webhook_trigger`.
- Actions: `http_request`, `transform`, `extract_json`, `math`, `delay`,
  `notification`, `create_record`, `database_operation`.
- Control flow: `condition`, `parallel`, `join`, `approval`, `end`.

Registry validation checks required fields, literal values, bounded sizes,
URL credential embedding, schedule fields and credential-like input names.
Database nodes select a predefined operation and never execute submitted SQL.
Transformation and mathematical nodes are definitions only; no code or
expression interpreter is provided. Secret references are not resolved in
Phase 3.

## Graph validation

`backend/app/engine/validation.py` builds forward/reverse adjacency maps and
checks duplicate IDs/connections, missing references, self-loops, exactly one
supported trigger, configuration schemas, cycles, trigger reachability,
disconnected components and terminal paths. Kahn's algorithm computes a
topological order and detects cycles in `O(V + E)`; reachability and connected
component walks are also `O(V + E)`. Conditions require one `true` and one
`false` source handle. Parallel nodes require a unique handle per configured
branch and exactly one matching join; each branch must lead to that join.

Draft writes intentionally permit incomplete graphs so users can save work in
progress. Publishing runs the same validator and rejects invalid graphs with
structured issue codes and node/edge references. Request schemas cap a graph
at 500 nodes, 1,500 edges and 1 MiB, and node configuration at 16 KiB.

## Frontend editor

`frontend/src/pages/WorkflowEditorPage.tsx` loads the real node catalog and
saved graph APIs into React Flow. It supports palette insertion and drag/drop,
connections, node labels/configuration, positions, deletion/duplication,
undo/redo, validation issue highlighting, debounced draft saves, manual save,
publication and read-only version snapshots. The workflow list and history are
implemented in `WorkflowDashboardPage.tsx` and `WorkflowHistoryPage.tsx`.

Editor controls are hidden for roles without the corresponding permission;
the backend remains authoritative. Phase 4 adds a separate
`backend/app/engine/dag_executor.py` scheduler that reads immutable published
versions and persists runs without changing those definitions. It uses
dependency counters, active-edge tracking and a ready queue so execution
processes each graph edge as its source completes instead of rescanning the
entire graph. Independent ready nodes run in a bounded local batch.

Manual triggers, HTTP requests, declarative transforms, JSON extraction,
mathematical operations, conditions, parallel fan-out, joins, short delays
(at most one second) and End nodes have local handlers. Scheduled/webhook
triggers, notifications, database operations, approvals and longer delays are
rejected before execution; see [EXECUTION_ENGINE.md](./EXECUTION_ENGINE.md).
Execution records, node results and events are persisted in PostgreSQL, but
Phase 4 does not provide durable queueing, retry/resumption, Celery execution
or WebSocket events. The Celery task registry remains intentionally empty.
