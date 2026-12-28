"""Receive traces from the SDK and read them back."""

import base64
import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal, Self

from fastapi import APIRouter, HTTPException, Query
from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    StringConstraints,
    model_validator,
)
from sqlalchemy import ColumnElement, and_, case, delete, func, insert, or_, select, tuple_
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.dependencies import DbSession, IngestKey, Limiter, ManagedProject
from app.evaluation.criteria import TaskKey
from app.evaluation.engine import Verdict
from app.evaluations import EvaluationOut, evaluate_run, evaluation_history
from app.models import Event, Project, Run
from app.projects import Name
from app.redaction import clean_json, clean_text
from app.storage import MAX_RUN_BYTES, require_free_space, require_user_quota, size_of

logger = logging.getLogger(__name__)

RETENTION = timedelta(days=30)
DEMO_RETENTION = timedelta(days=7)
ABANDONED_AFTER = timedelta(minutes=15)
MAX_RUNS_PER_PROJECT = 2_000
MAX_EVENTS_PER_RUN = 5_000
MAX_EVENTS_PER_BATCH = 100
MAX_TEXT = 16_000  # characters, for each text or JSON field

ingest = APIRouter(prefix="/runs", tags=["ingestion"])
read = APIRouter(prefix="/projects/{project_id}/runs", tags=["runs"])


def plausible_time(value: datetime) -> datetime:
    if not 2000 <= value.year <= 2100:
        raise ValueError("must be between the years 2000 and 2100")
    return value


# Long text is shortened, not rejected: losing a whole batch over one large output would be worse.
Text = Annotated[str, AfterValidator(lambda v: clean_text(v, MAX_TEXT))]
Label = Annotated[
    str, StringConstraints(min_length=1), AfterValidator(lambda v: clean_text(v, 200))
]
Json = Annotated[JsonValue, AfterValidator(lambda v: clean_json(v, MAX_TEXT))]
Time = Annotated[AwareDatetime, AfterValidator(plausible_time)]
Milliseconds = Annotated[float, Field(ge=0, le=1e10, allow_inf_nan=False)]
Count = Annotated[int, Field(ge=0, le=2_000_000_000)]


# --- what the SDK sends


class NewRun(BaseModel):
    id: uuid.UUID
    task: Text
    task_key: TaskKey | None = None
    agent_name: Annotated[Name, AfterValidator(lambda v: clean_text(v, 100))]
    agent_config: Json = Field(default_factory=dict)
    started_at: Time


class StepStarted(BaseModel):
    type: Literal["step_started"]
    event_id: uuid.UUID
    sequence: int = Field(ge=1, le=MAX_EVENTS_PER_RUN)
    step_id: uuid.UUID
    parent_step_id: uuid.UUID | None = None
    kind: Literal["step", "tool", "model"]
    name: Label
    occurred_at: Time
    input: Json = None


class StepFinished(StepStarted):
    type: Literal["step_finished"]  # type: ignore[assignment]
    status: Literal["ok", "error"]
    output: Json = None
    error: Text | None = None
    duration_ms: Milliseconds


class EventBatch(BaseModel):
    events: list[Annotated[StepStarted | StepFinished, Field(discriminator="type")]] = Field(
        min_length=1, max_length=MAX_EVENTS_PER_BATCH
    )

    @model_validator(mode="after")
    def no_repeats(self) -> Self:
        for field in ("event_id", "sequence"):
            if len({getattr(event, field) for event in self.events}) != len(self.events):
                raise ValueError(f"{field} must be unique within a batch")
        return self


class FinishRun(BaseModel):
    status: Literal["succeeded", "failed"]
    final_response: Text | None = None
    error: Text | None = None
    finished_at: Time
    duration_ms: Milliseconds
    last_sequence: Count
    dropped_events: Count = 0


# --- what the API returns


class RunSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    task: str
    task_key: str | None
    agent_name: str
    status: str  # the agent's own claim, or "abandoned"
    verdict: Verdict | None  # what the evidence shows; None until the run is evaluated
    started_at: datetime
    finished_at: datetime | None
    duration_ms: float | None
    trace_complete: bool | None


class RunPage(BaseModel):
    runs: list[RunSummary]
    next_cursor: str | None


class EventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    event_id: uuid.UUID
    sequence: int
    type: str
    step_id: uuid.UUID
    parent_step_id: uuid.UUID | None
    kind: str
    name: str
    occurred_at: datetime
    input: Any
    output: Any
    status: str | None
    error: str | None
    duration_ms: float | None


class RunDetail(RunSummary):
    agent_config: Any
    final_response: str | None
    error: str | None
    dropped_events: int | None
    last_sequence: int | None  # shows events lost at the end
    events: list[EventOut]


class Accepted(BaseModel):
    accepted: int
    duplicates: int


def is_abandoned() -> ColumnElement[bool]:
    """Still "running", but silent for so long that the agent probably crashed."""
    cutoff = datetime.now(UTC) - ABANDONED_AFTER
    return and_(Run.reported_status == "running", Run.last_activity_at < cutoff)


