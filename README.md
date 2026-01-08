# Forge CI Orchestration Platform

Forge is a production-oriented CI and build orchestration platform for local and single-cluster deployments. It provides a stateless orchestrator, horizontally scalable workers, durable job state, and clear developer-facing feedback.

## Status
Core components are implemented (orchestrator, sweeper, worker, CLI) with local dev workflows.

## Components
- Orchestrator: API, scheduling, lifecycle, retries, GitHub hooks, metrics.
- Worker: container execution, heartbeats, logs/artifacts, completion.
- Sweeper: lease reconciliation and TTL cleanup.
- CLI: developer interface for submit/inspect/cancel/retry.
- External systems: GitHub webhooks/status checks, object storage.

## Docs
- Architecture: `docs/architecture.mmd`
- Lifecycle diagram: `docs/lifecycle.mmd`
- Design doc: `docs/design.md`
- API surface: `docs/api.md`
- SQL schema: `docs/schema.sql`
- Failure modes: `docs/failure-modes.md`

## Non-goals (v1)
- Multi-region deployment
- Cross-repo dependency graphs
- Custom pipeline DSL / DAGs
- Artifact promotion across environments

## Quickstart (local)
1) Start dependencies:
```bash
docker compose up -d
```

2) Create a virtualenv and install deps:
```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[test]"
```

3) Set the database URL and run migrations:
```bash
export FORGE_DATABASE_URL="postgresql+asyncpg://forge:forge@127.0.0.1:5433/forge"
alembic upgrade head
```

4) Run tests:
```bash
make test
```

MinIO is available at `http://127.0.0.1:9001` (user/pass: `minio` / `minio123`).

## Architecture Overview
- Orchestrator: Stateless API that owns job/run/attempt lifecycle and leases.
- Worker: Polls for leases, runs containers, heartbeats, uploads logs/artifacts, completes attempts.
- Sweeper: Reaps expired leases and requeues infra failures with backoff.
- Postgres: Single source of truth for job/run/attempt state.
- MinIO: S3-compatible store for logs and artifacts.

## Worker Lifecycle
```mermaid
flowchart TD
  A[Acquire lease] --> B[Heartbeat phase=running]
  B --> C[Run container]
  C --> D[Periodic heartbeat]
  D --> E[Collect logs + artifacts]
  E --> F[Upload to MinIO]
  F --> G[Complete attempt]
```

## Local Demo
1) Start dependencies:
```bash
docker compose up -d
```

2) Start orchestrator:
```bash
export FORGE_DATABASE_URL="postgresql+asyncpg://forge:forge@127.0.0.1:5433/forge"
alembic upgrade head
python -m uvicorn forge.orchestrator.app:app --reload --port 8001
```

3) Start worker (in another terminal):
```bash
export FORGE_API_URL="http://127.0.0.1:8001"
python -m forge.worker.worker
```

4) Submit a job:
```bash
forge submit examples/job.yaml
```

5) Check status:
```bash
forge run <run_id>
forge logs <attempt_id>
```

## Example job.yaml
```yaml
job:
  repo: org/repo
  commit_sha: abc123
  ref: refs/heads/main
  pr_number: 42
  job_type: unit-tests

exec:
  image: ghcr.io/org/ci:latest
  command:
    - bash
    - -lc
    - make test
  env:
    CI: "true"
  workdir: /workspace
  timeout_seconds: 900
  artifact_paths:
    - coverage.xml

max_attempts: 3
idempotency_key: optional-string
```

## CLI Usage
```bash
forge submit job.yaml
forge runs <job_id>
forge run <run_id>
forge logs <attempt_id>
forge retry <run_id>
forge cancel <run_id>
```
