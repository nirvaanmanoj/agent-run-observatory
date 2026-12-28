"""Store success criteria, evaluate runs and keep the history of both."""

import json
import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.orm import Session, selectinload

from app.dependencies import DbSession, ManagedProject
from app.evaluation.criteria import Criteria, TaskKey
from app.evaluation.engine import ENGINE_VERSION, Verdict, evaluate
from app.evaluation.trace import build_trace
from app.models import CriteriaVersion, EvaluationRecord, Event, FindingRecord, Project, Run
from app.storage import require_free_space, require_user_quota, size_of

MAX_CRITERIA_VERSIONS = 200  # per project
MAX_CRITERIA_BYTES = 30_000
MAX_EVALUATIONS_PER_RUN = 20

router = APIRouter(prefix="/projects/{project_id}/criteria", tags=["criteria"])


class CriteriaOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    task_key: str
    version: int
    definition: Any
    created_at: datetime


class EventRefOut(BaseModel):
    event_id: uuid.UUID
    sequence: int


class FindingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    rule: str
    severity: str
    effect: str
    message: str
    events: list[EventRefOut]


class EvaluationOut(BaseModel):
    number: int
    verdict: Verdict
    reason: str
    reported_status: str
    criteria_version: int | None
    engine_version: int
    created_at: datetime
    findings: list[FindingOut]

    @classmethod
    def of(cls, record: EvaluationRecord) -> "EvaluationOut":
        return cls(
            number=record.number,
            verdict=Verdict(record.verdict),
            reason=record.reason,
            reported_status=record.reported_status,
            criteria_version=record.criteria.version if record.criteria else None,
            engine_version=record.engine_version,
            created_at=record.created_at,
            findings=[FindingOut.model_validate(finding) for finding in record.findings],
        )


# --- criteria


def _as_text(definition: Any) -> str:  # noqa: ANN401 (any JSON value)
    """For comparing. Python treats 1 and True as equal, but they are different checks."""
    return json.dumps(definition, sort_keys=True)


def latest_criteria(db: Session, project_id: uuid.UUID, task_key: str) -> CriteriaVersion | None:
    return db.scalar(
        select(CriteriaVersion)
        .where(CriteriaVersion.project_id == project_id, CriteriaVersion.task_key == task_key)
        .order_by(CriteriaVersion.version.desc())
        .limit(1)
    )


@router.put("/{task_key}")
def save_criteria(
    task_key: TaskKey, body: Criteria, project: ManagedProject, db: DbSession
) -> CriteriaOut:
    """Add a new version. Saving the current definition again changes nothing."""
    # Lock the project, so two edits at once cannot take the same version number.
    db.execute(select(Project.id).where(Project.id == project.id).with_for_update(key_share=True))
    definition = body.model_dump(mode="json", exclude_none=True)
    if size_of(definition) > MAX_CRITERIA_BYTES:
        raise HTTPException(422, "These criteria are too large.")
    latest = latest_criteria(db, project.id, task_key)
    if latest and _as_text(latest.definition) == _as_text(definition):
        return CriteriaOut.model_validate(latest)
    count = select(func.count()).where(CriteriaVersion.project_id == project.id)
    if (db.scalar(count) or 0) >= MAX_CRITERIA_VERSIONS:
        raise HTTPException(409, "This project has reached its limit of criteria versions.")
    require_user_quota(db, project.id)
    require_free_space(db)
    created = CriteriaVersion(
        project_id=project.id,
        task_key=task_key,
        version=latest.version + 1 if latest else 1,
        definition=definition,
    )
    db.add(created)
    db.commit()
    return CriteriaOut.model_validate(created)


@router.get("")
def list_criteria(project: ManagedProject, db: DbSession) -> list[CriteriaOut]:
    """The current version for each kind of task."""
    current = db.scalars(
        select(CriteriaVersion)
        .where(CriteriaVersion.project_id == project.id)
        .ext(distinct_on(CriteriaVersion.task_key))
        .order_by(CriteriaVersion.task_key, CriteriaVersion.version.desc())
    )
    return [CriteriaOut.model_validate(criteria) for criteria in current]


@router.get("/{task_key}")
def get_criteria_history(
    task_key: TaskKey, project: ManagedProject, db: DbSession
) -> list[CriteriaOut]:
    """Every version, newest first."""
    versions = db.scalars(
        select(CriteriaVersion)
        .where(CriteriaVersion.project_id == project.id, CriteriaVersion.task_key == task_key)
        .order_by(CriteriaVersion.version.desc())
    ).all()
    if not versions:
        raise HTTPException(404, "No criteria exist for this task.")
    return [CriteriaOut.model_validate(criteria) for criteria in versions]


# --- evaluations


def evaluation_history(
    db: Session, run_id: uuid.UUID, limit: int = MAX_EVALUATIONS_PER_RUN
) -> list[EvaluationRecord]:
    """Newest first."""
    query = (
        select(EvaluationRecord)
        .where(EvaluationRecord.run_id == run_id)
        .options(selectinload(EvaluationRecord.findings), selectinload(EvaluationRecord.criteria))
        .order_by(EvaluationRecord.number.desc())
        .limit(limit)
    )
    return list(db.scalars(query))


def evaluate_run(db: Session, run: Run) -> EvaluationRecord:
    """Judge a locked run with the current criteria. Adds a row only if something changed."""
    criteria = latest_criteria(db, run.project_id, run.task_key) if run.task_key else None
    events = db.scalars(select(Event).where(Event.run_id == run.id)).all()
    trace = build_trace(
        events,
        reported_status=run.reported_status,
        duration_ms=run.duration_ms,
        complete=run.trace_complete,
        last_sequence=run.last_sequence,
        dropped_events=run.dropped_events,
    )
    definition = Criteria.model_validate(criteria.definition) if criteria else None
    result = evaluate(trace, definition)
    record = EvaluationRecord(
        run_id=run.id,
        number=1,
        verdict=result.verdict.value,
        reason=result.reason,
        reported_status=run.reported_status,
        criteria=criteria,
        engine_version=ENGINE_VERSION,
        findings=[
            FindingRecord(
                position=position,
                rule=finding.rule,
                severity=finding.severity.value,
                effect=finding.effect.value,
                message=finding.message,
                events=[
                    {"event_id": str(ref.event_id), "sequence": ref.sequence}
                    for ref in finding.events
                ],
            )
            for position, finding in enumerate(result.findings, start=1)
        ],
    )
    for latest in evaluation_history(db, run.id, limit=1):
        if _content(latest) == _content(record):
            return latest
        if latest.number >= MAX_EVALUATIONS_PER_RUN:
            raise HTTPException(409, "This run has reached its limit of evaluations.")
        record.number = latest.number + 1
    db.add(record)
    run.verdict = record.verdict
    run.stored_bytes += size_of([[f.message, f.events] for f in record.findings])
    db.commit()
    return record


def _content(record: EvaluationRecord) -> tuple[Any, ...]:
    criteria_id = record.criteria.id if record.criteria else None
    findings = [(f.rule, f.severity, f.effect, f.message, f.events) for f in record.findings]
    return (
        record.verdict,
        record.reason,
        record.reported_status,
        criteria_id,
        record.engine_version,
        findings,
    )
