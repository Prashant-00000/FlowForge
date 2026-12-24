# FlowForge

### Enterprise Workflow Automation & Distributed Task Processing Platform

![Python](https://img.shields.io/badge/Python-3.11+-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![React](https://img.shields.io/badge/React-20232A?logo=react&logoColor=61DAFB)
![TypeScript](https://img.shields.io/badge/TypeScript-3178C6?logo=typescript&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-4169E1?logo=postgresql&logoColor=white)
![Redis](https://img.shields.io/badge/Redis-DC382D?logo=redis&logoColor=white)
![Celery](https://img.shields.io/badge/Celery-37814A?logo=celery&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-2496ED?logo=docker&logoColor=white)
![Pytest](https://img.shields.io/badge/Testing-Pytest-blue?logo=pytest)
![License](https://img.shields.io/badge/License-MIT-green)

## Overview

FlowForge is a multi-tenant enterprise workflow automation platform designed to orchestrate, execute and monitor complex business processes through a visual workflow builder and distributed background task processing engine.

The platform enables organizations to automate repetitive operations, manage approval-based workflows, schedule recurring tasks and monitor execution performance through real-time dashboards.

FlowForge combines graph-based workflow orchestration, asynchronous task processing, transactional database operations, role-based authorization and fault-tolerant execution within a modular, maintainable architecture.

The core platform operates independently of external AI APIs and paid third-party services.

---

## Key Features

### Visual Workflow Automation

- Interactive drag-and-drop workflow builder using React Flow.
- Directed Acyclic Graph (DAG) based workflow representation.
- Cycle detection and topological sorting.
- Conditional branching and dependency resolution.
- Parallel task execution and synchronization.
- Immutable workflow versioning.
- Manual, scheduled and webhook-based triggers.
- Workflow validation before publication.

### Distributed Task Processing

- Asynchronous task execution using Celery and Redis.
- Concurrent background workers.
- Priority-based task queues.
- Automatic retries with exponential backoff and jitter.
- Idempotent task processing.
- Dead-letter handling.
- Task timeout and cancellation management.
- Worker failure detection and recovery.
- Transactional outbox-based task dispatch.
- Reconciliation of interrupted executions.

### Authentication & Multi-Tenancy

- JWT-based authentication.
- Argon2id password hashing.
- Refresh token rotation and revocation.
- Multi-tenant workspace management.
- Role-based access control.
- Workspace invitations and membership management.
- Tenant-level resource isolation.
- Authentication rate limiting.
- Security audit logging.

### Scheduling & Human Approvals

- Cron-based recurring workflow execution.
- One-time scheduled tasks.
- Timezone-aware scheduling.
- Duplicate execution prevention.
- Human-in-the-loop approval workflows.
- Approval deadlines and rejection handling.
- Asynchronous workflow pause and resume.

### Real-Time Monitoring

- WebSocket-based execution updates.
- Interactive workflow execution visualization.
- Individual task status tracking.
- Execution timelines and retry histories.
- Real-time notifications.
- Failure investigation and recovery interface.

### Analytics & Reporting

- Workflow execution success and failure rates.
- Average, median and P95 execution duration.
- Task retry rates.
- Queue waiting times.
- Worker throughput.
- Failure distribution analysis.
- Approval turnaround times.
- Date-range and workflow-level filtering.
- CSV report exports.

### DevOps & Observability

- Containerized application architecture.
- Docker Compose orchestration.
- Nginx reverse proxy.
- GitHub Actions CI/CD pipelines.
- Prometheus metrics collection.
- Grafana monitoring dashboards.
- Structured JSON logging.
- Correlation IDs and execution tracing.
- Liveness and readiness health checks.

---

## System Architecture

FlowForge follows a modular monolith architecture with independently running background workers. This approach provides clear separation of concerns while avoiding unnecessary microservice complexity.

    ┌─────────────────────────────────────────────┐
    │                 React Frontend              │
    │    Workflow Builder · Dashboard · Admin     │
    └──────────────────────┬──────────────────────┘
                           │ HTTPS / WebSocket
    ┌──────────────────────▼──────────────────────┐
    │                Nginx Reverse Proxy          │
    └──────────────────────┬──────────────────────┘
                           │
    ┌──────────────────────▼──────────────────────┐
    │                  FastAPI Backend            │
    │                                             │
    │  Authentication      Workspace Management   │
    │  Workflow Engine     Execution Management   │
    │  Scheduling          Analytics & Audit      │
    └───────────┬──────────────────┬──────────────┘
                │                  │
    ┌───────────▼─────────┐  ┌─────▼───────────────┐
    │     PostgreSQL      │  │        Redis       │
    │                     │  │                    │
    │ Persistent Storage  │  │ Message Broker     │
    │ Execution State     │  │ Cache              │
    │ Audit Records       │  │ Event Distribution │
    │ Transactional Outbox│  │ Rate Limiting      │
    └─────────────────────┘  └─────────┬──────────┘
                                       │
                           ┌───────────▼──────────┐
                           │   Celery Worker Pool │
                           │                      │
                           │ Concurrent Execution │
                           │ Retries & Recovery   │
                           │ Background Tasks     │
                           └──────────────────────┘

    ┌─────────────────────────────────────────────┐
    │       Prometheus · Grafana · Logging        │
    └─────────────────────────────────────────────┘

### Architectural Principles

- PostgreSQL acts as the authoritative source of workflow execution state.
- Redis provides asynchronous messaging, caching and event distribution.
- Celery workers execute tasks independently of HTTP request lifecycles.
- Published workflow definitions are immutable.
- Task processing accounts for at-least-once message delivery.
- Authorization is enforced at the backend service layer.
- Execution failures are persisted and recoverable.
- External side effects are not assumed to provide exactly-once guarantees.

---

## Technology Stack

| Layer | Technologies |
|---|---|
| Programming Languages | Python, TypeScript, SQL |
| Backend | FastAPI, SQLAlchemy, Pydantic |
| Frontend | React, Vite, Tailwind CSS, shadcn/ui |
| Workflow Visualization | React Flow |
| Database | PostgreSQL |
| Database Migrations | Alembic |
| Message Broker | Redis |
| Background Processing | Celery, Celery Beat |
| Authentication | JWT, Argon2id |
| Real-Time Communication | WebSockets |
| Data Visualization | Recharts |
| API Documentation | OpenAPI, Swagger UI |
| Backend Testing | Pytest, HTTPX |
| Frontend Testing | Vitest, React Testing Library |
| End-to-End Testing | Playwright |
| Load Testing | Locust |
| Containerization | Docker, Docker Compose |
| Reverse Proxy | Nginx |
| CI/CD | GitHub Actions |
| Monitoring | Prometheus, Grafana |
| Code Quality | Ruff, Mypy, ESLint |

---

## Workflow Execution Engine

The workflow engine represents business processes as Directed Acyclic Graphs.

Each node represents an executable operation, trigger or control-flow decision. Edges define dependencies between nodes.

### Execution Lifecycle

1. A workflow execution is triggered.
2. The published workflow definition is loaded.
3. The graph structure and node configuration are validated.
4. Dependencies are resolved using topological ordering.
5. Ready tasks are persisted and dispatched to background workers.
6. Independent tasks execute concurrently.
7. Task results are persisted in PostgreSQL.
8. Downstream dependencies are evaluated.
9. Failed tasks are retried according to their configured retry policy.
10. Execution continues until all applicable tasks reach terminal states.
11. The final workflow outcome is recorded and reflected in the dashboard.

### Graph Algorithms

| Algorithm | Purpose | Complexity |
|---|---|---|
| Adjacency List | Graph representation | O(V + E) space |
| Depth-First Search | Reachability analysis | O(V + E) |
| Cycle Detection | Reject cyclic workflows | O(V + E) |
| Kahn's Algorithm | Topological ordering | O(V + E) |
| Dependency Tracking | Identify executable tasks | O(V + E) total graph processing |

V represents the number of nodes and E represents the number of edges.

### Example Workflow

    Manual Trigger
          │
          ▼
    Validate Input
          │
          ▼
    Conditional Check
       ┌──┴──┐
       │     │
       ▼     ▼
    Approve  Reject
       │     │
       ▼     ▼
    Process  Notify
       │
       ▼
    Complete

---

## Supported Workflow Nodes

| Category | Node Types |
|---|---|
| Triggers | Manual, Scheduled, Webhook |
| Actions | HTTP Request, Data Transformation, JSON Extraction |
| Operations | Mathematical Operation, Delay, Record Creation |
| Control Flow | Conditional Branch, Parallel Execution, Join |
| Human Interaction | Approval, Notification |
| Termination | End Workflow |

Workflow nodes use validated configurations rather than unrestricted arbitrary code execution.

---

## Reliability & Fault Tolerance

FlowForge addresses common distributed system failure scenarios through explicit execution state management.

| Failure Scenario | Handling Strategy |
|---|---|
| Temporary task failure | Automatic retry with exponential backoff |
| Permanent task failure | Failed-task persistence and dead-letter handling |
| Duplicate message delivery | Idempotency keys and atomic state transitions |
| Worker interruption | Reconciliation and task recovery |
| Database transaction failure | Transaction rollback |
| Invalid workflow | Graph validation before publication |
| Duplicate scheduled execution | Unique execution identifiers and locking |
| Human approval delay | Persisted waiting state |
| WebSocket disconnection | Reconnection and REST API fallback |
| Dispatch inconsistency | Transactional outbox and reconciliation |

### Task Execution States

    PENDING
       │
       ▼
     READY
       │
       ▼
     QUEUED
       │
       ▼
     RUNNING ──────► SUCCEEDED
       │
       ▼
     RETRYING
       │
       ├───────────► QUEUED
       │
       └───────────► FAILED

Additional terminal states include SKIPPED and CANCELLED.

---

## Role-Based Access Control

FlowForge supports five workspace roles with distinct permissions.

| Permission | Owner | Admin | Editor | Operator | Viewer |
|---|---|---|---|---|---|
| Manage Workspace | Yes | Yes | No | No | No |
| Manage Members | Yes | Yes | No | No | No |
| Create Workflows | Yes | Yes | Yes | No | No |
| Edit Workflows | Yes | Yes | Yes | No | No |
| Publish Workflows | Yes | Yes | Yes | No | No |
| Execute Workflows | Yes | Yes | Yes | Yes | No |
| Retry Failed Tasks | Yes | Yes | Yes | Yes | No |
| View Executions | Yes | Yes | Yes | Yes | Yes |
| View Analytics | Yes | Yes | Yes | Yes | Yes |
| View Audit Logs | Yes | Yes | No | No | No |

All permissions are enforced through backend authorization checks. Frontend visibility is not treated as a security boundary.

---

## Database Design

The platform uses a relational PostgreSQL schema with normalized entities, foreign key constraints, transactional updates and composite indexes.

### Core Entities

- Users
- Refresh Tokens
- Workspaces
- Workspace Members
- Workspace Invitations
- Workflows
- Workflow Versions
- Workflow Executions
- Task Executions
- Task Attempts
- Workflow Schedules
- Approval Requests
- Notifications
- Audit Logs
- Webhook Triggers
- Idempotency Records
- Outbox Events

### Database Engineering

- UUID-based resource identifiers.
- Foreign key integrity.
- Unique and check constraints.
- Transactional state transitions.
- Row-level locking for concurrent operations.
- Composite indexes for frequently accessed queries.
- Alembic-managed schema migrations.
- SQL aggregation and window functions.
- Connection pooling.
- UTC timestamp storage.

---

## Application Pages

| Page | Description |
|---|---|
| Overview | Workspace-level operational metrics |
| Workflow Builder | Visual drag-and-drop workflow creation |
| Workflows | Workflow management and versioning |
| Executions | Workflow execution history |
| Execution Details | Node-level status, timeline and outputs |
| Failed Tasks | Failure investigation and retry management |
| Schedules | Recurring and one-time automation |
| Approvals | Human approval inbox |
| Analytics | Execution performance and reliability metrics |
| Team Management | Workspace members and permissions |
| Audit Logs | Security and operational activity |
| Notifications | Workflow and approval notifications |
| Settings | Workspace and user configuration |

---

## Project Structure

    flowforge/
    ├── backend/
    │   ├── app/
    │   │   ├── api/
    │   │   ├── core/
    │   │   ├── models/
    │   │   ├── schemas/
    │   │   ├── repositories/
    │   │   ├── services/
    │   │   ├── engine/
    │   │   ├── workers/
    │   │   ├── security/
    │   │   ├── analytics/
    │   │   └── observability/
    │   ├── alembic/
    │   ├── tests/
    │   ├── Dockerfile
    │   └── pyproject.toml
    │
    ├── frontend/
    │   ├── src/
    │   │   ├── components/
    │   │   ├── pages/
    │   │   ├── features/
    │   │   ├── hooks/
    │   │   ├── services/
    │   │   ├── types/
    │   │   └── utils/
    │   ├── tests/
    │   ├── Dockerfile
    │   └── package.json
    │
    ├── infrastructure/
    │   ├── nginx/
    │   ├── prometheus/
    │   └── grafana/
    │
    ├── load-tests/
    ├── scripts/
    ├── docs/
    ├── .github/
    │   └── workflows/
    ├── docker-compose.yml
    ├── .env.example
    ├── .gitignore
    ├── Makefile
    ├── LICENSE
    └── README.md

---

## Getting Started

### Prerequisites

- Git
- Docker
- Docker Compose
- Python 3.11+ for local backend development
- Node.js 20+ for local frontend development

### 1. Clone the Repository

```bash
git clone https://github.com/Prashant-00000/flowforge-workflow-engine.git
cd flowforge-workflow-engine
```

### 2. Configure Environment Variables

Linux/macOS:

```bash
cp .env.example .env
```

Windows PowerShell:

```powershell
Copy-Item .env.example .env
```

Configure the required database credentials, authentication secrets and application settings before starting the application.

Never commit the `.env` file to version control.

### 3. Start the Application

```bash
docker compose up --build -d
```

### 4. Verify Service Status

```bash
docker compose ps
```

### 5. Run Database Migrations

```bash
docker compose exec backend alembic upgrade head
```

### 6. Access FlowForge

| Service | URL |
|---|---|
| Web Application | http://localhost:8080 |
| Swagger API Documentation | http://localhost:8080/api/docs |

Additional monitoring services can be accessed through their configured local endpoints when enabled.

### View Application Logs

```bash
docker compose logs -f
```

### Stop the Application

```bash
docker compose down
```

---

## API Reference

The backend exposes versioned REST APIs with OpenAPI documentation.

### Authentication

| Method | Endpoint | Description |
|---|---|---|
| POST | /api/v1/auth/register | Register a user |
| POST | /api/v1/auth/login | Authenticate a user |
| POST | /api/v1/auth/refresh | Rotate refresh token |
| POST | /api/v1/auth/logout | Revoke session |
| GET | /api/v1/auth/me | Retrieve user profile |

### Workspaces

| Method | Endpoint | Description |
|---|---|---|
| POST | /api/v1/workspaces | Create workspace |
| GET | /api/v1/workspaces | List accessible workspaces |
| GET | /api/v1/workspaces/:id | Retrieve workspace |
| PATCH | /api/v1/workspaces/:id | Update workspace |
| DELETE | /api/v1/workspaces/:id | Archive workspace |

### Workflow Management

| Method | Endpoint | Description |
|---|---|---|
| POST | /api/v1/workflows | Create workflow |
| GET | /api/v1/workflows | List workflows |
| GET | /api/v1/workflows/:id | Retrieve workflow |
| PATCH | /api/v1/workflows/:id | Update workflow |
| POST | /api/v1/workflows/:id/validate | Validate workflow |
| POST | /api/v1/workflows/:id/publish | Publish workflow version |
| POST | /api/v1/workflows/:id/execute | Trigger execution |

### Execution Management

| Method | Endpoint | Description |
|---|---|---|
| GET | /api/v1/executions | List executions |
| GET | /api/v1/executions/:id | Retrieve execution details |
| POST | /api/v1/executions/:id/cancel | Cancel execution |
| POST | /api/v1/tasks/:id/retry | Retry failed task |

Refer to the generated Swagger documentation for the complete API contract, authentication requirements and request schemas.

---

## Testing Strategy

FlowForge uses a layered testing strategy covering business logic, infrastructure integration, security and user-facing functionality.

| Test Category | Framework | Coverage Area |
|---|---|---|
| Unit Testing | Pytest | Graph algorithms, state machines, permissions |
| Integration Testing | Pytest, HTTPX | APIs, PostgreSQL, Redis, Celery |
| Security Testing | Pytest | Authentication, RBAC, tenant isolation |
| Reliability Testing | Pytest | Retries, concurrency, duplicate delivery |
| Frontend Testing | Vitest | Components and application logic |
| End-to-End Testing | Playwright | Complete user workflows |
| Load Testing | Locust | Latency, throughput and concurrency |

### Backend Tests

```bash
cd backend
pytest -v
```

### Backend Coverage

```bash
pytest --cov=app --cov-report=term-missing
```

### Frontend Tests

```bash
cd frontend
npm install
npm run test
```

### End-to-End Tests

```bash
npx playwright test
```

### Frontend Production Build

```bash
npm run build
```

### Verification Results

| Metric | Verified Result |
|---|---|
| Backend unit tests | Pending final report |
| Backend integration tests | Pending final report |
| Frontend tests | Pending final report |
| Playwright E2E tests | Pending final report |
| Backend code coverage | Pending measurement |
| CI pipeline | Pending verification |

Actual test reports and verification evidence should be maintained in `docs/TESTING.md`.

---

## Performance & Scalability

The architecture supports horizontal scaling of stateless API instances and background workers.

Performance-oriented design decisions include:

- Asynchronous background processing.
- Concurrent execution of independent workflow nodes.
- Database connection pooling.
- Indexed database queries.
- Redis-based caching.
- Pagination and bounded payload sizes.
- Configurable worker concurrency.
- Separation of API requests from long-running tasks.

### Benchmark Metrics

| Metric | Result |
|---|---|
| API P50 latency | Pending benchmark |
| API P95 latency | Pending benchmark |
| API P99 latency | Pending benchmark |
| Requests per second | Pending benchmark |
| Concurrent users | Pending benchmark |
| Workflow throughput | Pending benchmark |
| Error rate | Pending benchmark |

Benchmark results should include the test environment, workload, concurrency configuration and hardware specifications.

---

## Security

FlowForge incorporates security controls across authentication, authorization, API communication and workflow execution.

- Argon2id password hashing.
- Short-lived JWT access tokens.
- Refresh token rotation and revocation.
- Backend-enforced role-based authorization.
- Multi-tenant resource isolation.
- Parameterized database queries.
- Authentication rate limiting.
- Request schema validation.
- Sensitive data redaction.
- Webhook signature verification.
- Webhook replay protection.
- SSRF protection for HTTP workflow actions.
- Secure environment-based configuration.
- Restricted database and Redis network exposure.
- Audit logging for security-sensitive operations.

The application is designed with production-oriented security practices but should undergo an independent security review before handling sensitive enterprise workloads.

---

## Monitoring & Observability

FlowForge exposes operational metrics for application and infrastructure monitoring.

### Application Metrics

- HTTP request count.
- HTTP request latency.
- HTTP error rate.
- Active workflow executions.
- Successful and failed executions.
- Task retry count.
- Queue processing latency.
- Worker activity.
- Approval processing duration.

### Logging

Structured logs include request identifiers, workflow execution identifiers and task execution identifiers to support debugging and incident investigation.

Prometheus collects operational metrics, while Grafana provides visualization dashboards.

---

## CI/CD Pipeline

GitHub Actions automates repository quality checks and build verification.

The pipeline includes:

- Backend linting.
- Python type checking.
- Backend unit tests.
- PostgreSQL and Redis integration tests.
- Frontend linting.
- TypeScript type checking.
- Frontend component tests.
- Production frontend build.
- Playwright end-to-end tests.
- Dependency vulnerability scanning.
- Docker image builds.

Required checks must pass before changes are considered ready for integration.

---

## Example Use Cases

### Employee Onboarding

Automate employee information validation, manager approval, onboarding record creation and notifications.

### Order Processing

Process incoming order webhooks, validate order details, route high-value orders for approval and update order records.

### Scheduled Data Reporting

Execute recurring workflows that retrieve data, transform records, generate reports and notify relevant team members.

### Parallel Data Processing

Distribute independent processing tasks across multiple workers and aggregate their results after completion.

### Failure Recovery

Automatically retry temporarily failed tasks, preserve failure history and support manual investigation of permanent failures.

---

## Computer Science & Engineering Concepts

| Concept | Practical Implementation |
|---|---|
| Data Structures | Adjacency lists, queues, hash maps |
| Graph Algorithms | DAG validation, DFS, topological sorting |
| Object-Oriented Programming | Services, repositories, execution handlers |
| Operating Systems | Concurrent workers and process management |
| Concurrency | Independent task execution and synchronization |
| Database Management | Normalization, indexing, transactions |
| Distributed Systems | Message delivery, retries, idempotency |
| Computer Networks | HTTP, WebSockets, reverse proxies |
| Software Architecture | Modular monolith, dependency injection |
| Design Patterns | Repository, Strategy, State, Transactional Outbox |
| Cybersecurity | Authentication, authorization, tenant isolation |
| Software Testing | Unit, integration, security and E2E testing |
| DevOps | Containerization, CI/CD and observability |
| Data Analytics | SQL aggregations and operational metrics |

---

## Documentation

Detailed technical documentation is available in the `docs/` directory.

| Document | Description |
|---|---|
| ARCHITECTURE.md | System architecture and component interactions |
| DATABASE_DESIGN.md | Database schema and indexing strategy |
| WORKFLOW_ENGINE.md | Graph algorithms and execution lifecycle |
| API_REFERENCE.md | REST API contracts |
| SECURITY.md | Security model and limitations |
| TESTING.md | Testing strategy and verified results |
| DEPLOYMENT.md | Infrastructure and deployment instructions |
| PERFORMANCE.md | Performance benchmarks |
| DECISIONS.md | Architectural decisions and tradeoffs |
| PROJECT_STATUS.md | Implementation and verification status |

---

## Design Tradeoffs

### Modular Monolith vs. Microservices

A modular monolith was selected to reduce operational complexity while maintaining clear boundaries between authentication, workflow orchestration, analytics and execution management.

### PostgreSQL vs. Redis for Execution State

PostgreSQL provides durable transactional storage for execution records. Redis is used for messaging, caching and real-time coordination rather than as the authoritative execution database.

### Asynchronous vs. Synchronous Execution

Long-running workflow tasks are delegated to background workers, preventing HTTP requests from blocking while business operations execute.

### At-Least-Once Delivery

The task processing architecture accounts for duplicate message delivery through idempotency and atomic state transitions. Exactly-once external side effects are not guaranteed.

---

## Known Limitations

- Workflow execution is restricted to directed acyclic graphs.
- Arbitrary user-provided code execution is intentionally unsupported.
- External HTTP operations depend on third-party service availability.
- Exactly-once execution of external side effects cannot be guaranteed.
- Multi-region deployment and disaster recovery require additional infrastructure.
- Production scalability depends on workload characteristics and deployment configuration.
- Enterprise compliance certifications are outside the current project scope.

---

## Future Enhancements

- Kubernetes deployment support.
- Advanced distributed tracing using OpenTelemetry.
- Workflow subgraphs and reusable components.
- Enterprise SSO integration.
- OAuth-based third-party integrations.
- Advanced secrets management.
- Distributed rate limiting improvements.
- Workflow execution replay.
- Multi-region deployment.
- Optional AI-assisted workflow generation.

---

## Author

**Prashant J**

Computer Science and Engineering

Interested in Software Engineering, Backend Development, Distributed Systems and Applied Artificial Intelligence.

GitHub: [Prashant-00000](https://github.com/Prashant-00000)

---

## License

This project is intended to be released under the MIT License. Refer to the LICENSE file for the applicable terms.

---

**FlowForge — Build workflows. Automate operations. Engineer reliability.**
