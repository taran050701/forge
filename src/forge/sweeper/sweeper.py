from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from forge.config import get_settings
from forge.logging import get_logger
from forge.orchestrator.constants import AttemptStatus, FailureReason, RunStatus

logger = get_logger(component="sweeper")
settings = get_settings()

# Lock expired active attempts so multiple sweepers do not double-handle.
SQL_SELECT_EXPIRED_ATTEMPTS = """
SELECT a.id AS attempt_id,
       a.run_id,
       a.status AS attempt_status,
       r.status AS run_status,
       r.attempt_count,
       r.max_attempts,
       r.job_id
FROM attempts a
JOIN runs r ON r.id = a.run_id
WHERE a.status IN ('leased','running')
  AND a.lease_expires_at < now()
FOR UPDATE SKIP LOCKED;
"""

# Mark an expired attempt as lost if it is still active and expired.
SQL_MARK_ATTEMPT_LOST = """
UPDATE attempts
SET status = 'lost',
    finished_at = now(),
    failure_reason = :failure_reason
WHERE id = :attempt_id
  AND status IN ('leased','running')
  AND lease_expires_at < now()
RETURNING id;
"""

# Lock the run row before deciding requeue vs terminal failure.
SQL_SELECT_RUN_FOR_UPDATE = """
SELECT id, job_id, status, attempt_count, max_attempts
FROM runs
WHERE id = :run_id
FOR UPDATE;
"""

# Requeue run after infra failure with exponential backoff.
SQL_SET_RUN_REQUEUED = """
UPDATE runs
SET status = 'queued',
    queued_at = now(),
    started_at = NULL,
    finished_at = NULL,
    next_retry_at = now() + (:retry_delay * interval '1 second'),
    failure_reason = :failure_reason
WHERE id = :run_id
  AND status IN ('queued','running');
"""

# Terminal failure when retry budget is exhausted.
SQL_SET_RUN_FAILED = """
UPDATE runs
SET status = 'failed',
    finished_at = now(),
    failure_reason = :failure_reason
WHERE id = :run_id
  AND status IN ('queued','running');
"""


def _retry_delay_seconds(attempt_count: int) -> int:
    base = settings.retry_base_seconds
    maximum = settings.retry_max_seconds
    delay = base * (2 ** max(attempt_count - 1, 0))
    return min(delay, maximum)


def _loss_reason(attempt_status: str) -> str:
    if attempt_status == AttemptStatus.LEASED.value:
        return FailureReason.LEASE_EXPIRED.value
    return FailureReason.INFRA_TIMEOUT.value


async def sweep_once(session: AsyncSession) -> None:
    async with session.begin():
        expired = (await session.execute(text(SQL_SELECT_EXPIRED_ATTEMPTS))).mappings().all()

        for row in expired:
            attempt_id = row["attempt_id"]
            run_id = row["run_id"]
            job_id = row.get("job_id")
            attempt_status = row["attempt_status"]
            loss_reason = _loss_reason(attempt_status)

            log = logger.bind(attempt_id=attempt_id, run_id=run_id, job_id=job_id)

            result = await session.execute(
                text(SQL_MARK_ATTEMPT_LOST),
                {"attempt_id": attempt_id, "failure_reason": loss_reason},
            )
            if result.rowcount == 0:
                log.info("attempt_not_expired_or_active")
                continue

            run_row = (
                await session.execute(text(SQL_SELECT_RUN_FOR_UPDATE), {"run_id": run_id})
            ).mappings().first()
            if not run_row:
                log.error("run_missing_for_attempt")
                continue

            if run_row["status"] in {
                RunStatus.SUCCEEDED.value,
                RunStatus.FAILED.value,
                RunStatus.CANCELED.value,
            }:
                log.info("run_terminal_skip", run_status=run_row["status"])
                continue

            if run_row["attempt_count"] < run_row["max_attempts"]:
                retry_delay = _retry_delay_seconds(run_row["attempt_count"])
                await session.execute(
                    text(SQL_SET_RUN_REQUEUED),
                    {
                        "run_id": run_id,
                        "retry_delay": retry_delay,
                        "failure_reason": loss_reason,
                    },
                )
                log.info("run_requeued", retry_delay=retry_delay, failure_reason=loss_reason)
            else:
                await session.execute(
                    text(SQL_SET_RUN_FAILED),
                    {"run_id": run_id, "failure_reason": loss_reason},
                )
                log.info("run_failed_retry_exhausted", failure_reason=loss_reason)
