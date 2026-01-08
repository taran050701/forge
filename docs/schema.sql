-- Forge schema (v1)

CREATE TABLE jobs (
  id            TEXT PRIMARY KEY,
  repo          TEXT NOT NULL,
  commit_sha    TEXT NOT NULL,
  ref           TEXT NOT NULL,
  pr_number     INT,
  job_type      TEXT NOT NULL,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  latest_run_id TEXT
);

CREATE UNIQUE INDEX jobs_identity_idx ON jobs(repo, commit_sha, job_type);

CREATE TABLE runs (
  id                  TEXT PRIMARY KEY,
  job_id              TEXT NOT NULL REFERENCES jobs(id),
  status              TEXT NOT NULL CHECK (status IN ('queued','running','succeeded','failed','canceled')),
  queued_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
  started_at          TIMESTAMPTZ,
  finished_at         TIMESTAMPTZ,
  attempt_count       INT NOT NULL DEFAULT 0,
  max_attempts        INT NOT NULL DEFAULT 3,
  next_retry_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
  cancel_requested_at TIMESTAMPTZ,
  exec                JSONB NOT NULL,
  failure_reason      TEXT
);

CREATE INDEX runs_queue_idx ON runs(status, next_retry_at, queued_at);
CREATE INDEX runs_job_idx ON runs(job_id);

CREATE TABLE attempts (
  id                TEXT PRIMARY KEY,
  run_id            TEXT NOT NULL REFERENCES runs(id),
  seq               INT NOT NULL,
  status            TEXT NOT NULL CHECK (status IN ('leased','running','succeeded','failed','canceled','lost')),
  worker_id         TEXT NOT NULL,
  lease_expires_at  TIMESTAMPTZ NOT NULL,
  last_heartbeat_at TIMESTAMPTZ NOT NULL,
  started_at        TIMESTAMPTZ,
  finished_at       TIMESTAMPTZ,
  exit_code         INT,
  failure_reason    TEXT,
  log_uri           TEXT,
  artifact_uri      TEXT
);

CREATE UNIQUE INDEX attempts_seq_idx ON attempts(run_id, seq);

-- Enforce single active attempt per run.
CREATE UNIQUE INDEX attempts_active_one
  ON attempts(run_id)
  WHERE status IN ('leased','running');

CREATE INDEX attempts_lease_idx ON attempts(lease_expires_at);

-- Advisory lock for idempotency
-- SELECT pg_advisory_xact_lock(hashtext(repo || '|' || commit_sha || '|' || job_type));
