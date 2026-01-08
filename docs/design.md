# Forge CI Orchestration Platform Design

## Goals
- Durable, auditable job state with at-least-once execution.
- Fast feedback for developers (queue p95 < 30s, typical jobs < 5m).
- Clear retries, cancellations, and failure classification.
- Observable system (structured logs, metrics, alerting).
- Local-first with a path to Kubernetes.

## Non-goals (v1)
- Multi-region deployment
- Cross-repo dependency graphs
- Custom pipeline DSL/DAGs
- Artifact promotion across environments

## Assumptions
- 300 to 500 jobs/day average, 2,000 jobs/day peak, 20 to 40 concurrent jobs.
- Jobs are single-step container commands.
- Docker runtime is acceptable initially; runtime abstraction is preserved.
- Single-tenant, trusted internal use.

## Architecture Summary
- Orchestrator: API, scheduling, lifecycle, retries, GitHub integration.
- Workers: execute container jobs, heartbeats, log/artifact upload.
- Sweeper: reconciles expired leases, enforces TTL.
- Postgres: single source of truth for jobs/runs/attempts.
- Object storage: logs and artifacts (local FS/MinIO dev, S3-compatible prod).

See `docs/architecture.mmd` and `docs/lifecycle.mmd`.

## Core Concepts
- Job: logical unit keyed by `(repo, commit_sha, job_type)`.
- Run: an execution instance for a job; queued, running, or terminal.
- Attempt: a leased execution of a run by a worker.

### State Semantics
- Invariant: a run is running iff it has an attempt with status `running`.
- `leased` is transient and excluded from execution time metrics.
- Queue time = `queued_at` to `attempt.started_at`.
- Execution time = `attempt.started_at` to `attempt.finished_at`.

### Retry Classification
- Auto-retryable: lease expired, worker crash, heartbeat missed, infra timeout.
- Terminal by default: non-zero exit code, user test failure.

## Idempotency
- Optional client idempotency key.
- Dedupe on `(repo, commit_sha, job_type)` under advisory lock.
- `force=true` allows bypassing dedupe for a fresh run.

## Scheduling and Leasing
- Scheduler picks oldest runnable run with `SELECT ... FOR UPDATE SKIP LOCKED`.
- Lease TTL (e.g., 30s), heartbeat every ~10s.
- Lease expiry creates a `lost` attempt; run is requeued if retry budget remains.
- Late attempt completion does not override run state.

## Data Model
See `docs/schema.sql` for the canonical schema.

## State Transitions
Run status
- Allowed: queued -> running -> (succeeded|failed|canceled)
- Allowed: queued -> canceled
- Allowed: running -> queued (infra loss + retries remain)
- Allowed: terminal -> queued (manual retry only)
- Illegal: succeeded -> failed, failed -> succeeded, canceled -> succeeded without retry

Attempt status
- Allowed: leased -> running -> (succeeded|failed|canceled)
- Allowed: leased -> canceled
- Allowed: leased|running -> lost
- Illegal: transitions out of terminal states

## Reliability Guarantees
- RPO < 30s via durable state persisted before execution.
- RTO < 2 minutes via stateless orchestrator and recoverable leases.
- At-least-once execution; effective-once via idempotent jobs and attempt history.

## Observability
- JSON logs with job/run/attempt IDs.
- Metrics: queue depth, lease expiries, attempt duration, failure rate.
- Alerts: failure spike, backlog growth, worker heartbeat gaps.

## Scalability Limits (v1)
- Single Postgres instance; scaling relies on index hygiene and connection pooling.
- FIFO scheduling without priorities or per-repo caps.

## Security (v1)
- Single-tenant; authz/authn deferred.
- Schema and API designs keep room for org/user scoping.

## Future Extensions
- Per-repo concurrency caps and priorities
- Multi-step pipelines
- Remote cache and artifact promotion
- Multi-region active/active
