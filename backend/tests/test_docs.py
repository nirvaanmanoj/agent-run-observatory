"""The code in the SDK's guide must work when copied."""

import re
from pathlib import Path

import pytest
from conftest import new_key
from test_sdk_integration import Setup, setup

__all__ = ["setup"]  # a fixture used below

GUIDE = Path(__file__).resolve().parents[2] / "sdk" / "README.md"


def test_the_guide_leads_to_a_verified_run(setup: Setup, monkeypatch: pytest.MonkeyPatch) -> None:
    agent, criteria = re.findall(r"```python\n(.*?)```", GUIDE.read_text("utf-8"), re.DOTALL)
    manage = new_key(setup._client, setup._owner, setup._project, "manage")
    for name, value in {
        "ARO_URL": setup.url,
        "ARO_API_KEY": setup.key,
        "ARO_PROJECT": setup._project,
        "ARO_MANAGE_KEY": manage["Authorization"].removeprefix("Bearer "),
    }.items():
        monkeypatch.setenv(name, value)

    def newest_verdict() -> str:
        return setup.call("GET", "/runs?limit=1")["runs"][0]["verdict"]

    exec(agent, {"__name__": "guide"})  # noqa: S102 (our own text)
    assert newest_verdict() == "unverified"
    exec(criteria, {"__name__": "guide"})  # noqa: S102
    exec(agent, {"__name__": "guide"})  # noqa: S102
    assert newest_verdict() == "verified"
