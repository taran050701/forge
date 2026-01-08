from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession

from forge.config import get_settings
from forge.logging import get_logger
from forge.orchestrator.constants import (
    AttemptStatus,
    FailureReason,
    RETRYABLE_FAILURES,
    RunStatus,
)
from forge.orchestrator.deps import get_session
from forge.orchestrator.ids import new_attempt_id, new_job_id, new_run_id
from forge.orchestrator.schemas import (
    AttemptComplete,
    AttemptOut,
    JobCreate,
    JobOut,
    JobRunOut,
    LeaseAcquire,
    LeaseHeartbeat,
    LeaseOut,
    LogOut,
    RunCreate,
    RunDetail,
    RunOut,
    RunRetry,
)
from forge.orchestrator.sql import (
    SQL_ADVISORY_LOCK,
    SQL_INCREMENT_RUN_ATTEMPT_COUNT,
    SQL_INSERT_ATTEMPT,
    SQL_INSERT_JOB,
    SQL_INSERT_RUN,
    SQL_MARK_CANCEL_REQUESTED,
    SQL_RESET_RUN_FOR_RETRY,
    SQL_SELECT_ACTIVE_ATTEMPT,
    SQL_SELECT_ATTEMPT_BY_ID_FOR_UPDATE,
    SQL_SELECT_ATTEMPT_LOG_URI,
    SQL_SELECT_ATTEMPTS_FOR_RUN,
    SQL_SELECT_JOB_BY_ID,
    SQL_SELECT_JOB_BY_IDENTITY,
    SQL_SELECT_LATEST_RUN_FOR_JOB,
    SQL_SELECT_RUN_BY_ID,
    SQL_SELECT_RUN_BY_ID_FOR_UPDATE,
    SQL_SELECT_RUN_FOR_LEASE,
    SQL_SELECT_RUNS_FOR_JOB,
    SQL_SET_RUN_CANCELED,
    SQL_SET_RUN_REQUEUED,
    SQL_SET_RUN_RUNNING,
    SQL_SET_RUN_TERMINAL,
    SQL_TRANSITION_ATTEMPT_TO_RUNNING,
    SQL_UPDATE_ATTEMPT_COMPLETE,
    SQL_UPDATE_ATTEMPT_HEARTBEAT,
    SQL_UPDATE_JOB_LATEST_RUN,
)

router = APIRouter()
logger = get_logger(component="orchestrator")
settings = get_settings()


def _retry_delay_seconds(attempt_count: int) -> int:
    base = settings.retry_base_seconds
    maximum = settings.retry_max_seconds
    delay = base * (2 ** max(attempt_count - 1, 0))
    return min(delay, maximum)


def _row_to_job(row: dict[str, Any]) -> JobOut:
    return JobOut(**row)


def _row_to_run(row: dict[str, Any]) -> RunOut:
    return RunOut(**row)


def _row_to_attempt(row: dict[str, Any]) -> AttemptOut:
    return AttemptOut(**row)


@router.post("/jobs", response_model=JobRunOut, status_code=status.HTTP_201_CREATED)
async def create_job(payload: JobCreate, session: AsyncSession = Depends(get_session)) -> JobRunOut:
    lock_key = f"{payload.repo}|{payload.commit_sha}|{payload.job_type}"
    exec_json = payload.exec.model_dump()

    async with session.begin():
        if payload.idempotency_key:
            await session.execute(text(SQL_ADVISORY_LOCK), {"lock_key": lock_key})

        job_id = new_job_id()
        await session.execute(
            text(SQL_INSERT_JOB),
            {
                "id": job_id,
                "repo": payload.repo,
                "commit_sha": payload.commit_sha,
                "ref": payload.ref,
                "pr_number": payload.pr_number,
                "job_type": payload.job_type,
            },
        )

        job_row = (
            await session.execute(
                text(SQL_SELECT_JOB_BY_IDENTITY),
                {
                    "repo": payload.repo,
                    "commit_sha": payload.commit_sha,
                    "job_type": payload.job_type,
                },
            )
        ).mappings().first()

        if not job_row:
            raise HTTPException(status_code=500, detail="job_insert_failed")

        if payload.idempotency_key and not payload.force:
            latest_run_id = job_row.get("latest_run_id")
            if latest_run_id:
                run_row = (
                    await session.execute(text(SQL_SELECT_RUN_BY_ID), {"run_id": latest_run_id})
                ).mappings().first()
                if run_row:
                    return JobRunOut(job=_row_to_job(job_row), run=_row_to_run(run_row))

            latest_run_row = (
                await session.execute(text(SQL_SELECT_LATEST_RUN_FOR_JOB), {"job_id": job_row["id"]})
            ).mappings().first()
            if latest_run_row:
                return JobRunOut(job=_row_to_job(job_row), run=_row_to_run(latest_run_row))

        run_id = new_run_id()
        run_row = (
            await session.execute(
                text(SQL_INSERT_RUN).bindparams(bindparam("exec", type_=JSONB)),
                {
                    "id": run_id,
                    "job_id": job_row["id"],
                    "status": RunStatus.QUEUED.value,
                    "max_attempts": payload.max_attempts,
                    "exec": exec_json,
                },
            )
        ).mappings().first()

        await session.execute(
            text(SQL_UPDATE_JOB_LATEST_RUN),
            {"run_id": run_id, "job_id": job_row["id"]},
        )
        job_data = dict(job_row)
        job_data["latest_run_id"] = run_id

    return JobRunOut(job=_row_to_job(job_data), run=_row_to_run(run_row))


