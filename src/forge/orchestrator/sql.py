SQL_ADVISORY_LOCK = """
SELECT pg_advisory_xact_lock(hashtext(:lock_key));
"""

SQL_INSERT_JOB = """
INSERT INTO jobs (id, repo, commit_sha, ref, pr_number, job_type)
VALUES (:id, :repo, :commit_sha, :ref, :pr_number, :job_type)
ON CONFLICT (repo, commit_sha, job_type) DO NOTHING;
"""

SQL_SELECT_JOB_BY_IDENTITY = """
SELECT id, repo, commit_sha, ref, pr_number, job_type, created_at, latest_run_id
FROM jobs
WHERE repo = :repo AND commit_sha = :commit_sha AND job_type = :job_type;
"""

SQL_SELECT_JOB_BY_ID = """
SELECT id, repo, commit_sha, ref, pr_number, job_type, created_at, latest_run_id
FROM jobs
WHERE id = :job_id;
"""

SQL_INSERT_RUN = """
INSERT INTO runs (
  id, job_id, status, queued_at, attempt_count, max_attempts,
  next_retry_at, cancel_requested_at, exec, failure_reason
) VALUES (
  :id, :job_id, :status, now(), 0, :max_attempts,
  now(), NULL, :exec, NULL
)
RETURNING id, job_id, status, queued_at, started_at, finished_at,
          attempt_count, max_attempts, next_retry_at, cancel_requested_at,
          exec, failure_reason;
"""

SQL_UPDATE_JOB_LATEST_RUN = """
UPDATE jobs SET latest_run_id = :run_id WHERE id = :job_id;
"""

SQL_SELECT_RUN_BY_ID = """
SELECT id, job_id, status, queued_at, started_at, finished_at,
       attempt_count, max_attempts, next_retry_at, cancel_requested_at,
       exec, failure_reason
FROM runs
WHERE id = :run_id;
"""

SQL_SELECT_RUNS_FOR_JOB = """
SELECT id, job_id, status, queued_at, started_at, finished_at,
       attempt_count, max_attempts, next_retry_at, cancel_requested_at,
       exec, failure_reason
FROM runs
WHERE job_id = :job_id
ORDER BY queued_at DESC;
"""

SQL_SELECT_RUN_BY_ID_FOR_UPDATE = """
SELECT id, job_id, status, queued_at, started_at, finished_at,
       attempt_count, max_attempts, next_retry_at, cancel_requested_at,
       exec, failure_reason
FROM runs
WHERE id = :run_id
FOR UPDATE;
"""

SQL_SELECT_LATEST_RUN_FOR_JOB = """
SELECT id, job_id, status, queued_at, started_at, finished_at,
       attempt_count, max_attempts, next_retry_at, cancel_requested_at,
       exec, failure_reason
FROM runs
WHERE job_id = :job_id
ORDER BY queued_at DESC
LIMIT 1;
"""

SQL_SELECT_RUN_FOR_LEASE = """
SELECT r.id, r.job_id, r.status, r.queued_at, r.started_at, r.finished_at,
       r.attempt_count, r.max_attempts, r.next_retry_at, r.cancel_requested_at,
       r.exec, r.failure_reason
FROM runs r
WHERE r.status = 'queued'
  AND r.next_retry_at <= now()
  AND r.cancel_requested_at IS NULL
  AND r.attempt_count < r.max_attempts
  AND NOT EXISTS (
    SELECT 1 FROM attempts a
    WHERE a.run_id = r.id AND a.status IN ('leased','running')
  )
ORDER BY r.queued_at
FOR UPDATE SKIP LOCKED
LIMIT 1;
"""

SQL_INSERT_ATTEMPT = """
INSERT INTO attempts (
  id, run_id, seq, status, worker_id,
  lease_expires_at, last_heartbeat_at,
  started_at, finished_at,
  exit_code, failure_reason, log_uri, artifact_uri
) VALUES (
  :id, :run_id, :seq, :status, :worker_id,
  now() + (:lease_ttl * interval '1 second'), now(),
  NULL, NULL,
  NULL, NULL, NULL, NULL
)
RETURNING id, run_id, seq, status, worker_id, lease_expires_at, last_heartbeat_at,
          started_at, finished_at, exit_code, failure_reason, log_uri, artifact_uri;
"""

