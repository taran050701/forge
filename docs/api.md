# API Surface (v1)

Base URL: `/api/v1`

## Common Shapes
Job
```json
{
  "id": "job_123",
  "repo": "org/repo",
  "commit_sha": "abc123",
  "ref": "refs/heads/main",
  "pr_number": 42,
  "job_type": "unit-tests",
  "created_at": "2025-01-01T00:00:00Z",
  "latest_run_id": "run_456"
}
```

Run
```json
{
  "id": "run_456",
  "job_id": "job_123",
  "status": "queued",
  "queued_at": "2025-01-01T00:00:00Z",
  "started_at": null,
  "finished_at": null,
  "attempt_count": 0,
  "max_attempts": 3,
  "next_retry_at": "2025-01-01T00:00:00Z",
  "cancel_requested_at": null,
  "exec": {
    "image": "ghcr.io/org/ci:latest",
    "command": ["bash", "-lc", "make test"],
    "env": {"CI": "true"},
    "workdir": "/workspace",
    "timeout_seconds": 900,
    "artifact_paths": ["coverage.xml"]
  },
  "failure_reason": null
}
```

Attempt
```json
{
  "id": "att_789",
  "run_id": "run_456",
  "seq": 1,
  "status": "leased",
  "worker_id": "worker-1",
  "lease_expires_at": "2025-01-01T00:00:30Z",
  "last_heartbeat_at": "2025-01-01T00:00:00Z",
  "started_at": null,
  "finished_at": null,
  "exit_code": null,
  "failure_reason": null,
  "log_uri": null,
  "artifact_uri": null
}
```

## Endpoints

### POST /jobs
Create a job and its initial run. If `idempotency_key` is provided, dedupe on `(repo, commit_sha, job_type)` unless `force=true`.
```json
{
  "repo": "org/repo",
  "commit_sha": "abc123",
  "ref": "refs/heads/main",
  "pr_number": 42,
  "job_type": "unit-tests",
  "exec": {"image": "...", "command": ["..."], "env": {}, "workdir": "/", "timeout_seconds": 900, "artifact_paths": []},
  "max_attempts": 3,
  "idempotency_key": "optional-string",
  "force": false
}
```
```json
{"job": { ... }, "run": { ... }}
```

Transaction boundary
- Begin
- Optional advisory lock on `(repo, commit_sha, job_type)`
- Insert job (or fetch)
- Insert run (unless deduped)
- Update `jobs.latest_run_id`
- Commit

### POST /runs
Create a new run for an existing job.
```json
{"job_id": "job_123", "exec": { ... }, "max_attempts": 3}
```
```json
{"run": { ... }}
```

Transaction boundary
- Begin
- Insert run
- Update `jobs.latest_run_id`
- Commit

### POST /runs/{id}/retry
Manual retry for a terminal run. Creates a new attempt on next lease.
```json
{"max_attempts": 5}
```
```json
{"run": { ... }}
```

Transaction boundary
- Begin
- Validate run terminal
- Set status=queued, next_retry_at=now, increment attempt_count if needed
- Commit

### POST /runs/{id}/cancel
Request cancellation. If not running, terminal immediately.
```json
{}
```

Transaction boundary
- Begin
- Set cancel_requested_at
- If no running attempt, set status=canceled
- Commit

### POST /leases/acquire
Worker requests lease.
```json
{"worker_id": "worker-1", "capacity": 1}
```
```json
{"attempt": { ... }, "run": { ... }, "exec": { ... }}
```

Transaction boundary
- Begin
- Select oldest runnable run with FOR UPDATE SKIP LOCKED
- Insert attempt in `leased`
- Increment `runs.attempt_count`
- Commit

### POST /leases/heartbeat
Extend lease; optionally set `phase="running"` when container starts.
```json
{"attempt_id": "att_789", "phase": "running"}
```

Transaction boundary
- Begin
- Validate lease not expired
- Update `last_heartbeat_at`, extend `lease_expires_at`
- If `phase=running`, transition attempt to running and set `runs.status=running`
- Commit

### POST /attempts/{id}/complete
Complete attempt; orchestrator finalizes run.
```json
{
  "status": "failed",
  "exit_code": 1,
  "failure_reason": "non_zero_exit",
  "log_uri": "s3://logs/att_789.log",
  "artifact_uri": "s3://artifacts/att_789/"
}
```

Transaction boundary
- Begin
- Validate attempt in running
- Update attempt terminal fields
- Update run based on status and retry policy
- Commit

### GET /runs/{id}
Return run and attempt history.

### GET /attempts/{id}/logs
Return log URI or signed URL.

## State Transition Rules
See `docs/design.md` for allowed and illegal transitions.
