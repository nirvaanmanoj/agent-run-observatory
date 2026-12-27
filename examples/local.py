"""Try the examples against a local server, until the dashboard exists.

python -m examples.local setup   create or log in to an account, save an API key in .env and store
                                 the success criteria for the repair agent
python -m examples.local show    print the most recent trace and its evaluation
"""

import getpass
import io
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

ENV_FILE = Path(__file__).resolve().parents[1] / ".env"
PROJECT = "Examples"
TASK_KEY = "repair-failing-test"
CRITERIA_FILE = Path(__file__).parent / "repair_agent" / "criteria.json"


def load_env(path: Path = ENV_FILE) -> None:
    """Read only the SDK's own settings from .env. Real environment variables win."""
    if path.exists():
        for line in path.read_text("utf-8").splitlines():
            name, found, value = line.partition("=")
            if found and name in ("ARO_API_KEY", "ARO_URL"):
                os.environ.setdefault(name, value.strip())


def save_key(key: str, path: Path = ENV_FILE) -> None:
    lines = path.read_text("utf-8").splitlines() if path.exists() else []
    lines = [line for line in lines if not line.startswith("ARO_API_KEY=")]
    path.write_text("\n".join([*lines, f"ARO_API_KEY={key}"]) + "\n", "utf-8", newline="\n")


class Api:
    """The few dashboard requests these commands need."""

    def __init__(self, url: str) -> None:
        self._base = f"{url.rstrip('/')}/api/v1"
        self._headers = {
            "Content-Type": "application/json",
            "Origin": "http://localhost:5173",
            "X-Requested-With": "XMLHttpRequest",
        }

    def call(self, method: str, path: str, body: object = None) -> Any:  # noqa: ANN401
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(  # noqa: S310 (local server address)
            self._base + path, data=data, headers=self._headers, method=method
        )
        with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310
            return json.loads(response.read())

    def log_in(self, email: str, password: str, *, register: bool) -> None:
        account = {"email": email, "password": password}
        path = "/auth/register" if register else "/auth/login"
        token = self.call("POST", path, account)["access_token"]
        self._headers["Authorization"] = f"Bearer {token}"

    def project(self) -> str:
        for project in self.call("GET", "/projects"):
            if project["name"] == PROJECT:
                return project["id"]
        return self.call("POST", "/projects", {"name": PROJECT})["id"]

    def new_key(self) -> str:
        path = f"/projects/{self.project()}/api-keys"
        return self.call("POST", path, {"name": "local examples"})["key"]

    def save_criteria(self) -> int:
        """Return the version number. Saving unchanged criteria does not add a version."""
        path = f"/projects/{self.project()}/criteria/{TASK_KEY}"
        return self.call("PUT", path, json.loads(CRITERIA_FILE.read_text("utf-8")))["version"]

    def latest_run(self) -> dict[str, Any] | None:
        """The newest run, with its evaluations added."""
        path = f"/projects/{self.project()}/runs"
        runs = self.call("GET", f"{path}?limit=1")["runs"]
        if not runs:
            return None
        run = f"{path}/{runs[0]['id']}"
        return {**self.call("GET", run), "evaluations": self.call("GET", f"{run}/evaluations")}


def describe_evaluation(evaluation: dict[str, Any]) -> str:
    version = evaluation["criteria_version"]
    lines = [
        f"Verdict: {evaluation['verdict'].upper()} - {evaluation['reason']}",
        f"         evaluation {evaluation['number']}, "
        + (f"criteria version {version}" if version else "no criteria"),
    ]
    for finding in evaluation["findings"]:
        events = ", ".join(str(ref["sequence"]) for ref in finding["events"])
        lines.append(f"  [{finding['severity']}] {finding['rule']}: {finding['message']}")
        lines.append(f"      events: {events or 'none'}")
    return "\n".join(lines)


def describe(run: dict[str, Any]) -> str:
    """Draw the trace as an indented tree."""
    complete = {True: "complete", False: "INCOMPLETE", None: "not finished"}[run["trace_complete"]]
    lines = [
        f"Task:   {run['task']}",
        f"Agent:  {run['agent_name']} says: {run['status']}",
        f"Answer: {run['final_response']}",
        f"Trace:  {complete}, {len(run['events'])} events",
        "",
    ]
    ends = {e["step_id"]: e for e in run["events"] if e["type"] == "step_finished"}
    depth: dict[str | None, int] = {None: -1}
    for event in run["events"]:
        if event["type"] != "step_started":
            continue
        level = depth[event["step_id"]] = depth.get(event["parent_step_id"], -1) + 1
        end = ends.get(event["step_id"])
        result = f"{end['status']:5} {end['duration_ms']:7.0f} ms" if end else "never finished"
        detail = json.dumps(end["output"] if end else None, ensure_ascii=False)
        if end and end["error"]:
            detail = end["error"]
        name = "  " * level + event["name"]
        lines.append(f"{event['sequence']:4}  {name:16} {result}  {detail[:90]}")
    return "\n".join(lines)


def main(command: str) -> None:
    load_env()
    api = Api(os.environ.get("ARO_URL", "http://127.0.0.1:8000"))
    email = input("Email: ").strip()
    password = getpass.getpass("Password (at least 12 characters, not shown): ")
    if command == "setup":
        new = input("Create a new account? [y/N] ").strip().lower() == "y"
        api.log_in(email, password, register=new)
        save_key(api.new_key())
        print("Saved a new API key in .env.")
        print(f"Saved success criteria for {TASK_KEY}, version {api.save_criteria()}.")
        print("Next: python -m examples.repair_agent")
    else:
        api.log_in(email, password, register=False)
        run = api.latest_run()
        if run is None:
            print("No runs yet.")
            return
        print(describe(run))
        for evaluation in run["evaluations"][:1]:
            print("", describe_evaluation(evaluation), sep="\n")


if __name__ == "__main__":
    if sys.argv[1:] not in (["setup"], ["show"]):
        sys.exit(__doc__)
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(
            errors="replace"
        )  # some Windows consoles cannot print every character
    try:
        main(sys.argv[1])
    except urllib.error.HTTPError as error:
        sys.exit(f"The server answered {error.code}: {error.read().decode()}")
    except urllib.error.URLError as error:
        sys.exit(f"Cannot reach the server: {error.reason}")
