from __future__ import annotations

from enum import StrEnum


class RunStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELED = "canceled"


class AttemptStatus(StrEnum):
    LEASED = "leased"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELED = "canceled"
    LOST = "lost"


class FailureReason(StrEnum):
    NON_ZERO_EXIT = "non_zero_exit"
    INFRA_TIMEOUT = "infra_timeout"
    WORKER_CRASH = "worker_crash"
    HEARTBEAT_MISSED = "heartbeat_missed"
    LEASE_EXPIRED = "lease_expired"


RETRYABLE_FAILURES = {
    FailureReason.INFRA_TIMEOUT,
    FailureReason.WORKER_CRASH,
    FailureReason.HEARTBEAT_MISSED,
    FailureReason.LEASE_EXPIRED,
}