SQL_INCREMENT_RUN_ATTEMPT_COUNT = """
UPDATE runs SET attempt_count = attempt_count + 1 WHERE id = :run_id;
"""

SQL_SELECT_ACTIVE_ATTEMPT = """
SELECT id, run_id, seq, status, worker_id, lease_expires_at, last_heartbeat_at,
       started_at, finished_at, exit_code, failure_reason, log_uri, artifact_uri
FROM attempts
WHERE run_id = :run_id AND status IN ('leased','running')
LIMIT 1;
"""

SQL_SELECT_ATTEMPT_BY_ID_FOR_UPDATE = """
SELECT a.id, a.run_id, a.seq, a.status, a.worker_id, a.lease_expires_at, a.last_heartbeat_at,
       a.started_at, a.finished_at, a.exit_code, a.failure_reason, a.log_uri, a.artifact_uri,
       r.status AS run_status, r.cancel_requested_at
FROM attempts a
JOIN runs r ON r.id = a.run_id
WHERE a.id = :attempt_id
FOR UPDATE;
"""

SQL_UPDATE_ATTEMPT_HEARTBEAT = """
UPDATE attempts
SET last_heartbeat_at = now(),
    lease_expires_at = now() + (:lease_ttl * interval '1 second')
WHERE id = :attempt_id AND lease_expires_at >= now();
"""

SQL_TRANSITION_ATTEMPT_TO_RUNNING = """
UPDATE attempts
SET status = 'running', started_at = now()
WHERE id = :attempt_id AND status = 'leased';
"""

SQL_SET_RUN_RUNNING = """
UPDATE runs
SET status = 'running', started_at = COALESCE(started_at, now())
WHERE id = :run_id AND status = 'queued';
"""

SQL_SET_RUN_CANCELED = """
UPDATE runs
SET status = 'canceled', finished_at = now(), failure_reason = NULL
WHERE id = :run_id;
"""

SQL_SET_RUN_REQUEUED = """
UPDATE runs
SET status = 'queued',
    queued_at = now(),
    started_at = NULL,
    finished_at = NULL,
    next_retry_at = now() + (:retry_delay * interval '1 second'),
    failure_reason = :failure_reason
WHERE id = :run_id;
"""

SQL_SET_RUN_TERMINAL = """
UPDATE runs
SET status = :status,
    finished_at = now(),
    failure_reason = :failure_reason
WHERE id = :run_id;
"""

SQL_RESET_RUN_FOR_RETRY = """
UPDATE runs
SET status = 'queued',
    queued_at = now(),
    started_at = NULL,
    finished_at = NULL,
    next_retry_at = now(),
    cancel_requested_at = NULL,
    failure_reason = NULL,
    max_attempts = :max_attempts
WHERE id = :run_id;
"""

SQL_MARK_CANCEL_REQUESTED = """
UPDATE runs
SET cancel_requested_at = now()
WHERE id = :run_id;
"""

SQL_UPDATE_ATTEMPT_COMPLETE = """
UPDATE attempts
SET status = :status,
    finished_at = now(),
    exit_code = :exit_code,
    failure_reason = :failure_reason,
    log_uri = :log_uri,
    artifact_uri = :artifact_uri
WHERE id = :attempt_id;
"""

SQL_SELECT_ATTEMPTS_FOR_RUN = """
SELECT id, run_id, seq, status, worker_id, lease_expires_at, last_heartbeat_at,
       started_at, finished_at, exit_code, failure_reason, log_uri, artifact_uri
FROM attempts
WHERE run_id = :run_id
ORDER BY seq ASC;
"""

SQL_SELECT_ATTEMPT_LOG_URI = """
SELECT log_uri FROM attempts WHERE id = :attempt_id;
"""
