"""Database tables."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    MetaData,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    # Predictable constraint names let later migrations change them safely.
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(table_name)s_%(column_0_N_name)s",
            "uq": "uq_%(table_name)s_%(column_0_N_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
            "pk": "pk_%(table_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
        }
    )


class User(Base):
    __tablename__ = "users"
    # Ada@example.com and ada@example.com are the same account.
    __table_args__ = (Index("uq_users_email_lower", text("lower(email)"), unique=True),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(320))
    password_hash: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class LoginSession(Base):
    """One login on one browser. Revoking it ends every token that belongs to it."""

    __tablename__ = "sessions"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_reason: Mapped[str | None] = mapped_column(String(20))


class RefreshToken(Base):
    """Used tokens are kept, because seeing one again means it may have been stolen."""

    __tablename__ = "refresh_tokens"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    session_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("sessions.id", ondelete="CASCADE"), index=True
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Project(Base):
    """The ownership boundary: every run will belong to exactly one project."""

    __tablename__ = "projects"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(100))
    is_demo: Mapped[bool] = mapped_column(server_default=text("false"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ApiKey(Base):
    """A key for the SDK. Only its hash is stored, so a lost key cannot be recovered."""

    __tablename__ = "api_keys"
    __table_args__ = (CheckConstraint("scope IN ('ingest', 'manage')", name="scope"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(100))
    scope: Mapped[str] = mapped_column(String(10))
    key_hash: Mapped[str] = mapped_column(String(64), unique=True)
    prefix: Mapped[str] = mapped_column(String(12))  # helps the owner recognise a key
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Benchmark(Base):
    """One comparison of agents. Its runs are ordinary runs that also have a check result."""

    __tablename__ = "benchmarks"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    code_version: Mapped[str] = mapped_column(String(100))
    environment: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Run(Base):
    """One agent execution. "reported_status" is only what the agent claims."""

    __tablename__ = "runs"
    __table_args__ = (
        CheckConstraint("reported_status IN ('running', 'succeeded', 'failed')", name="status"),
        CheckConstraint("(benchmark_id IS NULL) = (completed IS NULL)", name="benchmark"),
        Index(None, "project_id", "started_at", "id"),
        Index(None, "project_id", "task_key"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)  # chosen by the SDK
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    task: Mapped[str]
    task_key: Mapped[str | None] = mapped_column(String(100))  # links the run to its criteria
    agent_name: Mapped[str] = mapped_column(String(100))
    agent_config: Mapped[Any] = mapped_column(JSONB)
    reported_status: Mapped[str] = mapped_column(String(10), server_default="running")
    final_response: Mapped[str | None]
    error: Mapped[str | None]
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    duration_ms: Mapped[float | None]
    last_sequence: Mapped[int | None]  # how many events the SDK says it created
    dropped_events: Mapped[int | None]
    trace_complete: Mapped[bool | None]  # known once the run finishes
    verdict: Mapped[str | None] = mapped_column(String(12))  # copied from the latest evaluation
    stored_bytes: Mapped[int] = mapped_column(server_default=text("0"))  # see storage.py
    last_activity_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    # Ignored while the run belongs to a benchmark, which would otherwise lose its evidence.
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    benchmark_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("benchmarks.id", ondelete="CASCADE"), index=True
    )
    completed: Mapped[bool | None]  # what the benchmark's independent checker found


class Event(Base):
    """Append-only. "sequence" is the only ordering; clocks are for display."""

    __tablename__ = "events"
    __table_args__ = (
        UniqueConstraint("run_id", "sequence"),
        CheckConstraint("type IN ('step_started', 'step_finished')", name="type"),
    )

    run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("runs.id", ondelete="CASCADE"), primary_key=True
    )
    event_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    sequence: Mapped[int]
    type: Mapped[str] = mapped_column(String(20))
    step_id: Mapped[uuid.UUID]
    parent_step_id: Mapped[uuid.UUID | None]  # not a foreign key: a child may arrive first
    kind: Mapped[str] = mapped_column(String(10))
    name: Mapped[str] = mapped_column(String(220))
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    input: Mapped[Any] = mapped_column(JSONB(none_as_null=True), nullable=True)
    output: Mapped[Any] = mapped_column(JSONB(none_as_null=True), nullable=True)
    status: Mapped[str | None] = mapped_column(String(10))
    error: Mapped[str | None]
    duration_ms: Mapped[float | None]


class CriteriaVersion(Base):
    """Append-only. Editing criteria adds a version, so old verdicts can still be explained."""

    __tablename__ = "criteria"
    __table_args__ = (UniqueConstraint("project_id", "task_key", "version"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    task_key: Mapped[str] = mapped_column(String(100))
    version: Mapped[int]
    definition: Mapped[Any] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class EvaluationRecord(Base):
    """Append-only. Evaluating a run again adds a row and never changes an earlier one."""

    __tablename__ = "evaluations"
    __table_args__ = (
        UniqueConstraint("run_id", "number"),
        CheckConstraint(
            "verdict IN ('verified', 'unsupported', 'failed', 'unverified')", name="verdict"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"))
    number: Mapped[int]  # 1, 2, 3... for each run
    verdict: Mapped[str] = mapped_column(String(12))
    reason: Mapped[str]
    reported_status: Mapped[str] = mapped_column(String(10))  # the agent's claim at that moment
    criteria_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("criteria.id"), index=True)
    engine_version: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    criteria: Mapped[CriteriaVersion | None] = relationship()
    findings: Mapped[list["FindingRecord"]] = relationship(order_by="FindingRecord.position")


class FindingRecord(Base):
    __tablename__ = "findings"

    evaluation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("evaluations.id", ondelete="CASCADE"), primary_key=True
    )
    position: Mapped[int] = mapped_column(primary_key=True)
    rule: Mapped[str] = mapped_column(String(50))
    severity: Mapped[str] = mapped_column(String(10))
    effect: Mapped[str] = mapped_column(String(20))
    message: Mapped[str]
    events: Mapped[Any] = mapped_column(JSONB)  # [{"event_id": ..., "sequence": ...}]
