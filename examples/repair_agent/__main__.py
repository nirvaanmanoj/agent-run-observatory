"""Run with: python -m examples.repair_agent"""

import shutil
import sys
import tempfile
from pathlib import Path

from agent_run_observatory import Client

from examples.local import load_env
from examples.repair_agent.agent import MAX_ATTEMPTS, repair
from examples.repair_agent.tools import Workspace

SAMPLE = Path(__file__).parent / "sample_project"


def main(client: Client, project: Path = SAMPLE) -> tuple[str, str]:
    """Repair a temporary copy of the project. Return the run ID and the agent's answer."""
    with tempfile.TemporaryDirectory() as folder:
        copy = Path(folder) / "project"
        shutil.copytree(project, copy, ignore=shutil.ignore_patterns("__pycache__"))
        with client.run(
            task="Make the failing tests pass",
            agent_name="repair-agent",
            task_key="repair-failing-test",
            agent_config={"strategy": "swap one operator", "max_attempts": MAX_ATTEMPTS},
        ) as run:
            run.response = repair(run, Workspace(copy))
    return run.id, str(run.response)


if __name__ == "__main__":
    load_env()
    with Client() as client:
        run_id, answer = main(client)
        print(answer)
        if client.close(timeout=90):  # a sleeping free-tier server needs about a minute
            print(f"Trace {run_id} was delivered. See it with: python -m examples.local show")
        else:
            print("The trace was not fully delivered.")
            sys.exit(1)
