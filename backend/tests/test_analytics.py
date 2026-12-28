from datetime import UTC, datetime, timedelta, timezone
from typing import Any

from app.models import Run
from sqlalchemy import Engine, text, update
from sqlalchemy.orm import Session
from test_runs import Sdk, an_event, new_sdk, sdk

__all__ = ["sdk"]  # a fixture used below


def overview(sdk: Sdk) -> dict[str, Any]:
    url = f"/api/v1/projects/{sdk.project}/analytics/overview"
    response = sdk.client.get(url, headers=sdk.owner)
    assert response.status_code == 200, response.text
    return response.json()


def nonzero(counts: dict[str, int]) -> dict[str, int]:
    return {name: count for name, count in counts.items() if count}


def test_empty_project(sdk: Sdk) -> None:
    result = overview(sdk)
    assert result["problems"] == []
    assert not nonzero(result["runs"])
    assert not nonzero(result["statuses"])


def test_overview_counts_runs_claims_and_problems(sdk: Sdk, engine: Engine) -> None:
    criteria = f"/api/v1/projects/{sdk.project}/criteria/tested"
    body = {"evidence": [{"description": "Tests ran", "step": "run_tests"}]}
    assert sdk.client.put(criteria, json=body, headers=sdk.owner).status_code == 200

    proven = sdk.start(task_key="tested")
    sdk.send(proven, an_event(1))
    sdk.finish(proven, 1)
    for _ in range(2):
        sdk.finish(sdk.start(task_key="tested"), 0)  # claims success without testing
    sdk.finish(sdk.start(), 0, status="failed")
    sdk.finish(sdk.start(), 3)  # events were lost
    sdk.start()
    silent = sdk.start()
    with Session(engine) as db:
        long_ago = datetime.now(UTC) - timedelta(hours=1)
        db.execute(update(Run).where(Run.id == silent).values(last_activity_at=long_ago))
        db.commit()
    sdk.finish(new_sdk(sdk.client, "eve@example.com").start(), 0)  # someone else's run

    result = overview(sdk)
    assert nonzero(result["runs"]) == {
        "total": 7,
        "verified": 1,
        "unsupported": 2,
        "failed": 1,
        "unverified": 1,
        "not_evaluated": 2,
    }
    assert nonzero(result["claimed_success"]) == {
        "total": 4,
        "verified": 1,
        "unsupported": 2,
        "unverified": 1,
    }
    assert result["statuses"] == {"running": 1, "abandoned": 1, "succeeded": 4, "failed": 1}
    assert result["problems"] == [
        {"rule": "missing_evidence", "runs": 2},
        {"rule": "unsupported_claim", "runs": 2},
        {"rule": "incomplete_trace", "runs": 1},
    ]


def test_daily_verdicts_match_the_database(sdk: Sdk, engine: Engine) -> None:
    now = datetime.now(UTC)
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    started = [
        midnight,  # the first moment of today
        midnight - timedelta(microseconds=1),  # the last moment of yesterday
        midnight - timedelta(days=29),  # the first moment shown
        midnight - timedelta(days=29, microseconds=1),  # too old
        # Written in another time zone, but still today in UTC.
        midnight.astimezone(timezone(timedelta(hours=9))),
    ]
    for moment in started:
        sdk.finish(sdk.start(started_at=moment.isoformat()), 0)
    sdk.start(started_at=midnight.isoformat())  # not evaluated
    other = new_sdk(sdk.client, "eve@example.com")
    other.finish(other.start(started_at=midnight.isoformat()), 0)

    url = f"/api/v1/projects/{sdk.project}/analytics/daily"
    days = sdk.client.get(url, headers=sdk.owner).json()
    assert [day["day"] for day in days] == [
        (now.date() - timedelta(days=n)).isoformat() for n in range(29, -1, -1)
    ]
    assert {day["day"]: day["total"] for day in days if day["total"]} == {
        now.date().isoformat(): 3,
        (now.date() - timedelta(days=1)).isoformat(): 1,
        (now.date() - timedelta(days=29)).isoformat(): 1,
    }
    assert (days[-1]["unverified"], days[-1]["not_evaluated"]) == (2, 1)

    # Compare with a direct count, written differently from the one in the application.
    query = """
        SELECT count(*) FROM runs WHERE project_id = :project AND verdict = 'unverified'
        AND to_char(started_at AT TIME ZONE 'UTC', 'YYYY-MM-DD') = :day
    """
    with engine.connect() as connection:
        for day in days:
            values = {"project": sdk.project, "day": day["day"]}
            assert connection.scalar(text(query), values) == day["unverified"]


def test_problems_come_only_from_the_latest_evaluation(sdk: Sdk) -> None:
    run = sdk.start(task_key="t")
    url = f"/api/v1/projects/{sdk.project}"
    strict = {"expected_steps": [{"name": "deploy"}]}
    sdk.client.put(f"{url}/criteria/t", json=strict, headers=sdk.owner)
    sdk.finish(run, 0)
    assert overview(sdk)["problems"][0]["rule"] == "missing_step"
    sdk.client.put(f"{url}/criteria/t", json={}, headers=sdk.owner)
    sdk.client.post(f"{url}/runs/{run}/evaluations", headers=sdk.owner)
    assert overview(sdk)["problems"] == []