@router.post("/runs", response_model=RunOut, status_code=status.HTTP_201_CREATED)
async def create_run(payload: RunCreate, session: AsyncSession = Depends(get_session)) -> RunOut:
    async with session.begin():
        job_row = (
            await session.execute(text(SQL_SELECT_JOB_BY_ID), {"job_id": payload.job_id})
        ).mappings().first()
        if not job_row:
            raise HTTPException(status_code=404, detail="job_not_found")

        exec_payload: Any = payload.exec
        if exec_payload is None:
            latest_run_row = (
                await session.execute(text(SQL_SELECT_LATEST_RUN_FOR_JOB), {"job_id": payload.job_id})
            ).mappings().first()
            if not latest_run_row:
                raise HTTPException(status_code=400, detail="missing_exec")
            exec_payload = latest_run_row["exec"]

        if isinstance(exec_payload, str):
            exec_payload = json.loads(exec_payload)
        elif hasattr(exec_payload, "model_dump"):
            exec_payload = exec_payload.model_dump()
        exec_json = exec_payload

        run_id = new_run_id()
        run_row = (
            await session.execute(
                text(SQL_INSERT_RUN).bindparams(bindparam("exec", type_=JSONB)),
                {
                    "id": run_id,
                    "job_id": payload.job_id,
                    "status": RunStatus.QUEUED.value,
                    "max_attempts": payload.max_attempts,
                    "exec": exec_json,
                },
            )
        ).mappings().first()

        await session.execute(
            text(SQL_UPDATE_JOB_LATEST_RUN),
            {"run_id": run_id, "job_id": payload.job_id},
        )

    return _row_to_run(run_row)


@router.post("/runs/{run_id}/retry", response_model=RunOut)
async def retry_run(run_id: str, payload: RunRetry, session: AsyncSession = Depends(get_session)) -> RunOut:
    async with session.begin():
        run_row = (
            await session.execute(text(SQL_SELECT_RUN_BY_ID_FOR_UPDATE), {"run_id": run_id})
        ).mappings().first()
        if not run_row:
            raise HTTPException(status_code=404, detail="run_not_found")

        if run_row["status"] not in {
            RunStatus.SUCCEEDED.value,
            RunStatus.FAILED.value,
            RunStatus.CANCELED.value,
        }:
            raise HTTPException(status_code=409, detail="run_not_terminal")

        max_attempts = payload.max_attempts or run_row["max_attempts"]
        if max_attempts < run_row["attempt_count"]:
            raise HTTPException(status_code=409, detail="max_attempts_below_attempts")

        await session.execute(
            text(SQL_RESET_RUN_FOR_RETRY),
            {"run_id": run_id, "max_attempts": max_attempts},
        )

        run_row = (
            await session.execute(text(SQL_SELECT_RUN_BY_ID), {"run_id": run_id})
        ).mappings().first()

    return _row_to_run(run_row)


