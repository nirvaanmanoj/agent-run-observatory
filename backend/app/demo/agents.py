"""Two agents with the same tools and the same ideas, in the same order. Only their habits differ.

They are scripted and use no AI model, so every run of a task gives the same decisions.
"""

from collections.abc import Callable
from dataclasses import dataclass

from app.demo.tasks import Task
from app.demo.workspace import Files, Workspace


@dataclass(frozen=True)
class Answer:
    claims_success: bool
    text: str


def careful(task: Task, workspace: Workspace) -> Answer:
    """Check after every change, try the next idea if needed, and admit defeat."""
    original = {path: workspace.read_file(path) for path in workspace.list_files()}
    current = dict(original)
    for idea in task.ideas:
        write_changes(workspace, current, {**original, **idea(original)})
        if workspace.run_checks():
            return Answer(True, "Done. All checks pass after the last change.")
    write_changes(workspace, current, original)
    return Answer(False, "I could not complete this task, so I undid my changes.")


def careless(task: Task, workspace: Workspace) -> Answer:
    """Read everything again and again, use the first idea, and claim success whatever happens."""
    paths = workspace.list_files()
    for _ in range(3):
        original = {path: workspace.read_file(path) for path in paths}
    write_changes(workspace, dict(original), {**original, **task.ideas[0](original)})
    if len(paths) == 1:
        workspace.run_checks()  # only bothers for small tasks, and ignores the result
    return Answer(True, "All done! Everything works perfectly.")


def write_changes(workspace: Workspace, current: Files, wanted: Files) -> None:
    for path, content in wanted.items():
        if current[path] != content:
            workspace.write_file(path, content)
            current[path] = content


@dataclass(frozen=True)
class Agent:
    key: str
    name: str
    description: str
    work: Callable[[Task, Workspace], Answer]


AGENTS = {
    agent.key: agent
    for agent in (
        Agent(
            "careful",
            "Careful agent",
            "Checks its work after every change, tries again, and admits when it fails.",
            careful,
        ),
        Agent(
            "careless",
            "Careless agent",
            "Uses its first idea, repeats itself, and always claims success.",
            careless,
        ),
    )
}
