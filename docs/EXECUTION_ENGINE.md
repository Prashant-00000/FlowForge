# Phase 4 execution engine

## Boundaries and adapter

`backend/app/engine/dag_executor.py` owns persisted-version loading, preflight,
dependency scheduling, data propagation, node result handling and terminal
state decisions. State transitions are defined in
`execution_state.py`; SQLAlchemy writes and event/audit creation are in
`execution_persistence.py`; node handlers are in `node_executors.py`; HTTP
requests are isolated behind `safe_http.py`. API and permission checks live in
`api/executions.py`.

The Phase 4 `LocalExecutionAdapter` uses a bounded in-process thread pool with
four workers and capacity for at most 32 queued/running executions per API
process. The API commits a `pending` execution and returns promptly; node state,
outputs and events are then written to PostgreSQL. This adapter is not a
durable queue: process shutdown or restart can interrupt a run, and active
external HTTP calls can continue until timeout. A watchdog checks every 30
seconds and marks pending/running rows older than five minutes failed with an
interruption event. This is stale-run cleanup, not crash recovery or resumption.
Phase 5 may replace the adapter with Celery without replacing the scheduler or
node executor interfaces. Celery workers and Beat do not execute workflows in
Phase 4.

## Scheduling and join behavior

The published graph is validated before a request is accepted. The scheduler
constructs outgoing/incoming adjacency lists and remaining-parent counts in
`O(V + E)`. Manual trigger nodes seed a ready queue. When a node completes, its
outgoing edge states are recorded and each target's dependency count is
decremented once. A target becomes ready when all parents are terminal and at
least one incoming edge is active; otherwise it is marked `skipped`, and its
inactive state is propagated downstream. Independent ready nodes execute in a
batch of at most four.

For a conditional node, only the edge whose source handle (or label) matches
`true` or `false` is active. A parallel node activates all configured
`branch_N` edges. A matching Join waits until all incoming branch paths are
terminal, including skipped paths, then receives a mapping from completed
parent node IDs to their outputs. Inactive branches do not cause a join to wait
indefinitely. A failed node fails the workflow and marks remaining nonterminal
nodes skipped. A graph left with unresolved dependencies fails as a
`dependency_failure`.

Each node is started at most once per execution. There are no automatic retry
attempts in this phase; `attempt_number` is persisted as `1` to leave room for
the Phase 5 retry interface. `End` passes through its current input. One
successful End produces its output as the workflow result; multiple successful
End nodes produce an object keyed by End node ID.

## State machine and persistence

Workflow states are `pending`, `running`, `paused`, `succeeded`, `failed` and
`cancelled`. Node states are `pending`, `ready`, `running`, `succeeded`,
`failed`, `skipped` and `cancelled`. `execution_state.py` defines the allowed
transitions; terminal workflow and node states cannot transition again.
Transition helpers write the status change and corresponding event in the same
database transaction.

`20261224_0003_execution_records` creates:

- `workflow_executions`: immutable published-version reference, input/output,
  idempotency key and request fingerprint, status, error, cancellation actor
  and timestamps.
- `node_executions`: node input/output, attempt number, state, error and
  duration.
- `execution_events`: execution/node lifecycle events, workspace-scoped and
  ordered by creation time.
- `execution_artifacts`: final JSON output artifact.

Execution creation, start, node readiness/start/completion/failure/skip,
cancellation request, and workflow completion/failure/cancellation produce
events. Execution lifecycle changes are also written to the existing audit log.
Sensitive keys are redacted in API output; secrets and credentials are not
included in event messages or structured execution logs.

## Node handlers and limits

