from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from forge.orchestrator.constants import AttemptStatus, RunStatus


class ExecSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    image: str
    command: list[str]
    env: dict[str, str] = Field(default_factory=dict)
    workdir: str = "/workspace"
    timeout_seconds: int = Field(default=900, ge=1)
    artifact_paths: list[str] = Field(default_factory=list)


class JobCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    repo: str
    commit_sha: str
    ref: str
    pr_number: int | None = None
    job_type: str
    exec: ExecSpec
    max_attempts: int = Field(default=3, ge=1)
    idempotency_key: str | None = None
    force: bool = False


class RunCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    job_id: str
    exec: ExecSpec | None = None
    max_attempts: int = Field(default=3, ge=1)


class RunRetry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    max_attempts: int | None = Field(default=None, ge=1)


class LeaseAcquire(BaseModel):
    model_config = ConfigDict(extra="forbid")

    worker_id: str
    capacity: int = Field(default=1, ge=1)


class LeaseHeartbeat(BaseModel):
    model_config = ConfigDict(extra="forbid")

    attempt_id: str
    phase: str | None = None


class AttemptComplete(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: AttemptStatus
    exit_code: int | None = None
    failure_reason: str | None = None
    log_uri: str | None = None
    artifact_uri: str | None = None


class JobOut(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str
    repo: str
    commit_sha: str
    ref: str
    pr_number: int | None
    job_type: str
    created_at: datetime
    latest_run_id: str | None


class RunOut(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str
    job_id: str
    status: RunStatus
    queued_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    attempt_count: int
    max_attempts: int
    next_retry_at: datetime
    cancel_requested_at: datetime | None
    exec: dict[str, Any]
    failure_reason: str | None


class AttemptOut(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str
    run_id: str
    seq: int
    status: AttemptStatus
    worker_id: str
    lease_expires_at: datetime
    last_heartbeat_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    exit_code: int | None
    failure_reason: str | None
    log_uri: str | None
    artifact_uri: str | None


class JobRunOut(BaseModel):
    model_config = ConfigDict(extra="ignore")

    job: JobOut
    run: RunOut


class RunDetail(BaseModel):
    model_config = ConfigDict(extra="ignore")

    run: RunOut
    attempts: list[AttemptOut]


class LeaseOut(BaseModel):
    model_config = ConfigDict(extra="ignore")

    attempt: AttemptOut
    run: RunOut
    exec: dict[str, Any]


class LogOut(BaseModel):
    model_config = ConfigDict(extra="ignore")

    log_uri: str | None
