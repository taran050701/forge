# Failure Modes and Recovery

This document describes expected failures, detection signals, and recovery behavior.

## Worker crash mid-job
- Detection: missed heartbeats; lease expires.
- Recovery: attempt marked `lost`; run requeued if attempts remain.
- User impact: retry visible as a new attempt; logs from the lost attempt retained if available.

## Orchestrator restart
- Detection: service health probes; scheduler resumes on restart.
- Recovery: state is in Postgres; leases continue to be honored; sweeper reconciles expired leases.
- User impact: brief API downtime; jobs not lost.

## Network partition (orchestrator <-> worker)
- Detection: worker heartbeats stop; lease expiry.
- Recovery: attempt marked `lost`, run requeued. Late completion is ignored for run state.
- User impact: potential duplicate execution; effective-once via idempotency and attempt history.

## Job timeout
- Detection: worker enforces `timeout_seconds`.
- Recovery: attempt fails with `failure_reason=timeout`; run terminal unless manual retry.
- User impact: explicit timeout failure with logs.

## Log store outage
- Detection: upload errors in worker; metrics on log upload failures.
- Recovery: attempt completes but `log_uri` missing; run still finalizes.
- User impact: logs may be incomplete; surfaced in run metadata.

## Database unavailable
- Detection: orchestrator and workers fail DB operations; health checks fail.
- Recovery: system degraded; no new leases; jobs remain queued. RTO depends on DB restore.
- User impact: jobs pause, no state loss beyond RPO of DB.

## Queue backlog spike
- Detection: queue depth and queue wait p95 alerts.
- Recovery: scale workers; investigate long-running jobs or infra contention.
- User impact: delayed feedback; no job loss.

## Clock skew
- Detection: lease expiry anomalies; negative durations in metrics.
- Recovery: rely on DB time (`now()`); avoid worker-supplied time for scheduling.
- User impact: none if DB time is authoritative.
