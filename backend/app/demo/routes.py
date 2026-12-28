"""The public demo. No login: visitors choose a task and an agent, and can send nothing else.

These routes never accept a project ID, so they can only reach the demo's own project.
"""

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from time import perf_counter
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app import runs
from app.demo.agents import AGENTS, Agent
from app.demo.tasks import CRITERIA, TASKS, Task
from app.demo.workspace import Workspace
from app.dependencies import DbSession, Limiter
from app.evaluations import EvaluationOut, save_criteria
from app.models import ApiKey, Project, Run, User
from app.rate_limit import client_address

OWNER_ID = uuid.UUID("00000000-0000-4000-8000-000000000001")
PROJECT_ID = uuid.UUID("00000000-0000-4000-8000-000000000002")
OWNER_EMAIL = "public-demo"  # not a valid address, so nobody can register or log in with it
MAX_DEMO_RUNS = 200  # the oldest are removed first
RECENT = 10


def limit_reads(request: Request, limiter: Limiter) -> None:
    limiter.check("demo", client_address(request), limit=120, seconds=60)


router = APIRouter(prefix="/public/demo", tags=["public demo"], dependencies=[Depends(limit_reads)])


class Choice(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    key: str
    title: str
    description: str


class Choices(BaseModel):
    tasks: list[Choice]
    agents: list[Choice]


class NewDemoRun(BaseModel):
    model_config = ConfigDict(extra="forbid")

    task: str
    agent: str


class DemoRunId(BaseModel):
    id: uuid.UUID


class Recorder:
    """Writes the same events as the SDK, for an agent that runs inside the server."""

    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    @contextmanager
    def tool(self, name: str, input: object = None) -> Iterator["Recorder.Step"]:  # noqa: A002
        step = self.Step()
        common = {"step_id": uuid.uuid4(), "kind": "tool", "name": name}
        self._add("step_started", **common, input=input)
        start = perf_counter()
        yield step
        self._add(
            "step_finished",
            **common,
            status="ok",
            output=step.output,
            duration_ms=(perf_counter() - start) * 1000,
        )

    def _add(self, type_: str, **fields: object) -> None:
        self.events.append(
            {
                "type": type_,
                "event_id": uuid.uuid4(),
                "sequence": len(self.events) + 1,
                "occurred_at": datetime.now(UTC),
                **fields,
            }
        )

    class Step:
        output: Any = None


@router.get("/choices")
def list_choices() -> Choices:
    return Choices(
        tasks=[
            Choice(key=t.key, title=t.title, description=t.instructions) for t in TASKS.values()
        ],
        agents=[
            Choice(key=a.key, title=a.name, description=a.description) for a in AGENTS.values()
        ],
    )


@router.post("/runs", status_code=201)
def start_run(body: NewDemoRun, request: Request, limiter: Limiter, db: DbSession) -> DemoRunId:
    """Run a fixed agent on a fixed task. Takes a few milliseconds and uses no AI model."""
    task, agent = TASKS.get(body.task), AGENTS.get(body.agent)
    if task is None or agent is None:
        raise HTTPException(422, "Choose one of the listed tasks and agents.")
    limiter.check("demo run", client_address(request), limit=20, seconds=600)
    limiter.check("demo run", "everyone", limit=500, seconds=3600)
    return DemoRunId(id=run_demo(db, task, agent))


@router.get("/runs")
def list_recent_runs(db: DbSession) -> list[runs.RunSummary]:
    project = db.get(Project, PROJECT_ID)
    return runs.list_runs(project, db, limit=RECENT).runs if project else []


@router.get("/runs/{run_id}")
def get_run(run_id: uuid.UUID, db: DbSession) -> runs.RunDetail:
    return runs.get_run(run_id, demo_project(db), db)


@router.get("/runs/{run_id}/evaluations")
def list_evaluations(run_id: uuid.UUID, db: DbSession) -> list[EvaluationOut]:
    return runs.list_evaluations(run_id, demo_project(db), db)


def demo_project(db: Session) -> Project:
    project = db.get(Project, PROJECT_ID)
    if project is None:
        raise HTTPException(404, "Run not found.")
    return project


def run_demo(db: Session, task: Task, agent: Agent) -> uuid.UUID:
    """Let the agent work, then store its trace exactly as if the SDK had sent it."""
    recorder = Recorder()
    started_at, start = datetime.now(UTC), perf_counter()
    answer = agent.work(task, Workspace(task.files, task.checks, recorder))
    duration = (perf_counter() - start) * 1000

    create_project(db)
    save_criteria(task.key, CRITERIA, demo_project(db), db)
    key = ApiKey(project_id=PROJECT_ID)  # never stored: it only tells the functions which project
    new = runs.NewRun(
        id=uuid.uuid4(),
        task=task.instructions,
        task_key=task.key,
        agent_name=agent.name,
        agent_config={"scripted": True},
        started_at=started_at,
    )
    runs.register_run(new, key, db)
    batch = runs.EventBatch.model_validate({"events": recorder.events})
    runs.add_events(new.id, batch, key, db)
    result = runs.FinishRun(
        status="succeeded" if answer.claims_success else "failed",
        final_response=answer.text,
        finished_at=datetime.now(UTC),
        duration_ms=duration,
        last_sequence=len(recorder.events),
    )
    runs.finish_run(new.id, result, key, db)
    remove_oldest(db)
    return new.id


def create_project(db: Session) -> None:
    """Safe to repeat, and when two visitors arrive at once."""
    owner = {"id": OWNER_ID, "email": OWNER_EMAIL, "password_hash": "no login"}
    db.execute(insert(User).values(owner).on_conflict_do_nothing())
    project = {"id": PROJECT_ID, "owner_id": OWNER_ID, "name": "Public demo", "is_demo": True}
    db.execute(insert(Project).values(project).on_conflict_do_nothing())
    db.commit()


def remove_oldest(db: Session) -> None:
    oldest = (
        select(Run.id)
        .where(Run.project_id == PROJECT_ID)
        .order_by(Run.started_at.desc(), Run.id.desc())
        .offset(MAX_DEMO_RUNS)
    )
    db.execute(delete(Run).where(Run.id.in_(oldest)))
    db.commit()
