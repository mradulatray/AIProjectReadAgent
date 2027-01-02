import asyncio
import json
import time
from datetime import datetime

import pytest

from app import main
from app.schedules import Schedules, changes_only, next_time
from tests.conftest import make_settings

WEEKLY = {"task": "gap_report", "inputs": {"feature": "Login"}, "platforms": ["ios"], "weekday": 0, "hour": 10}


@pytest.mark.parametrize("now, expected", [
    (datetime(2027, 1, 4, 9, 59), datetime(2027, 1, 4, 10)),  # a Monday
    (datetime(2027, 1, 4, 10, 0), datetime(2027, 1, 11, 10)),
    (datetime(2027, 1, 5, 8, 0), datetime(2027, 1, 11, 10)),
    (datetime(2027, 1, 3, 23, 0), datetime(2027, 1, 4, 10)),
])
def test_next_time(now, expected):
    assert datetime.fromtimestamp(next_time(0, 10, now.timestamp())) == expected


def test_changes_only():
    report = "Intro\n\n## Changes since the last report\n- Fixed A\n\n### Still open\n- B\n\n## Events\nall"
    assert changes_only(report) == "## Changes since the last report\n- Fixed A\n\n### Still open\n- B"
    assert changes_only("## Events\nall") is None


def make(tmp_path, run):
    return Schedules(tmp_path / "schedules.json", run)


def add(schedules, due=True):
    item = schedules.add("gap_report", "Gap", {"feature": "Login"}, ["ios"], 0, 10)
    if due:
        item["next_run"] = 0
    return item


def test_due_report_runs_compares_and_survives_a_restart(tmp_path):
    previous = []

    async def run(item, last):
        previous.append(last)
        return {"answer": "first" if last is None else "## Changes since the last report\nnew gap\n## Rest\nx"}

    schedules = make(tmp_path, run)
    item = add(schedules)
    later = add(schedules, due=False)
    asyncio.run(schedules.run_due())
    assert item["response"]["answer"] == "first" and item["changes"] is None and item["next_run"] > time.time()
    assert later["last_run"] is None

    again = make(tmp_path, run)
    assert again.run_now(item["id"]) and not again.run_now("missing")
    asyncio.run(again.run_due())
    assert previous == [None, "first"]
    assert again.list()[0]["changes"].endswith("new gap")


def test_failure_keeps_the_last_report_and_the_schedule(tmp_path):
    async def run(item, last):
        raise RuntimeError("no login")

    schedules = make(tmp_path, run)
    item = add(schedules)
    item["response"] = {"answer": "old"}
    asyncio.run(schedules.run_due())
    assert item["error"] == "no login" and item["response"] == {"answer": "old"} and item["next_run"] > time.time()


def test_stopping_the_agent_leaves_the_report_due(tmp_path):
    async def scenario():
        started = asyncio.Event()

        async def run(item, last):
            started.set()
            await asyncio.sleep(60)

        schedules = make(tmp_path, run)
        add(schedules)
        schedules._save()
        loop = asyncio.ensure_future(schedules.loop())
        await started.wait()
        loop.cancel()
        await asyncio.gather(loop, return_exceptions=True)

    asyncio.run(scenario())
    assert json.loads((tmp_path / "schedules.json").read_text())[0]["next_run"] == 0


def test_damaged_file_is_kept(tmp_path):
    (tmp_path / "schedules.json").write_text("{broken")
    assert make(tmp_path, None).list() == []
    assert (tmp_path / "schedules.broken.json").read_text() == "{broken"


@pytest.fixture
def api(client, monkeypatch, tmp_path):
    monkeypatch.setattr(main, "schedules", make(tmp_path, None))
    return client


def test_schedule_api(api):
    created = api.post("/api/schedules", json=WEEKLY).json()
    assert api.get("/api/schedules").json()["schedules"][0]["id"] == created["id"]
    assert api.post(f"/api/schedules/{created['id']}/run").json() == {"started": True}
    assert api.post(f"/api/schedules/{created['id']}/delete").json() == {"deleted": True}
    assert api.post(f"/api/schedules/{created['id']}/delete").status_code == 404


@pytest.mark.parametrize("change", [{"task": "release_check"}, {"inputs": {}}, {"weekday": 7}, {"platforms": []}])
def test_bad_schedules_are_rejected(api, change):
    assert api.post("/api/schedules", json={**WEEKLY, **change}).status_code == 422


def test_other_devices_cannot_see_reports(monkeypatch):
    from fastapi.testclient import TestClient
    monkeypatch.setattr(main, "settings", make_settings(network_password="long-password"))
    device = TestClient(main.app, client=("192.168.1.9", 1234))
    assert device.post("/login", data={"password": "long-password"}, follow_redirects=False).status_code == 303
    for path in ("/api/schedules", "/api/schedules/x/run"):
        assert device.get(path).status_code == 403
