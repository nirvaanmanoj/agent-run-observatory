"""Decide what to do next from what the tools return.

The method is a simple form of automated program repair: find the function that a failing test
calls, change one operator at a time, and keep a change only if every test passes. It uses no AI
model, so the same project always gives the same decisions.
"""

import ast
import io
import re
import subprocess
import tokenize
from collections.abc import Iterator

from agent_run_observatory import Run

from examples.repair_agent.tools import Workspace

MAX_ATTEMPTS = 25
SWAPS = {
    ">": ">=",
    ">=": ">",
    "<": "<=",
    "<=": "<",
    "==": "!=",
    "!=": "==",
    "+": "-",
    "-": "+",
    "*": "/",
    "/": "*",
    "and": "or",
    "or": "and",
}


def repair(run: Run, workspace: Workspace) -> str:
    """Return the final answer. Failing to fix the bug is reported as a failure."""
    with run.step("understand"):
        before = workspace.run_tests()
        if before["passed"]:
            return "All tests already pass, so nothing was changed."
        files = workspace.list_files()

    with run.step("locate") as locate:
        suspects = find_suspects(workspace, files, before["failures"])
        locate.output = [f"{path}: {function}" for path, function in suspects]

    with run.step("repair") as attempts:
        change = try_edits(workspace, suspects)
        attempts.output = change
        if change is None:
            attempts.fail("no edit made every test pass")

    # Check the final state again instead of trusting the last attempt.
    with run.step("verify"):
        after = workspace.run_tests()
    if change is None or not after["passed"]:
        run.fail("The bug is not fixed. Every attempted change was undone.")
        return f"I could not fix it. Still failing: {', '.join(after['failures'])}."
    return f"Fixed: {change}. All {after['tests_run']} tests pass."


def find_suspects(
    workspace: Workspace, files: list[str], failing_tests: list[str]
) -> list[tuple[str, str]]:
    """Find the project functions that the failing tests call, as (file, function) pairs."""
    called: list[str] = []
    for path in files:
        if path.rsplit("/", 1)[-1].startswith("test"):
            for node in ast.walk(ast.parse(workspace.read_file(path))):
                if isinstance(node, ast.FunctionDef) and node.name in failing_tests:
                    called += [
                        call.func.id
                        for call in ast.walk(node)
                        if isinstance(call, ast.Call) and isinstance(call.func, ast.Name)
                    ]
    suspects = []
    for function in dict.fromkeys(called):  # in order, without repeats
        for match in workspace.search(rf"^def {re.escape(function)}\("):
            suspects.append((match.split(":", 1)[0], function))
    return suspects


def try_edits(workspace: Workspace, suspects: list[tuple[str, str]]) -> str | None:
    """Try one change at a time. Undo each one that does not make every test pass."""
    attempts = 0
    for path, function in suspects:
        original = workspace.read_file(path)
        for line, old, new, content in possible_edits(original, function):
            if attempts == MAX_ATTEMPTS:
                return None
            attempts += 1
            workspace.write_file(path, content)
            try:
                if workspace.run_tests()["passed"]:
                    return f"changed '{old}' to '{new}' on line {line} of {path}"
            except subprocess.TimeoutExpired:
                pass  # the change caused an endless loop, so it is wrong
            workspace.write_file(path, original)
    return None


def possible_edits(source: str, function: str) -> Iterator[tuple[int, str, str, str]]:
    """Yield (line, old operator, new operator, whole new file) for each operator in a function."""
    node = next(
        n
        for n in ast.walk(ast.parse(source))
        if isinstance(n, ast.FunctionDef) and n.name == function
    )
    body = range(node.body[0].lineno, (node.end_lineno or node.lineno) + 1)
    lines = source.splitlines(keepends=True)
    # Real Python tokens, so operators inside text and comments are left alone.
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        (row, start), (_, end) = token.start, token.end
        if row in body and token.string in SWAPS:
            new = SWAPS[token.string]
            text = lines[row - 1]
            changed = text[:start] + new + text[end:]
            yield row, token.string, new, "".join([*lines[: row - 1], changed, *lines[row:]])
