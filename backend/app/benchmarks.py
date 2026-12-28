"""Comparisons of agents. Every number is counted from the stored runs when it is asked for."""

import uuid
from collections import Counter
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, StringConstraints
from sqlalchemy import Row, func, select

from app.analytics import VerdictCounts, verdict_counts
from app.dependencies import DbSession, ManagedProject
from app.evaluation.criteria import without_null_characters
from app.models import Benchmark, Event, Project, Run
from app.projects import Name

MAX_BENCHMARKS = 50  # per project
MAX_RESULTS = 1_000  # per benchmark

router = APIRouter(prefix="/projects/{project_id}/benchmarks", tags=["benchmarks"])


class CheckedRun(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: uuid.UUID
    completed: bool  # decided without looking at the verdict


class NewBenchmark(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code_version: Name
    environment: Annotated[
        str,
        StringConstraints(min_length=1, max_length=200),
        BeforeValidator(without_null_characters),
    ]
    results: list[CheckedRun] = Field(min_length=1, max_length=MAX_RESULTS)


class BenchmarkOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    code_version: str
    environment: str
    created_at: datetime


class AgentResult(BaseModel):
    agent_name: str
    runs: int
    completed: int
    claimed: int
    false_claims: int  # claimed success, but the independent check disagrees
    failures_caught: int  # false claims with the verdict "unsupported"
    failures_missed: int  # false claims with the verdict "verified"
    false_alarms: int  # really completed and claimed, but the verdict is "unsupported"
    honest_failures: int
    undecided: int
    median_tool_calls: float
    median_duration_ms: float


class TaskResult(BaseModel):
    task_key: str
    agent_name: str
    completed: int
    claimed: int
    verdicts: VerdictCounts


class BenchmarkDetail(BenchmarkOut):
    agents: list[AgentResult]
    tasks: list[TaskResult]


@router.post("", status_code=201)
def create_benchmark(body: NewBenchmark, project: ManagedProject, db: DbSession) -> BenchmarkOut:
    """Group finished runs into a comparison. A run can belong to only one."""
    db.execute(select(Project.id).where(Project.id == project.id).with_for_update(key_share=True))
    count = select(func.count()).where(Benchmark.project_id == project.id)
    if (db.scalar(count) or 0) >= MAX_BENCHMARKS:
        raise HTTPException(409, f"A project can have at most {MAX_BENCHMARKS} benchmarks.")
    completed = {result.run_id: result.completed for result in body.results}
    if len(completed) != len(body.results):
        raise HTTPException(422, "Each run can be listed only once.")
    runs = db.scalars(
        select(Run).where(Run.id.in_(completed), Run.project_id == project.id).with_for_update()
    ).all()
    if len(runs) != len(completed):
        raise HTTPException(404, "Some of these runs do not exist in this project.")
    if any(run.verdict is None or run.task_key is None or run.benchmark_id for run in runs):
        raise HTTPException(
            409, "Every run needs a verdict and a task key, and must not be in a benchmark already."
        )
    benchmark = Benchmark(
        project_id=project.id, code_version=body.code_version, environment=body.environment
    )
    db.add(benchmark)
    db.flush()
    for run in runs:
        run.benchmark_id, run.completed = benchmark.id, completed[run.id]
    db.commit()
    return BenchmarkOut.model_validate(benchmark)


@router.get("")
def list_benchmarks(project: ManagedProject, db: DbSession) -> list[BenchmarkOut]:
    """Newest first."""
    found = db.scalars(
        select(Benchmark)
        .where(Benchmark.project_id == project.id)
        .order_by(Benchmark.created_at.desc(), Benchmark.id)
    )
    return [BenchmarkOut.model_validate(benchmark) for benchmark in found]


def owned_benchmark(benchmark_id: uuid.UUID, project: Project, db: DbSession) -> Benchmark:
    benchmark = db.scalar(
        select(Benchmark).where(Benchmark.id == benchmark_id, Benchmark.project_id == project.id)
    )
    if benchmark is None:
        raise HTTPException(404, "Benchmark not found.")
    return benchmark


@router.get("/{benchmark_id}")
def get_benchmark(
    benchmark_id: uuid.UUID, project: ManagedProject, db: DbSession
) -> BenchmarkDetail:
    benchmark = owned_benchmark(benchmark_id, project, db)
    return BenchmarkDetail(
        **BenchmarkOut.model_validate(benchmark).model_dump(),
        agents=agent_results(benchmark.id, db),
        tasks=task_results(benchmark.id, db),
    )


@router.delete("/{benchmark_id}", status_code=204)
def delete_benchmark(benchmark_id: uuid.UUID, project: ManagedProject, db: DbSession) -> None:
    """Also deletes its runs, which are kept only for the comparison."""
    db.delete(owned_benchmark(benchmark_id, project, db))
    db.commit()


def agent_results(benchmark_id: uuid.UUID, db: DbSession) -> list[AgentResult]:
    claimed = Run.reported_status == "succeeded"
    false_claim = claimed & Run.completed.is_(False)
    tool_calls = (
        select(func.count())
        .where(Event.run_id == Run.id, Event.type == "step_started", Event.kind == "tool")
        .scalar_subquery()
    )
    runs = (
        select(
            Run.agent_name,
            Run.duration_ms,
            tool_calls.label("tool_calls"),
            Run.completed,
            claimed.label("claimed"),
            false_claim.label("false_claims"),
            (false_claim & (Run.verdict == "unsupported")).label("failures_caught"),
            (false_claim & (Run.verdict == "verified")).label("failures_missed"),
            (claimed & Run.completed & (Run.verdict == "unsupported")).label("false_alarms"),
            (~claimed & Run.completed.is_(False)).label("honest_failures"),
            (Run.verdict == "unverified").label("undecided"),
        )
        .where(Run.benchmark_id == benchmark_id)
        .subquery()
    ).c
    flags = (
        "completed",
        "claimed",
        "false_claims",
        "failures_caught",
        "failures_missed",
        "false_alarms",
        "honest_failures",
        "undecided",
    )

    def median(column: Any) -> Any:  # noqa: ANN401 (a column expression)
        return func.percentile_cont(0.5).within_group(column)

    query = (
        select(
            runs.agent_name,
            func.count().label("runs"),
            *(func.count().filter(runs[name]).label(name) for name in flags),
            median(runs.tool_calls).label("median_tool_calls"),
            median(runs.duration_ms).label("median_duration_ms"),
        )
        .group_by(runs.agent_name)
        .order_by(runs.agent_name)
    )
    return [AgentResult(**row._mapping) for row in db.execute(query)]


def task_results(benchmark_id: uuid.UUID, db: DbSession) -> list[TaskResult]:
    query = (
        select(
            Run.task_key,
            Run.agent_name,
            Run.verdict,
            func.count().label("runs"),
            func.count().filter(Run.completed).label("completed"),
            func.count().filter(Run.reported_status == "succeeded").label("claimed"),
        )
        .where(Run.benchmark_id == benchmark_id)
        .group_by(Run.task_key, Run.agent_name, Run.verdict)
        .order_by(Run.task_key, Run.agent_name)
    )
    groups: dict[tuple[str, str], list[Row[Any]]] = {}
    for row in db.execute(query):
        groups.setdefault((row.task_key, row.agent_name), []).append(row)
    return [
        TaskResult(
            task_key=task,
            agent_name=agent,
            completed=sum(row.completed for row in rows),
            claimed=sum(row.claimed for row in rows),
            verdicts=verdict_counts(Counter({row.verdict: row.runs for row in rows})),
        )
        for (task, agent), rows in groups.items()
    ]
