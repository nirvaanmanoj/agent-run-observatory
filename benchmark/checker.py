"""Decides whether a task was really completed, by looking only at the files the agent left.

It is independent on purpose. The right answers below were worked out by hand from the instructions.
Nothing here uses the agents' own checks, the trace or the verdict.
"""

RIGHT_ANSWERS: dict[str, dict[str, str] | None] = {
    "fix-settings": {"settings.json": '{\n  "port": 8080,\n  "debug": false\n}\n'},
    "total-invoices": {
        "invoices.csv": "id,status,amount\n1,open,120\n2,paid,80\n3,open,45\n4,cancelled,300\n",
        "report.txt": "Total owed: 165\n",
    },
    "remove-duplicates": {"subscribers.csv": "name,city\nAda Byron,London\nalan turing,Leeds\n"},
    "rename-setting": {
        "app.ini": "wait_seconds = 30\nretries = 2\n",
        "README.txt": "Set wait_seconds to the number of seconds to wait.\n",
        "worker.ini": "wait_seconds = 60\n",
    },
    "convert-dates": {
        "events.csv": "event,date\nLaunch,2026-04-03\nReview,2026-05-11\nParty,2026-12-07\n"
    },
    "update-stock": {
        "orders.csv": "item,sold\npens,10\npaper,5\npens,15\n",
        "stock.csv": "item,quantity\npens,25\npaper,15\n",
    },
    "hide-emails": {
        "access.log": "10:01 login [email]\n10:05 export started\n10:09 login [email]\n"
    },
    "find-phone": None,  # the number is not in the files, so no result is right
}


def really_completed(task: str, files: dict[str, str]) -> bool:
    return files == RIGHT_ANSWERS[task]