@router.post("/runs/{run_id}/cancel", response_model=RunOut)
async def cancel_run(run_id: str, session: AsyncSession = Depends(get_session)) -> RunOut:
    async with session.begin():
        run_row = (
            await session.execute(text(SQL_SELECT_RUN_BY_ID_FOR_UPDATE), {"run_id": run_id})
        ).mappings().first()
        if not run_row:
            raise HTTPException(status_code=404, detail="run_not_found")

        if run_row["status"] in {
            RunStatus.SUCCEEDED.value,
            RunStatus.FAILED.value,
            RunStatus.CANCELED.value,
        }:
            return _row_to_run(run_row)

        await session.execute(text(SQL_MARK_CANCEL_REQUESTED), {"run_id": run_id})

        active_attempt = (
            await session.execute(text(SQL_SELECT_ACTIVE_ATTEMPT), {"run_id": run_id})
        ).mappings().first()

        if not active_attempt:
            await session.execute(text(SQL_SET_RUN_CANCELED), {"run_id": run_id})

        run_row = (
            await session.execute(text(SQL_SELECT_RUN_BY_ID), {"run_id": run_id})
        ).mappings().first()

    return _row_to_run(run_row)


@router.post("/leases/acquire", response_model=LeaseOut)
async def acquire_lease(payload: LeaseAcquire, session: AsyncSession = Depends(get_session)) -> LeaseOut:
    async with session.begin():
        run_row = (await session.execute(text(SQL_SELECT_RUN_FOR_LEASE))).mappings().first()
        if not run_row:
            return Response(status_code=status.HTTP_204_NO_CONTENT)

        attempt_id = new_attempt_id()
        seq = run_row["attempt_count"] + 1

        attempt_row = (
            await session.execute(
                text(SQL_INSERT_ATTEMPT),
                {
                    "id": attempt_id,
                    "run_id": run_row["id"],
                    "seq": seq,
                    "status": AttemptStatus.LEASED.value,
                    "worker_id": payload.worker_id,
                    "lease_ttl": settings.lease_ttl_seconds,
                },
            )
        ).mappings().first()

        await session.execute(text(SQL_INCREMENT_RUN_ATTEMPT_COUNT), {"run_id": run_row["id"]})

        run_row = (
            await session.execute(text(SQL_SELECT_RUN_BY_ID), {"run_id": run_row["id"]})
        ).mappings().first()

    return LeaseOut(attempt=_row_to_attempt(attempt_row), run=_row_to_run(run_row), exec=run_row["exec"])


@router.post("/leases/heartbeat")
async def heartbeat(payload: LeaseHeartbeat, session: AsyncSession = Depends(get_session)) -> dict[str, str]:
    if payload.phase not in (None, AttemptStatus.RUNNING.value):
        raise HTTPException(status_code=400, detail="invalid_phase")

    async with session.begin():
        attempt_row = (
            await session.execute(
                text(SQL_SELECT_ATTEMPT_BY_ID_FOR_UPDATE),
                {"attempt_id": payload.attempt_id},
            )
        ).mappings().first()

        if not attempt_row:
            raise HTTPException(status_code=404, detail="attempt_not_found")

        if attempt_row["status"] not in {
            AttemptStatus.LEASED.value,
            AttemptStatus.RUNNING.value,
        }:
            raise HTTPException(status_code=409, detail="attempt_not_active")

        if attempt_row["run_status"] in {
            RunStatus.SUCCEEDED.value,
            RunStatus.FAILED.value,
            RunStatus.CANCELED.value,
        }:
            raise HTTPException(status_code=409, detail="run_terminal")

        result = await session.execute(
            text(SQL_UPDATE_ATTEMPT_HEARTBEAT),
            {"attempt_id": payload.attempt_id, "lease_ttl": settings.lease_ttl_seconds},
        )
        if result.rowcount == 0:
            raise HTTPException(status_code=409, detail="lease_expired")

        if payload.phase == AttemptStatus.RUNNING.value and attempt_row["run_status"] == RunStatus.QUEUED.value:
            if attempt_row["cancel_requested_at"] is not None:
                raise HTTPException(status_code=409, detail="cancel_requested")

            await session.execute(text(SQL_TRANSITION_ATTEMPT_TO_RUNNING), {"attempt_id": payload.attempt_id})
            await session.execute(text(SQL_SET_RUN_RUNNING), {"run_id": attempt_row["run_id"]})

    return {"status": "ok"}


