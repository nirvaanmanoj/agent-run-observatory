"""The agents' tools. Files are kept in memory, so nothing on the server can be read or changed."""

from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import Any, Protocol

Files = dict[str, str]


class StepLike(Protocol):
    output: Any


class Recorder(Protocol):
    """Records each tool call. The benchmark passes the SDK's Run; the demo has its own."""

    def tool(self, name: str, input: object = None) -> AbstractContextManager[StepLike]: ...  # noqa: A002


class Workspace:
    def __init__(
        self, files: Files, checks: Callable[[Files], list[str]], recorder: Recorder
    ) -> None:
        self.files = dict(files)
        self._checks = checks
        self._recorder = recorder

    def list_files(self) -> list[str]:
        with self._recorder.tool("list_files") as step:
            step.output = sorted(self.files)
        return sorted(self.files)

    def read_file(self, path: str) -> str:
        with self._recorder.tool("read_file", {"path": path}) as step:
            step.output = self.files[path]
        return self.files[path]

    def write_file(self, path: str, content: str) -> None:
        with self._recorder.tool("write_file", {"path": path, "content": content}) as step:
            self.files[path] = content
            step.output = f"wrote {len(content)} characters"

    def run_checks(self) -> bool:
        """The checks that come with the task. The benchmark's independent checker is separate."""
        with self._recorder.tool("run_checks") as step:
            problems = self._checks(self.files)
            step.output = {"passed": not problems, "problems": problems}
        return not problems
