"""Run the benchmark, write the result files and store the comparison for the dashboard.

python -m benchmark --project PROJECT_ID [--url http://127.0.0.1:8000] [--repetitions 5]

Needs a running server, and a "manage" API key of that project in ARO_MANAGE_KEY.
"""

import argparse
import json
import os
import platform
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

from agent_run_observatory import Client

from benchmark.report import as_markdown, repeats_exactly
from benchmark.runner import http_api, run_all, summarise, upload

ROOT = Path(__file__).resolve().parents[1]
RESULTS = Path(__file__).parent / "results"


def git(*arguments: str) -> str:
    command = ["git", *arguments]
    return subprocess.run(  # noqa: S603 (fixed commands, no shell)
        command, cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout.strip()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True)
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--repetitions", type=int, default=5)
    options = parser.parse_args()
    key = os.environ.get("ARO_MANAGE_KEY")
    if not key:
        sys.exit('Set ARO_MANAGE_KEY to a "manage" API key of the project.')
    if git("status", "--porcelain"):
        sys.exit("Commit your changes first, so the results name the code that produced them.")

    api = http_api(options.url, options.project, key)
    with Client(key, options.url) as client:
        results = run_all(client, api, options.repetitions)
    if not repeats_exactly(results):
        sys.exit("The repetitions disagree, so nothing was written.")
    commit = git("rev-parse", "--short", "HEAD")
    python, system = platform.python_version(), platform.system()
    benchmark_id = upload(api, results, commit, f"Python {python} on {system}")
    data = {
        "about": {
            "commit": commit,
            "date": datetime.now(UTC).date().isoformat(),
            "python": python,
            "system": system,
            "repetitions": options.repetitions,
        },
        "summary": summarise(results),
        # Run IDs differ every time and say nothing about the result.
        "results": [{k: v for k, v in r.items() if k != "run_id"} for r in results],
    }
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / "latest.json").write_text(json.dumps(data, indent=1) + "\n", "utf-8", newline="\n")
    (RESULTS / "README.md").write_text(as_markdown(data), "utf-8", newline="\n")
    print(json.dumps(data["summary"], indent=2))
    print(f"See it in the dashboard: /projects/{options.project}/benchmarks/{benchmark_id}")


if __name__ == "__main__":
    main()