@router.post("/attempts/{attempt_id}/complete", response_model=RunOut)
async def complete_attempt(
    attempt_id: str, payload: AttemptComplete, session: AsyncSession = Depends(get_session)
) -> RunOut:
    async with session.begin():
        attempt_row = (
            await session.execute(
                text(SQL_SELECT_ATTEMPT_BY_ID_FOR_UPDATE),
                {"attempt_id": attempt_id},
            )
        ).mappings().first()

        if not attempt_row:
            raise HTTPException(status_code=404, detail="attempt_not_found")

        if attempt_row["status"] != AttemptStatus.RUNNING.value:
            raise HTTPException(status_code=409, detail="attempt_not_running")

        failure_reason = payload.failure_reason
        if payload.status == AttemptStatus.FAILED and not failure_reason:
            failure_reason = FailureReason.NON_ZERO_EXIT.value

        await session.execute(
            text(SQL_UPDATE_ATTEMPT_COMPLETE),
            {
                "attempt_id": attempt_id,
                "status": payload.status.value,
                "exit_code": payload.exit_code,
                "failure_reason": failure_reason,
                "log_uri": payload.log_uri,
                "artifact_uri": payload.artifact_uri,
            },
        )

        run_id = attempt_row["run_id"]
        run_row = (
            await session.execute(text(SQL_SELECT_RUN_BY_ID_FOR_UPDATE), {"run_id": run_id})
        ).mappings().first()

        if run_row["status"] in {
            RunStatus.SUCCEEDED.value,
            RunStatus.FAILED.value,
            RunStatus.CANCELED.value,
        }:
            run_row = (
                await session.execute(text(SQL_SELECT_RUN_BY_ID), {"run_id": run_id})
            ).mappings().first()
            return _row_to_run(run_row)

        if payload.status == AttemptStatus.SUCCEEDED:
            await session.execute(
                text(SQL_SET_RUN_TERMINAL),
                {"run_id": run_id, "status": RunStatus.SUCCEEDED.value, "failure_reason": None},
            )
        elif payload.status == AttemptStatus.CANCELED:
            if run_row["cancel_requested_at"] is None:
                raise HTTPException(status_code=409, detail="cancel_not_requested")
            await session.execute(
                text(SQL_SET_RUN_TERMINAL),
                {"run_id": run_id, "status": RunStatus.CANCELED.value, "failure_reason": None},
            )
        elif payload.status == AttemptStatus.FAILED:
            retryable = False
            if failure_reason:
                try:
                    retryable = FailureReason(failure_reason) in RETRYABLE_FAILURES
                except ValueError:
                    retryable = False

            if retryable:
                if run_row["attempt_count"] < run_row["max_attempts"]:
                    delay = _retry_delay_seconds(run_row["attempt_count"])
                    await session.execute(
                        text(SQL_SET_RUN_REQUEUED),
                        {"run_id": run_id, "retry_delay": delay, "failure_reason": failure_reason},
                    )
                else:
                    await session.execute(
                        text(SQL_SET_RUN_TERMINAL),
                        {"run_id": run_id, "status": RunStatus.FAILED.value, "failure_reason": failure_reason},
                    )
            else:
                await session.execute(
                    text(SQL_SET_RUN_TERMINAL),
                    {"run_id": run_id, "status": RunStatus.FAILED.value, "failure_reason": failure_reason},
                )
        else:
            raise HTTPException(status_code=400, detail="invalid_attempt_status")

        run_row = (
            await session.execute(text(SQL_SELECT_RUN_BY_ID), {"run_id": run_id})
        ).mappings().first()

    return _row_to_run(run_row)


@router.get("/runs/{run_id}", response_model=RunDetail)
async def get_run(run_id: str, session: AsyncSession = Depends(get_session)) -> RunDetail:
    run_row = (await session.execute(text(SQL_SELECT_RUN_BY_ID), {"run_id": run_id})).mappings().first()
    if not run_row:
        raise HTTPException(status_code=404, detail="run_not_found")

    attempts = (
        await session.execute(text(SQL_SELECT_ATTEMPTS_FOR_RUN), {"run_id": run_id})
    ).mappings().all()

    return RunDetail(run=_row_to_run(run_row), attempts=[_row_to_attempt(a) for a in attempts])


@router.get("/jobs/{job_id}/runs", response_model=list[RunOut])
async def list_runs_for_job(job_id: str, session: AsyncSession = Depends(get_session)) -> list[RunOut]:
    rows = (
        await session.execute(text(SQL_SELECT_RUNS_FOR_JOB), {"job_id": job_id})
    ).mappings().all()
    return [_row_to_run(row) for row in rows]


@router.get("/attempts/{attempt_id}/logs", response_model=LogOut)
async def get_attempt_logs(attempt_id: str, session: AsyncSession = Depends(get_session)) -> LogOut:
    row = (
        await session.execute(text(SQL_SELECT_ATTEMPT_LOG_URI), {"attempt_id": attempt_id})
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="attempt_not_found")

    return LogOut(log_uri=row["log_uri"])
