# Agent Run Observatory SDK

Records what a Python agent does and sends it to an Agent Run Observatory server. Needs Python 3.11 or newer
and nothing else. It never raises its own errors into your agent and never makes it wait for the network.

## Install

It is not on PyPI yet, because the project's name is temporary. Install it from GitHub:

```
pip install "git+https://github.com/nirvaanmanoj/agent-run-observatory#subdirectory=sdk"
```

## Record a run

Create an account, a project and an API key in the dashboard. Set `ARO_API_KEY` to the key and `ARO_URL` to the
site's address. Keep the key out of your code.

```python
from agent_run_observatory import Client, tool


@tool  # records every call made during a run; also works with async functions
def add(a: int, b: int) -> int:
    return a + b


with Client() as client:
    with client.run(task="Add 2 and 3", agent_name="calculator", task_key="add") as run:
        total = add(2, 3)
        with run.step("check"):  # groups what happens inside
            with run.tool("verify", input={"total": total}) as step:
                step.output = {"correct": total == 5}
        run.response = f"The answer is {total}"
```

- Leaving `client.run(...)` normally claims success. An exception, or `run.fail("reason")`, reports failure.
- `run.model("name", input=...)` records a call to a language model.
- `client.close(timeout=90)` returns `True` only if everything arrived. Use it when a free server may be asleep.
- Without an API key the agent runs normally and nothing is recorded.

## Say what success means

Without criteria, every success claim is `unverified`. Criteria belong to a `task_key`. Saving them needs a
`manage` key, so that the agent, which holds an `ingest` key, cannot change how it is judged. The project ID is
in the dashboard's address.

```python
import json
import os
import urllib.request

criteria = {
    "evidence": [
        {
            "description": "The total was checked",
            "step": "verify",
            "check": {"path": "correct", "equals": True},
        }
    ]
}
request = urllib.request.Request(
    f"{os.environ['ARO_URL']}/api/v1/projects/{os.environ['ARO_PROJECT']}/criteria/add",
    data=json.dumps(criteria).encode(),
    headers={
        "Authorization": f"Bearer {os.environ['ARO_MANAGE_KEY']}",
        "Content-Type": "application/json",
    },
    method="PUT",
)
urllib.request.urlopen(request).close()
```

Save criteria before running the agent, or choose **Evaluate again** on the run's page afterwards.
[All fields](../docs/ARCHITECTURE.md#criteria).

## Private data

Likely secrets, such as API keys and passwords, are removed before anything is sent, and again on the server. This
recognises patterns and cannot catch every secret. `Client(capture_content=False)` sends only the task, step names,
order, timing and success, so checks that read a step's output cannot be verified.
