"""initial schema

Revision ID: 0001_initial_schema
Revises: 
Create Date: 2025-01-01 00:00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0001_initial_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "jobs",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("repo", sa.Text(), nullable=False),
        sa.Column("commit_sha", sa.Text(), nullable=False),
        sa.Column("ref", sa.Text(), nullable=False),
        sa.Column("pr_number", sa.Integer(), nullable=True),
        sa.Column("job_type", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("latest_run_id", sa.Text(), nullable=True),
        sa.UniqueConstraint("repo", "commit_sha", "job_type", name="jobs_identity_uniq"),
    )

    op.create_table(
        "runs",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("job_id", sa.Text(), sa.ForeignKey("jobs.id"), nullable=False),
        sa.Column(
            "status",
            sa.Text(),
            sa.CheckConstraint(
                "status IN ('queued','running','succeeded','failed','canceled')",
                name="runs_status_check",
            ),
            nullable=False,
        ),
        sa.Column(
            "queued_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("attempt_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("max_attempts", sa.Integer(), server_default="3", nullable=False),
        sa.Column(
            "next_retry_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("cancel_requested_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("exec", JSONB(), nullable=False),
        sa.Column("failure_reason", sa.Text(), nullable=True),
    )

    op.create_index("runs_queue_idx", "runs", ["status", "next_retry_at", "queued_at"])
    op.create_index("runs_job_idx", "runs", ["job_id"])

    op.create_table(
        "attempts",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("run_id", sa.Text(), sa.ForeignKey("runs.id"), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column(
            "status",
            sa.Text(),
            sa.CheckConstraint(
                "status IN ('leased','running','succeeded','failed','canceled','lost')",
                name="attempts_status_check",
            ),
            nullable=False,
        ),
        sa.Column("worker_id", sa.Text(), nullable=False),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_heartbeat_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("exit_code", sa.Integer(), nullable=True),
        sa.Column("failure_reason", sa.Text(), nullable=True),
        sa.Column("log_uri", sa.Text(), nullable=True),
        sa.Column("artifact_uri", sa.Text(), nullable=True),
        sa.UniqueConstraint("run_id", "seq", name="attempts_run_seq_uniq"),
    )

    op.create_index("attempts_lease_idx", "attempts", ["lease_expires_at"])
    op.create_index(
        "attempts_active_one",
        "attempts",
        ["run_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('leased','running')"),
    )


def downgrade() -> None:
    op.drop_index("attempts_active_one", table_name="attempts")
    op.drop_index("attempts_lease_idx", table_name="attempts")
    op.drop_table("attempts")

    op.drop_index("runs_job_idx", table_name="runs")
    op.drop_index("runs_queue_idx", table_name="runs")
    op.drop_table("runs")

    op.drop_table("jobs")
