from __future__ import annotations

import pytest
from sqlalchemy import text

from forge.orchestrator.constants import AttemptStatus, FailureReason, RunStatus
from forge.sweeper.sweeper import sweep_once


@pytest.mark.asyncio
async def test_sweeper_requeues_expired_leased(client, db_session):
    resp = await client.post(
        "/api/v1/jobs",
        json={
            "repo": "org/repo",
            "commit_sha": "sweep1",
            "ref": "refs/heads/main",
            "pr_number": None,
            "job_type": "unit",
            "exec": {"image": "alpine", "command": ["echo", "ok"]},
            "max_attempts": 3,
        },
    )
    run_id = resp.json()["run"]["id"]

    lease = await client.post("/api/v1/leases/acquire", json={"worker_id": "w1", "capacity": 1})
    attempt_id = lease.json()["attempt"]["id"]

    await db_session.execute(
        text("UPDATE attempts SET lease_expires_at = now() - interval '1 minute' WHERE id = :id"),
        {"id": attempt_id},
    )
    await db_session.commit()

    await sweep_once(db_session)

    attempt = (
        await db_session.execute(
            text("SELECT status, failure_reason FROM attempts WHERE id = :id"),
            {"id": attempt_id},
        )
    ).mappings().first()
    assert attempt["status"] == AttemptStatus.LOST
    assert attempt["failure_reason"] == FailureReason.LEASE_EXPIRED

    run = (
        await db_session.execute(
            text("SELECT status, failure_reason FROM runs WHERE id = :id"),
            {"id": run_id},
        )
    ).mappings().first()
    assert run["status"] == RunStatus.QUEUED
    assert run["failure_reason"] == FailureReason.LEASE_EXPIRED


@pytest.mark.asyncio
async def test_sweeper_marks_failed_on_exhaustion(client, db_session):
    resp = await client.post(
        "/api/v1/jobs",
        json={
            "repo": "org/repo",
            "commit_sha": "sweep2",
            "ref": "refs/heads/main",
            "pr_number": None,
            "job_type": "unit",
            "exec": {"image": "alpine", "command": ["echo", "ok"]},
            "max_attempts": 1,
        },
    )
    run_id = resp.json()["run"]["id"]

    lease = await client.post("/api/v1/leases/acquire", json={"worker_id": "w1", "capacity": 1})
    attempt_id = lease.json()["attempt"]["id"]

    await db_session.execute(
        text("UPDATE attempts SET lease_expires_at = now() - interval '1 minute' WHERE id = :id"),
        {"id": attempt_id},
    )
    await db_session.commit()

    await sweep_once(db_session)

    attempt = (
        await db_session.execute(
            text("SELECT status, failure_reason FROM attempts WHERE id = :id"),
            {"id": attempt_id},
        )
    ).mappings().first()
    assert attempt["status"] == AttemptStatus.LOST

    run = (
        await db_session.execute(
            text("SELECT status, failure_reason FROM runs WHERE id = :id"),
            {"id": run_id},
        )
    ).mappings().first()
    assert run["status"] == RunStatus.FAILED
    assert run["failure_reason"] in {FailureReason.LEASE_EXPIRED, FailureReason.INFRA_TIMEOUT}
