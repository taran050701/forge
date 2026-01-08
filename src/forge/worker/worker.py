from __future__ import annotations

import asyncio
import os
import socket
import tempfile
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import urlparse

import httpx
from minio import Minio
from pydantic import Field
from pydantic_settings import BaseSettings

from forge.config import get_settings
from forge.logging import configure_logging, get_logger
from forge.orchestrator.constants import AttemptStatus, FailureReason


class WorkerSettings(BaseSettings):
    api_url: str = "http://127.0.0.1:8001"
    worker_id: str = Field(default_factory=socket.gethostname)
    poll_interval_seconds: float = 2.0
    heartbeat_interval_seconds: float = 10.0
    lease_ttl_seconds: int = 30

    minio_endpoint: str = "http://127.0.0.1:9000"
    minio_access_key: str = "minio"
    minio_secret_key: str = "minio123"
    minio_logs_bucket: str = "forge-logs"
    minio_artifacts_bucket: str = "forge-artifacts"

    docker_host: str = "unix:///var/run/docker.sock"
    docker_bin: str = "docker"

    model_config = {
        "env_prefix": "FORGE_",
        "extra": "ignore",
    }


def _minio_client(settings: WorkerSettings) -> Minio:
    parsed = urlparse(settings.minio_endpoint)
    if not parsed.scheme or not parsed.netloc:
        parsed = urlparse(f"http://{settings.minio_endpoint}")
    secure = parsed.scheme == "https"
    return Minio(
        parsed.netloc,
        access_key=settings.minio_access_key,
        secret_key=settings.minio_secret_key,
        secure=secure,
    )


def _log_key(job_id: str, run_id: str, attempt_id: str) -> str:
    return f"logs/{job_id}/{run_id}/{attempt_id}.log"


def _artifact_prefix(job_id: str, run_id: str, attempt_id: str) -> str:
    return f"artifacts/{job_id}/{run_id}/{attempt_id}/"


def _artifact_object_key(prefix: str, rel_path: PurePosixPath) -> str:
    return f"{prefix}{rel_path.as_posix()}"


def _validate_artifact_path(path: str) -> PurePosixPath | None:
    rel = PurePosixPath(path)
    if rel.is_absolute():
        return None
    if ".." in rel.parts:
        return None
    return rel


async def _upload_file(client: Minio, bucket: str, object_key: str, file_path: Path) -> None:
    await asyncio.to_thread(client.fput_object, bucket, object_key, str(file_path))


async def _heartbeat_once(client: httpx.AsyncClient, attempt_id: str, phase: str | None) -> bool:
    payload: dict[str, Any] = {"attempt_id": attempt_id}
    if phase:
        payload["phase"] = phase
    response = await client.post("/leases/heartbeat", json=payload)
    return response.status_code == 200


async def _heartbeat_loop(
    client: httpx.AsyncClient,
    attempt_id: str,
    interval: float,
    stop_event: asyncio.Event,
    log,
) -> None:
    while not stop_event.is_set():
        await asyncio.sleep(interval)
        ok = await _heartbeat_once(client, attempt_id, None)
        if not ok:
            log.warning("heartbeat_failed")
            stop_event.set()
            return


async def _read_container_id(cidfile: Path) -> str | None:
    for _ in range(50):
        if cidfile.exists():
            return cidfile.read_text().strip()
        await asyncio.sleep(0.1)
    return None


async def _stream_logs(stream: asyncio.StreamReader, log_path: Path) -> None:
    with log_path.open("ab") as log_file:
        while True:
            line = await stream.readline()
            if not line:
                break
            log_file.write(line)
            log_file.flush()


async def _docker_cp(settings: WorkerSettings, container_id: str, container_path: str, dest_path: Path) -> bool:
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env["DOCKER_HOST"] = settings.docker_host

    proc = await asyncio.create_subprocess_exec(
        settings.docker_bin,
        "cp",
        f"{container_id}:{container_path}",
        str(dest_path),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=env,
    )
    stdout, stderr = await proc.communicate()
    if proc.returncode != 0:
        _ = stdout, stderr
        return False
    return True


async def _docker_rm(settings: WorkerSettings, container_id: str) -> None:
    env = os.environ.copy()
    env["DOCKER_HOST"] = settings.docker_host
    proc = await asyncio.create_subprocess_exec(
        settings.docker_bin,
        "rm",
        "-f",
        container_id,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
        env=env,
    )
    await proc.wait()


async def _run_container(
    settings: WorkerSettings,
    exec_spec: dict[str, Any],
    log_path: Path,
    log,
) -> tuple[int | None, str | None, bool]:
    env = os.environ.copy()
    env["DOCKER_HOST"] = settings.docker_host

    cidfile = log_path.with_suffix(".cid")
    container_name = f"forge-{log_path.stem}"
    workdir = exec_spec.get("workdir") or "/workspace"

    cmd = [
        settings.docker_bin,
        "run",
        "--name",
        container_name,
        "--workdir",
        workdir,
        "--cidfile",
        str(cidfile),
    ]

    for key, value in (exec_spec.get("env") or {}).items():
        cmd.extend(["-e", f"{key}={value}"])

    cmd.append(exec_spec["image"])
    cmd.extend(exec_spec["command"])

    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
        env=env,
    )

    stream_task = asyncio.create_task(_stream_logs(proc.stdout, log_path))
    container_id = await _read_container_id(cidfile)
    if container_id:
        log = log.bind(container_id=container_id)

    timeout_seconds = int(exec_spec.get("timeout_seconds") or 900)
    exit_code: int | None = None
    timed_out = False
    try:
        exit_code = await asyncio.wait_for(proc.wait(), timeout=timeout_seconds)
    except asyncio.TimeoutError:
        log.warning("container_timeout", timeout_seconds=timeout_seconds)
        timed_out = True
        await _docker_rm(settings, container_id or container_name)
    finally:
        await stream_task

    return exit_code, container_id, timed_out


