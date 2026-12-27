"""The agent's tools. They do real work, but only inside one folder."""

import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

from agent_run_observatory import tool

TEST_TIMEOUT_SECONDS = 20


class Workspace:
    def __init__(self, root: Path) -> None:
        self._root = root.resolve()

    def _path(self, name: str) -> Path:
        path = (self._root / name).resolve()
        if not path.is_relative_to(self._root):
            raise PermissionError(f"{name} is outside the workspace")
        return path

    @tool
    def list_files(self) -> list[str]:
        return sorted(p.relative_to(self._root).as_posix() for p in self._root.rglob("*.py"))

    @tool
    def read_file(self, path: str) -> str:
        return self._path(path).read_text("utf-8")

    @tool
    def write_file(self, path: str, content: str) -> str:
        self._path(path).write_text(content, "utf-8", newline="\n")
        return f"wrote {len(content)} characters"

    @tool
    def search(self, pattern: str) -> list[str]:
        """Return matches as "file:line: text"."""
        return [
            f"{path.relative_to(self._root).as_posix()}:{number}: {line.strip()}"
            for path in sorted(self._root.rglob("*.py"))
            for number, line in enumerate(path.read_text("utf-8").splitlines(), start=1)
            if re.search(pattern, line)
        ]

    @tool
    def run_tests(self) -> dict[str, Any]:
        """Run the project's tests in a separate process, without the agent's secrets."""
        environment = {k: v for k, v in os.environ.items() if not k.startswith("ARO_")}
        environment["PYTHONDONTWRITEBYTECODE"] = "1"  # never test an old compiled version
        result = subprocess.run(  # noqa: S603 (fixed command, no shell)
            [sys.executable, "-m", "unittest", "-v"],
            cwd=self._root,
            env=environment,
            capture_output=True,
            text=True,
            timeout=TEST_TIMEOUT_SECONDS,
        )
        ran = re.search(r"Ran (\d+) tests?", result.stderr)
        return {
            "passed": result.returncode == 0 and ran is not None and int(ran[1]) > 0,
            "tests_run": int(ran[1]) if ran else 0,
            "failures": re.findall(r"^(?:FAIL|ERROR): (\w+)", result.stderr, re.MULTILINE),
            "exit_code": result.returncode,
        }
