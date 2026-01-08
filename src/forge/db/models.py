from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class Job(Base):
    __tablename__ = "jobs"

    id: Mapped[str] = mapped_column(sa.Text, primary_key=True)
    repo: Mapped[str] = mapped_column(sa.Text, nullable=False)
    commit_sha: Mapped[str] = mapped_column(sa.Text, nullable=False)
    ref: Mapped[str] = mapped_column(sa.Text, nullable=False)
    pr_number: Mapped[int | None] = mapped_column(sa.Integer, nullable=True)
    job_type: Mapped[str] = mapped_column(sa.Text, nullable=False)
    created_at: Mapped[sa.DateTime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
    )
    latest_run_id: Mapped[str | None] = mapped_column(sa.Text, nullable=True)

    runs: Mapped[list["Run"]] = relationship("Run", back_populates="job")

    __table_args__ = (
        sa.UniqueConstraint("repo", "commit_sha", "job_type", name="jobs_identity_uniq"),
    )


class Run(Base):
    __tablename__ = "runs"

    id: Mapped[str] = mapped_column(sa.Text, primary_key=True)
    job_id: Mapped[str] = mapped_column(sa.Text, sa.ForeignKey("jobs.id"), nullable=False)
    status: Mapped[str] = mapped_column(
        sa.Text,
        sa.CheckConstraint(
            "status IN ('queued','running','succeeded','failed','canceled')",
            name="runs_status_check",
        ),
        nullable=False,
    )
    queued_at: Mapped[sa.DateTime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
    )
    started_at: Mapped[sa.DateTime | None] = mapped_column(sa.DateTime(timezone=True))
    finished_at: Mapped[sa.DateTime | None] = mapped_column(sa.DateTime(timezone=True))
    attempt_count: Mapped[int] = mapped_column(sa.Integer, server_default="0", nullable=False)
    max_attempts: Mapped[int] = mapped_column(sa.Integer, server_default="3", nullable=False)
    next_retry_at: Mapped[sa.DateTime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
    )
    cancel_requested_at: Mapped[sa.DateTime | None] = mapped_column(sa.DateTime(timezone=True))
    exec: Mapped[dict] = mapped_column(JSONB, nullable=False)
    failure_reason: Mapped[str | None] = mapped_column(sa.Text)

    job: Mapped[Job] = relationship("Job", back_populates="runs")
    attempts: Mapped[list["Attempt"]] = relationship("Attempt", back_populates="run")

    __table_args__ = (
        sa.Index("runs_queue_idx", "status", "next_retry_at", "queued_at"),
        sa.Index("runs_job_idx", "job_id"),
    )


class Attempt(Base):
    __tablename__ = "attempts"

    id: Mapped[str] = mapped_column(sa.Text, primary_key=True)
    run_id: Mapped[str] = mapped_column(sa.Text, sa.ForeignKey("runs.id"), nullable=False)
    seq: Mapped[int] = mapped_column(sa.Integer, nullable=False)
    status: Mapped[str] = mapped_column(
        sa.Text,
        sa.CheckConstraint(
            "status IN ('leased','running','succeeded','failed','canceled','lost')",
            name="attempts_status_check",
        ),
        nullable=False,
    )
    worker_id: Mapped[str] = mapped_column(sa.Text, nullable=False)
    lease_expires_at: Mapped[sa.DateTime] = mapped_column(sa.DateTime(timezone=True), nullable=False)
    last_heartbeat_at: Mapped[sa.DateTime] = mapped_column(sa.DateTime(timezone=True), nullable=False)
    started_at: Mapped[sa.DateTime | None] = mapped_column(sa.DateTime(timezone=True))
    finished_at: Mapped[sa.DateTime | None] = mapped_column(sa.DateTime(timezone=True))
    exit_code: Mapped[int | None] = mapped_column(sa.Integer)
    failure_reason: Mapped[str | None] = mapped_column(sa.Text)
    log_uri: Mapped[str | None] = mapped_column(sa.Text)
    artifact_uri: Mapped[str | None] = mapped_column(sa.Text)

    run: Mapped[Run] = relationship("Run", back_populates="attempts")

    __table_args__ = (
        sa.UniqueConstraint("run_id", "seq", name="attempts_run_seq_uniq"),
        sa.Index("attempts_lease_idx", "lease_expires_at"),
        sa.Index(
            "attempts_active_one",
            "run_id",
            unique=True,
            postgresql_where=sa.text("status IN ('leased','running')"),
        ),
    )