async def _handle_attempt(
    client: httpx.AsyncClient,
    minio_client: Minio,
    settings: WorkerSettings,
    lease: dict[str, Any],
    log,
) -> None:
    attempt = lease["attempt"]
    run = lease["run"]
    exec_spec = lease["exec"]

    attempt_id = attempt["id"]
    run_id = run["id"]
    job_id = run["job_id"]

    log = log.bind(attempt_id=attempt_id, run_id=run_id, job_id=job_id)

    ok = await _heartbeat_once(client, attempt_id, AttemptStatus.RUNNING.value)
    if not ok:
        log.warning("heartbeat_rejected_before_run")
        return

    interval = min(
        settings.heartbeat_interval_seconds,
        max(settings.lease_ttl_seconds - 5, 1),
    )
    stop_event = asyncio.Event()
    heartbeat_task = asyncio.create_task(_heartbeat_loop(client, attempt_id, interval, stop_event, log))

    with tempfile.TemporaryDirectory(prefix="forge-worker-") as temp_dir:
        temp_path = Path(temp_dir)
        log_path = temp_path / f"attempt_{attempt_id}.log"
        exit_code, container_id, timed_out = await _run_container(settings, exec_spec, log_path, log)

        stop_event.set()
        await heartbeat_task

        log_key = _log_key(job_id, run_id, attempt_id)
        log_uri = None
        try:
            await _upload_file(minio_client, settings.minio_logs_bucket, log_key, log_path)
            log_uri = f"s3://{settings.minio_logs_bucket}/{log_key}"
        except Exception:
            log.exception("log_upload_failed")

        artifact_uri = None
        artifact_prefix = _artifact_prefix(job_id, run_id, attempt_id)
        if exec_spec.get("artifact_paths"):
            artifact_uri = f"s3://{settings.minio_artifacts_bucket}/{artifact_prefix}"

        workdir = exec_spec.get("workdir") or "/workspace"
        for artifact in exec_spec.get("artifact_paths", []):
            rel = _validate_artifact_path(artifact)
            if not rel:
                log.warning("invalid_artifact_path", artifact_path=artifact)
                continue

            container_path = f"{workdir.rstrip('/')}/{rel.as_posix()}"
            dest_path = temp_path / rel.as_posix()
            copied = False
            if container_id:
                copied = await _docker_cp(settings, container_id, container_path, dest_path)
            if not copied:
                log.info("artifact_missing", artifact_path=artifact)
                continue

            object_key = _artifact_object_key(artifact_prefix, rel)
            try:
                await _upload_file(minio_client, settings.minio_artifacts_bucket, object_key, dest_path)
            except Exception:
                log.exception("artifact_upload_failed", artifact_path=artifact)

        if container_id:
            await _docker_rm(settings, container_id)

    status = AttemptStatus.SUCCEEDED.value
    failure_reason = None

    docker_error = exit_code is None or exit_code >= 125
    if timed_out:
        status = AttemptStatus.FAILED.value
        failure_reason = FailureReason.INFRA_TIMEOUT.value
    elif docker_error:
        status = AttemptStatus.FAILED.value
        failure_reason = FailureReason.WORKER_CRASH.value
    elif exit_code != 0:
        status = AttemptStatus.FAILED.value
        failure_reason = FailureReason.NON_ZERO_EXIT.value

    payload: dict[str, Any] = {
        "status": status,
        "exit_code": exit_code,
        "failure_reason": failure_reason,
        "log_uri": log_uri,
        "artifact_uri": artifact_uri,
    }

    response = await client.post(f"/attempts/{attempt_id}/complete", json=payload)
    if response.status_code != 200:
        log.warning("complete_failed", status_code=response.status_code, detail=response.text)


async def run_worker() -> None:
    settings = WorkerSettings()
    configure_logging(get_settings())
    logger = get_logger(component="worker").bind(worker_id=settings.worker_id)
    minio_client = _minio_client(settings)

    async with httpx.AsyncClient(base_url=settings.api_url, timeout=20.0) as client:
        while True:
            response = await client.post(
                "/leases/acquire",
                json={"worker_id": settings.worker_id, "capacity": 1},
            )
            if response.status_code == 204:
                await asyncio.sleep(settings.poll_interval_seconds)
                continue
            if response.status_code != 200:
                logger.warning("lease_acquire_failed", status_code=response.status_code, detail=response.text)
                await asyncio.sleep(settings.poll_interval_seconds)
                continue

            lease = response.json()
            await _handle_attempt(client, minio_client, settings, lease, logger)


def main() -> None:
    asyncio.run(run_worker())


if __name__ == "__main__":
    main()
