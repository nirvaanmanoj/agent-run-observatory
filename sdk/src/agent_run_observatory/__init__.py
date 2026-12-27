"""Record what a Python AI agent does.

from agent_run_observatory import Client

with Client() as client:
    with client.run(task="Fix the bug", agent_name="fixer") as run:
        with run.tool("run_tests", input={"path": "tests"}) as step:
            step.output = run_tests("tests")
        run.response = "Fixed"
"""

from importlib.metadata import version

from agent_run_observatory._client import Client
from agent_run_observatory._run import Run, Step, tool

__all__ = ["Client", "Run", "Step", "tool"]
__version__ = version("agent-run-observatory")
