from __future__ import annotations

import asyncio
import os
from pathlib import Path
from typing import Any

import httpx
import typer
import yaml

app = typer.Typer(add_completion=False, no_args_is_help=True)


def _api_url() -> str:
    return os.environ.get("FORGE_API_URL", "http://127.0.0.1:8001")


async def _request(method: str, path: str, payload: dict[str, Any] | None = None) -> httpx.Response:
    async with httpx.AsyncClient(base_url=_api_url(), timeout=20.0) as client:
        return await client.request(method, path, json=payload)


def _require(data: dict[str, Any], key: str) -> Any:
    if key not in data:
        raise typer.BadParameter(f"missing required field: {key}")
    return data[key]


def _load_job_yaml(path: Path) -> dict[str, Any]:
    raw = yaml.safe_load(path.read_text())
    if not isinstance(raw, dict):
        raise typer.BadParameter("job.yaml must contain a mapping at the top level")

    job = raw.get("job") or {}
    exec_spec = raw.get("exec") or {}

    payload = {
        "repo": _require(job, "repo"),
        "commit_sha": _require(job, "commit_sha"),
        "ref": _require(job, "ref"),
        "pr_number": job.get("pr_number"),
        "job_type": _require(job, "job_type"),
        "max_attempts": raw.get("max_attempts", 3),
        "idempotency_key": raw.get("idempotency_key"),
        "exec": {
            "image": _require(exec_spec, "image"),
            "command": _require(exec_spec, "command"),
            "env": exec_spec.get("env", {}),
            "workdir": exec_spec.get("workdir", "/workspace"),
            "timeout_seconds": exec_spec.get("timeout_seconds", 900),
            "artifact_paths": exec_spec.get("artifact_paths", []),
        },
    }
    return payload


@app.command()
def submit(path: Path) -> None:
    payload = _load_job_yaml(path)

    async def _run() -> None:
        response = await _request("POST", "/api/v1/jobs", payload)
        if response.status_code != 201:
            raise typer.Exit(f"submit failed: {response.status_code} {response.text}")

        data = response.json()
        typer.echo(f"job_id: {data['job']['id']}")
        typer.echo(f"run_id: {data['run']['id']}")

    asyncio.run(_run())


@app.command()
def runs(job_id: str) -> None:
    async def _run() -> None:
        response = await _request("GET", f"/api/v1/jobs/{job_id}/runs")
        if response.status_code != 200:
            raise typer.Exit(f"runs failed: {response.status_code} {response.text}")

        runs_data = response.json()
        if not runs_data:
            typer.echo("no runs")
            return

        typer.echo(f"runs for job {job_id}:")
        for run in runs_data:
            typer.echo(
                f"- {run['id']} status={run['status']} attempts={run['attempt_count']}/{run['max_attempts']}"
            )

    asyncio.run(_run())


@app.command()
def run(run_id: str) -> None:
    async def _run() -> None:
        response = await _request("GET", f"/api/v1/runs/{run_id}")
        if response.status_code != 200:
            raise typer.Exit(f"run failed: {response.status_code} {response.text}")

        data = response.json()
        run_data = data["run"]
        typer.echo(f"run_id: {run_data['id']}")
        typer.echo(f"status: {run_data['status']}")
        typer.echo(f"attempts: {run_data['attempt_count']}/{run_data['max_attempts']}")
        typer.echo("attempts:")
        for attempt in data["attempts"]:
            typer.echo(f"- {attempt['id']} status={attempt['status']} worker={attempt['worker_id']}")

    asyncio.run(_run())


@app.command()
def retry(run_id: str) -> None:
    async def _run() -> None:
        response = await _request("POST", f"/api/v1/runs/{run_id}/retry")
        if response.status_code != 200:
            raise typer.Exit(f"retry failed: {response.status_code} {response.text}")
        data = response.json()
        typer.echo(f"run_id: {data['id']} status={data['status']}")

    asyncio.run(_run())


@app.command()
def cancel(run_id: str) -> None:
    async def _run() -> None:
        response = await _request("POST", f"/api/v1/runs/{run_id}/cancel")
        if response.status_code != 200:
            raise typer.Exit(f"cancel failed: {response.status_code} {response.text}")
        data = response.json()
        typer.echo(f"run_id: {data['id']} status={data['status']}")

    asyncio.run(_run())


@app.command()
def logs(attempt_id: str) -> None:
    async def _run() -> None:
        response = await _request("GET", f"/api/v1/attempts/{attempt_id}/logs")
        if response.status_code != 200:
            raise typer.Exit(f"logs failed: {response.status_code} {response.text}")
        data = response.json()
        typer.echo(data.get("log_uri") or "no log_uri")

    asyncio.run(_run())


def main() -> None:
    app()


if __name__ == "__main__":
    main()