def displayed_status() -> ColumnElement[str]:
    return case((is_abandoned(), "abandoned"), else_=Run.reported_status)


def summary_fields(run: Run, status: str) -> dict[str, Any]:
    fields = {name: getattr(run, name) for name in RunSummary.model_fields if name != "status"}
    return {**fields, "status": status}


# --- ingestion


def delete_expired_runs(db: Session) -> None:
    """Remove a few expired runs each time a run starts, so no scheduler is needed."""
    expired = (
        select(Run.id)
        .where(Run.expires_at < datetime.now(UTC), Run.benchmark_id.is_(None))
        .limit(20)
        .with_for_update(skip_locked=True)
    )
    db.execute(delete(Run).where(Run.id.in_(expired)))


def locked_run(db: Session, run_id: uuid.UUID, project_id: uuid.UUID) -> Run:
    """Lock the run, so a batch and a finish request cannot interleave."""
    run = db.scalar(
        select(Run).where(Run.id == run_id, Run.project_id == project_id).with_for_update()
    )
    if run is None:
        raise HTTPException(404, "Run not found.")
    return run


@ingest.post("", status_code=201)
def register_run(body: NewRun, key: IngestKey, db: DbSession) -> dict[str, uuid.UUID]:
    """Safe to repeat: registering the same run again changes nothing."""
    if db.get(Run, body.id) is None:
        delete_expired_runs(db)
        count = db.scalar(select(func.count()).where(Run.project_id == key.project_id)) or 0
        if count >= MAX_RUNS_PER_PROJECT:
            raise HTTPException(409, "This project has reached its limit of stored runs.")
        require_user_quota(db, key.project_id)
        require_free_space(db)
        is_demo = db.scalar(select(Project.is_demo).where(Project.id == key.project_id))
        fields = body.model_dump()
        values = {
            **fields,
            "stored_bytes": size_of(fields),
            "project_id": key.project_id,
            "expires_at": datetime.now(UTC) + (DEMO_RETENTION if is_demo else RETENTION),
        }
        db.execute(pg_insert(Run).values(values).on_conflict_do_nothing(index_elements=["id"]))
        db.commit()
    owner = db.scalar(select(Run.project_id).where(Run.id == body.id))
    if owner != key.project_id:
        raise HTTPException(409, "This run ID is already in use.")
    return {"id": body.id}


@ingest.post("/{run_id}/events")
def add_events(run_id: uuid.UUID, body: EventBatch, key: IngestKey, db: DbSession) -> Accepted:
    """Safe to repeat: events that are already stored are counted and ignored."""
    run = locked_run(db, run_id, key.project_id)
    ids = [event.event_id for event in body.events]
    stored = set(
        db.scalars(select(Event.event_id).where(Event.run_id == run_id, Event.event_id.in_(ids)))
    )
    new = [event for event in body.events if event.event_id not in stored]
    if new:
        if run.reported_status != "running":
            raise HTTPException(409, "This run is finished and can no longer change.")
        sequences = [event.sequence for event in new]
        if db.scalar(
            select(Event.sequence)
            .where(Event.run_id == run_id, Event.sequence.in_(sequences))
            .limit(1)
        ):
            raise HTTPException(409, "A different event already uses one of these sequences.")
        empty = {"output": None, "status": None, "error": None, "duration_ms": None}
        rows = [{**empty, **e.model_dump(), "run_id": run_id} for e in new]
        # A refused batch becomes a visible gap in the trace, and the run can still finish.
        size = size_of(rows)
        if run.stored_bytes + size > MAX_RUN_BYTES:
            raise HTTPException(413, "This run has reached its storage limit.")
        require_user_quota(db, key.project_id)
        db.execute(insert(Event), rows)
        run.stored_bytes += size
        run.last_activity_at = datetime.now(UTC)
        db.commit()
    return Accepted(accepted=len(new), duplicates=len(stored))


@ingest.post("/{run_id}/finish")
def finish_run(
    run_id: uuid.UUID, body: FinishRun, key: IngestKey, db: DbSession
) -> dict[str, bool]:
    """Safe to repeat with the same result. After this, the run cannot change."""
    run = locked_run(db, run_id, key.project_id)
    if run.reported_status == "running":
        received, highest = db.execute(
            select(func.count(), func.coalesce(func.max(Event.sequence), 0)).where(
                Event.run_id == run_id
            )
        ).one()
        # Sequences are unique and start at 1, so equal totals mean there are no gaps.
        run.trace_complete = body.dropped_events == 0 and (
            received == highest == body.last_sequence
        )
        run.reported_status = body.status
        for field in ("final_response", "error", "finished_at", "duration_ms"):
            setattr(run, field, getattr(body, field))
        run.stored_bytes += size_of([body.final_response, body.error])
        run.last_sequence, run.dropped_events = body.last_sequence, body.dropped_events
        run.last_activity_at = datetime.now(UTC)
        db.commit()
    elif (run.reported_status, run.last_sequence) != (body.status, body.last_sequence):
        raise HTTPException(409, "This run already finished with a different result.")
    trace_complete = bool(run.trace_complete)
    if run.verdict is None:
        evaluate_finished_run(db, run_id, key.project_id)
    # The verdict is not returned: an agent should not be able to adjust itself to its grade.
    return {"trace_complete": trace_complete}


