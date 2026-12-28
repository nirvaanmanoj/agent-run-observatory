"""Run the benchmark and write the result files.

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
from benchmark.runner import http_api, run_all, summarise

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

    with Client(key, options.url) as client:
        results = run_all(client, http_api(options.url, options.project, key), options.repetitions)
    if not repeats_exactly(results):
        sys.exit("The repetitions disagree, so nothing was written.")
    data = {
        "about": {
            "commit": git("rev-parse", "--short", "HEAD"),
            "date": datetime.now(UTC).date().isoformat(),
            "python": platform.python_version(),
            "system": platform.system(),
            "repetitions": options.repetitions,
        },
        "summary": summarise(results),
        "results": results,
    }
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / "latest.json").write_text(json.dumps(data, indent=1) + "\n", "utf-8", newline="\n")
    (RESULTS / "README.md").write_text(as_markdown(data), "utf-8", newline="\n")
    print(json.dumps(data["summary"], indent=2))


if __name__ == "__main__":
    main()
