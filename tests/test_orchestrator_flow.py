from __future__ import annotations

import asyncio

import pytest

from forge.orchestrator.constants import AttemptStatus, FailureReason, RunStatus


@pytest.mark.asyncio
async def test_job_lease_complete_success(client):
    resp = await client.post(
        "/api/v1/jobs",
        json={
            "repo": "org/repo",
            "commit_sha": "abc",
            "ref": "refs/heads/main",
            "pr_number": None,
            "job_type": "unit",
            "exec": {"image": "alpine", "command": ["echo", "ok"]},
            "max_attempts": 3,
        },
    )
    assert resp.status_code == 201
    data = resp.json()
    run_id = data["run"]["id"]

    lease = await client.post("/api/v1/leases/acquire", json={"worker_id": "w1", "capacity": 1})
    assert lease.status_code == 200
    lease_data = lease.json()
    attempt_id = lease_data["attempt"]["id"]
    assert lease_data["run"]["status"] == RunStatus.QUEUED
    assert lease_data["attempt"]["status"] == AttemptStatus.LEASED

    hb = await client.post(
        "/api/v1/leases/heartbeat",
        json={"attempt_id": attempt_id, "phase": "running"},
    )
    assert hb.status_code == 200

    complete = await client.post(
        f"/api/v1/attempts/{attempt_id}/complete",
        json={"status": "succeeded", "exit_code": 0},
    )
    assert complete.status_code == 200
    run = complete.json()
    assert run["status"] == RunStatus.SUCCEEDED

    detail = await client.get(f"/api/v1/runs/{run_id}")
    assert detail.status_code == 200
    attempts = detail.json()["attempts"]
    assert attempts[0]["status"] == AttemptStatus.SUCCEEDED


@pytest.mark.asyncio
async def test_non_zero_exit_is_terminal(client):
    resp = await client.post(
        "/api/v1/jobs",
        json={
            "repo": "org/repo",
            "commit_sha": "def",
            "ref": "refs/heads/main",
            "pr_number": None,
            "job_type": "unit",
            "exec": {"image": "alpine", "command": ["false"]},
            "max_attempts": 3,
        },
    )
    run_id = resp.json()["run"]["id"]

    lease = await client.post("/api/v1/leases/acquire", json={"worker_id": "w1", "capacity": 1})
    attempt_id = lease.json()["attempt"]["id"]

    await client.post(
        "/api/v1/leases/heartbeat",
        json={"attempt_id": attempt_id, "phase": "running"},
    )

    complete = await client.post(
        f"/api/v1/attempts/{attempt_id}/complete",
        json={"status": "failed", "exit_code": 1},
    )
    assert complete.status_code == 200
    run = complete.json()
    assert run["status"] == RunStatus.FAILED
    assert run["failure_reason"] == FailureReason.NON_ZERO_EXIT

    detail = await client.get(f"/api/v1/runs/{run_id}")
    assert detail.json()["run"]["status"] == RunStatus.FAILED


@pytest.mark.asyncio
async def test_single_active_attempt_under_race(client):
    await client.post(
        "/api/v1/jobs",
        json={
            "repo": "org/repo",
            "commit_sha": "race",
            "ref": "refs/heads/main",
            "pr_number": None,
            "job_type": "unit",
            "exec": {"image": "alpine", "command": ["echo", "ok"]},
            "max_attempts": 3,
        },
    )

    async def acquire():
        return await client.post("/api/v1/leases/acquire", json={"worker_id": "w1", "capacity": 1})

    res1, res2 = await asyncio.gather(acquire(), acquire())
    statuses = {res1.status_code, res2.status_code}
    assert statuses == {200, 204}