def evaluate_finished_run(db: Session, run_id: uuid.UUID, project_id: uuid.UUID) -> None:
    """The result is already saved, so a problem here must not make the SDK report data loss."""
    try:
        run = locked_run(db, run_id, project_id)
        if run.verdict is None:
            evaluate_run(db, run)
    except Exception:
        db.rollback()
        logger.exception("Could not evaluate run %s", run_id)


# --- reading


def encode_cursor(run: Run) -> str:
    return base64.urlsafe_b64encode(f"{run.started_at.isoformat()}|{run.id}".encode()).decode()


def decode_cursor(cursor: str) -> tuple[datetime, uuid.UUID]:
    try:
        started_at, run_id = base64.urlsafe_b64decode(cursor).decode().split("|")
        moment = plausible_time(datetime.fromisoformat(started_at))
        if moment.tzinfo is None:
            raise ValueError("missing time zone")
        return moment, uuid.UUID(run_id)
    except ValueError:
        raise HTTPException(422, "Invalid cursor.") from None


@read.get("")
def list_runs(
    project: ManagedProject,
    db: DbSession,
    status: Literal["running", "abandoned", "succeeded", "failed"] | None = None,
    verdict: Verdict | None = None,
    task_key: TaskKey | None = None,
    search: Annotated[str | None, Query(max_length=200)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    cursor: str | None = None,
) -> RunPage:
    """Newest first. Pass "next_cursor" back as "cursor" to get the next page."""
    query = select(Run, displayed_status()).where(Run.project_id == project.id)
    if status:
        query = query.where(displayed_status() == status)
    if verdict:
        query = query.where(Run.verdict == verdict.value)
    if task_key:
        query = query.where(Run.task_key == task_key)
    if search and (words := search.replace("\x00", "")):
        query = query.where(
            or_(
                Run.task.icontains(words, autoescape=True),
                Run.agent_name.icontains(words, autoescape=True),
            )
        )
    if cursor:
        query = query.where(tuple_(Run.started_at, Run.id) < tuple_(*decode_cursor(cursor)))
    # Fetch one extra row to learn whether another page exists.
    rows = db.execute(query.order_by(Run.started_at.desc(), Run.id.desc()).limit(limit + 1)).all()
    page = rows[:limit]
    return RunPage(
        runs=[RunSummary(**summary_fields(run, shown)) for run, shown in page],
        next_cursor=encode_cursor(page[-1][0]) if len(rows) > limit else None,
    )


@read.get("/{run_id}")
def get_run(run_id: uuid.UUID, project: ManagedProject, db: DbSession) -> RunDetail:
    row = db.execute(
        select(Run, displayed_status()).where(Run.id == run_id, Run.project_id == project.id)
    ).one_or_none()
    if row is None:
        raise HTTPException(404, "Run not found.")
    run, status = row
    events = db.scalars(select(Event).where(Event.run_id == run_id).order_by(Event.sequence))
    return RunDetail(
        **summary_fields(run, status),
        agent_config=run.agent_config,
        final_response=run.final_response,
        error=run.error,
        dropped_events=run.dropped_events,
        last_sequence=run.last_sequence,
        events=[EventOut.model_validate(event) for event in events],
    )


@read.post("/{run_id}/evaluations")
def evaluate_again(
    run_id: uuid.UUID, project: ManagedProject, db: DbSession, limiter: Limiter
) -> EvaluationOut:
    """Use the current criteria. If nothing changed, return the existing evaluation."""
    # The most expensive request, so it has a lower limit than the others.
    limiter.check("evaluate", str(project.owner_id), limit=60, seconds=60)
    run = locked_run(db, run_id, project.id)
    still_active = select(Run.id).where(
        Run.id == run_id, Run.reported_status == "running", ~is_abandoned()
    )
    if db.scalar(still_active):
        raise HTTPException(409, "This run is still in progress.")
    require_user_quota(db, project.id)
    require_free_space(db)
    return EvaluationOut.of(evaluate_run(db, run))


@read.get("/{run_id}/evaluations")
def list_evaluations(
    run_id: uuid.UUID, project: ManagedProject, db: DbSession
) -> list[EvaluationOut]:
    """Every evaluation of this run, newest first."""
    if db.scalar(select(Run.id).where(Run.id == run_id, Run.project_id == project.id)) is None:
        raise HTTPException(404, "Run not found.")
    return [EvaluationOut.of(record) for record in evaluation_history(db, run_id)]