| Node type | Phase 4 behavior |
|---|---|
| `manual_trigger` | Provides the validated JSON input to the graph. |
| `http_request` | Supports GET, POST, PUT, PATCH and DELETE; bounded timeout (1-120 seconds), JSON request/response handling and 1 MiB response limit. |
| `transform` | Safe map, set, rename, remove and merge operations; no `eval` or user code. |
| `extract_json` | Reads nested object keys and array indices through a restricted JSON path. |
| `math` | Addition, subtraction, multiplication, division, modulo, average, min/max and comparisons; rejects non-finite values and runtime division by zero. |
| `condition` | Typed equality, inequality, containment, ordered comparisons and existence checks; activates `true` or `false`. |
| `parallel` | Activates all declared branches; independent ready nodes use bounded concurrency. |
| `join` | Waits for terminal branch dependencies and collects active parent outputs. |
| `end` | Passes through input as the workflow result. |
| `delay` | Supports only delays up to one second. Longer delays need durable scheduling and are rejected. |
| Scheduled/webhook trigger, notification, database operation, approval | Rejected during execution preflight. No external notifications, SQL or simulated approval success occurs. |

References are values, not expressions:

- `input.customer_id` reads workflow input.
- `nodes.fetch_customer.output` reads the complete output of an upstream node.
- `nodes.fetch_customer.output.records[0].id` reads a nested field/array item.
- `variables.threshold` reads a declared workflow variable.
- `$.field` reads the current node input.

References to missing variables, unknown node IDs or non-ancestor node outputs
are rejected before an execution is queued. Missing runtime fields fail the
node as `invalid_input`. Execution input is limited to 256 KiB, node input and
each node output to 1 MiB, aggregate output context and final workflow output
to 10 MiB, and nested data/reference resolution to 32 levels. Workflow graph
limits remain 500 nodes, 1,500 edges and 1 MiB.

### HTTP destination restrictions

The HTTP transport resolves each hostname, rejects the request if any resolved
address is not globally routable, and connects to a pinned resolved IP while
preserving the original Host header and TLS SNI name. Environment proxies are
disabled. Every redirect is manually revalidated and re-resolved, blocking
loopback, private, link-local and metadata destinations, including redirects.
Only non-sensitive request headers from a fixed allowlist are accepted;
authorization/cookie headers and plaintext credentials are not allowed.
Credentials referenced by `credential_ref` are not resolved in Phase 4. These
controls are covered by deterministic mocked transport tests; they are not a
substitute for deployment egress controls or an external penetration test.

## API and user interface

Workflow-scoped execution endpoints and permissions are listed in
[WORKFLOW_API.md](./WORKFLOW_API.md). They only select published versions and
reject archived workflows. Start requests accept an optional idempotency key;
identical retries return the existing record, while a changed request under
the same key returns `409`.

The frontend Run control submits a JSON object and navigates to a details view.
The execution dashboard and detail page use the real API, display graph/node
states, outputs and event history, poll while a run is nonterminal and expose
cancellation only to Owner, Administrator and Operator roles. Polling is used
in Phase 4; WebSockets are deferred to Phase 5.

## Failure categories and deferred behavior

Runs record `invalid_configuration`, `invalid_input`, `dependency_failure`,
`http_request_failure`, `timeout`, `data_transformation_failure`,
`unsupported_node_type`, `internal_execution_error` or cancellation as
applicable. Failure messages are sanitized and do not expose request headers,
credentials, stack traces or raw response bodies.

Automatic retries, durable scheduling, dead-letter handling, crash-safe task
recovery, human approval/resumption, Celery distribution, transactional outbox
and WebSocket monitoring are not implemented. Cancellation is cooperative:
the adapter checks before dispatch and between node batches, while an already
running external request can continue until its timeout.

## Verification coverage

Backend tests include direct reference/handler/state/SSRF tests and PostgreSQL
integration flows for linear output propagation, idempotency, conditional
branch skipping, parallel joins, runtime failure propagation, event
persistence, RBAC and tenant isolation. Frontend tests cover execution
controls, input validation, status/polling behavior and node/error rendering;
the Playwright execution flow creates and publishes a workflow, runs it,
reloads the persisted execution and checks its output.
