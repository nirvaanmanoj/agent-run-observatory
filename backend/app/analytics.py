"""Totals for the dashboard. Counted in the database, so they always match the stored runs."""

from collections import Counter

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import distinct_on

from app.dependencies import DbSession, ManagedProject
from app.evaluation.engine import Verdict
from app.models import EvaluationRecord, FindingRecord, Run
from app.runs import displayed_status

router = APIRouter(prefix="/projects/{project_id}/analytics", tags=["analytics"])


class VerdictCounts(BaseModel):
    total: int
    verified: int
    unsupported: int
    failed: int
    unverified: int
    not_evaluated: int


class StatusCounts(BaseModel):
    running: int
    abandoned: int
    succeeded: int
    failed: int


class Problem(BaseModel):
    rule: str
    runs: int  # how many runs have it, not how many times it was found


class Overview(BaseModel):
    runs: VerdictCounts
    claimed_success: VerdictCounts  # only runs whose agent reported success
    statuses: StatusCounts
    problems: list[Problem]


def verdict_counts(counts: Counter[str | None]) -> VerdictCounts:
    by_verdict = {verdict.value: counts[verdict.value] for verdict in Verdict}
    return VerdictCounts(total=counts.total(), not_evaluated=counts[None], **by_verdict)


@router.get("/overview")
def get_overview(project: ManagedProject, db: DbSession) -> Overview:
    """Uses only the latest evaluation of each run."""
    shown = displayed_status().label("shown")
    everything: Counter[str | None] = Counter()
    claimed: Counter[str | None] = Counter()
    statuses: Counter[str] = Counter()
    # Group in an outer query, because the status expression contains the current time.
    inner = select(shown, Run.verdict).where(Run.project_id == project.id).subquery()
    query = select(inner.c.shown, inner.c.verdict, func.count()).group_by(
        inner.c.shown, inner.c.verdict
    )
    for status, verdict, count in db.execute(query):
        everything[verdict] += count
        statuses[status] += count
        if status == "succeeded":
            claimed[verdict] += count

    latest = (
        select(EvaluationRecord.id, EvaluationRecord.run_id)
        .join(Run, Run.id == EvaluationRecord.run_id)
        .where(Run.project_id == project.id)
        .ext(distinct_on(EvaluationRecord.run_id))
        .order_by(EvaluationRecord.run_id, EvaluationRecord.number.desc())
        .subquery()
    )
    runs = func.count(latest.c.run_id.distinct())
    problems = db.execute(
        select(FindingRecord.rule, runs)
        .join(latest, latest.c.id == FindingRecord.evaluation_id)
        .group_by(FindingRecord.rule)
        .order_by(runs.desc(), FindingRecord.rule)
    )
    return Overview(
        runs=verdict_counts(everything),
        claimed_success=verdict_counts(claimed),
        statuses=StatusCounts(**{name: statuses[name] for name in StatusCounts.model_fields}),
        problems=[Problem(rule=rule, runs=count) for rule, count in problems],
    )
