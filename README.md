# FlowForge

FlowForge is a workflow automation portfolio project with PostgreSQL-backed
authentication, multi-tenant workspaces, workflow authoring, immutable
versions and a local DAG execution engine. The Phase 4 adapter executes
supported nodes in a bounded in-process thread pool; Celery-based distributed
execution is deferred to Phase 5.

## Technology

- FastAPI, SQLAlchemy, PostgreSQL, Redis and Celery
- React, TypeScript and Vite
- Docker Compose and Nginx

## Run locally

Requirements: Docker Desktop.

Copy `.env.example` to `.env` and set local secrets before starting. The
development defaults are not suitable for production. Production requires a
unique `JWT_SECRET`, a non-default PostgreSQL credential and explicit CORS
origins. PostgreSQL and Redis are intentionally not published to the host;
connect to PostgreSQL with `docker compose exec postgres psql ...`.

```powershell
docker compose up --build
```

Open `http://localhost:8080`. Register an account, create a workspace, manage
members from its Team page, and select **Manage workflows** to create and edit
workflow drafts. API documentation is available at
`http://localhost:8080/api/docs`.

## Phase 2 API

The API includes registration, login, refresh-token rotation, logout, current
user details, password change, workspace CRUD/archive, membership, invitation
acceptance, profile updates and role management under `/api/v1`. Refresh tokens
are stored as hashes and sent in an HttpOnly cookie. Invitations are single-use,
expire after seven days, and are delivered by configurable SMTP. The local
Compose stack sends mail to Mailpit; inspect messages at
`http://localhost:8025`. Invitation tokens are not returned in API responses;
the email link keeps the token in its URL fragment so it is not sent in HTTP
request paths or referrer headers.

Workflow drafts, node and edge definitions, variables and immutable published
versions are persisted in PostgreSQL. The editor supports categorized nodes,
configuration, connections, validation feedback, undo/redo, automatic/manual
saving, duplication, archival and version history. Published workflows can be
run with JSON input, monitored from the execution pages, and inspected for
per-node state, events and output. See the [API reference](./docs/WORKFLOW_API.md),
[graph architecture](./docs/WORKFLOW_GRAPH_ARCHITECTURE.md),
[execution engine](./docs/EXECUTION_ENGINE.md),
[database schema](./docs/DATABASE_SCHEMA.md) and
[permission matrix](./docs/PERMISSIONS.md).

Production deployments must configure `SMTP_HOST`, `SMTP_PORT`,
`SMTP_SECURITY` (`starttls` or `ssl`), sender identity, credentials when
required, an HTTPS `PUBLIC_APP_URL`, HTTPS `CORS_ORIGINS`, a unique
`JWT_SECRET`, and non-default database credentials. Production settings reject
the local Mailpit/no-TLS defaults.

GitHub Actions runs backend migration, Ruff, Mypy and PostgreSQL/Redis/Mailpit
tests; frontend lint, TypeScript build and Vitest; and Docker-backed Playwright
authentication, team-management, workflow-builder and execution flows.

## Current scope

Workflow authoring APIs are under
`/api/v1/workspaces/{workspace_id}/workflows`; execution APIs are nested under
the workflow resource. The local adapter executes manual-trigger workflows
using the supported handlers documented in `docs/EXECUTION_ENGINE.md`.
Scheduled/webhook triggers, notification/database/approval handlers,
durable delays, automatic retries, crash-safe resumption, Celery distribution
and WebSocket updates are not implemented. A process restart can interrupt
active local executions; the database watchdog records stale runs as failed.
The Celery task registry remains empty until Phase 5. Sample valid definitions
are in [docs/examples/workflows](./docs/examples/workflows).

For separate development processes:

```powershell
cd backend
py -3.11 -m pip install -e ".[dev]"
py -3.11 -m uvicorn app.main:app --reload

cd frontend
npm install
npm run dev
```

## Project layout

Backend API routes, schemas, models, security, services, workflow validation
and worker setup live under `backend/app`; the API persists identity and
workspace data in PostgreSQL. Authentication and workspace pages under
`frontend/src` use the real API.
