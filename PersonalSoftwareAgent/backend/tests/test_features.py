import json
import os
import stat
import subprocess
import time

import pytest
from fastapi.testclient import TestClient

from app import claude_agent, main
from app.git_info import GitError, release_changes
from app.repo import validate_repo
from app.tasks import TASKS
from tests.conftest import make_settings
from tests.test_api import ANSWER, SESSION, FakeClaude


@pytest.fixture
def fake(monkeypatch):
    f = FakeClaude()
    monkeypatch.setattr(claude_agent.subprocess, "run", f)
    return f


def cli(tmp_path, body):
    """A stand-in for the claude executable, for the streaming endpoint."""
    path = tmp_path / "claude"
    path.write_text("#!/usr/bin/env python3\nimport json, os, sys, time\n" + body)
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return str(path)


def stream(monkeypatch, claude_bin, payload=None, **kw):
    monkeypatch.setattr(main, "settings", make_settings(claude_bin=claude_bin, **kw))
    r = TestClient(main.app).post("/api/chat/stream", json=payload or {"question": "login"})
    return r, [json.loads(line) for line in r.text.splitlines()]


def test_stream_reports_progress_then_answer(monkeypatch, tmp_path, fixture_repo):
    read = {"type": "assistant", "message": {"content": [
        {"type": "tool_use", "name": "Read", "input": {"file_path": f"{fixture_repo.resolve()}/Sources/A.swift"}},
        {"type": "tool_use", "name": "Grep", "input": {"pattern": "login"}}]}}
    result = {"type": "result", "subtype": "success", "result": ANSWER, "session_id": SESSION, "total_cost_usd": 0.5}
    body = f"assert sys.stdin.read() == 'login'\nprint({json.dumps(read)!r})\nprint('noise')\nprint({json.dumps(result)!r})\n"
    r, events = stream(monkeypatch, cli(tmp_path, body))
    assert r.status_code == 200
    assert [e.get("text") for e in events[:2]] == ["Reading iOS: Sources/A.swift", "Searching for login"]
    done = events[-1]
    assert done["type"] == "done" and done["response"]["cost_usd"] == 0.5 and len(done["response"]["citations"]) == 2


def test_stream_reports_errors(monkeypatch, tmp_path):
    _, events = stream(monkeypatch, cli(tmp_path, "sys.exit('Please run /login')"))
    assert events[-1]["code"] == "claude_failed" and "logged in" in events[-1]["message"]
    _, events = stream(monkeypatch, "/no/such/claude")
    assert events[-1]["code"] == "claude_unavailable"


def test_stream_timeout_kills_claude(monkeypatch, tmp_path):
    pid_file = tmp_path / "pid"
    body = f"open({str(pid_file)!r}, 'w').write(str(os.getpid()))\ntime.sleep(60)\n"
    _, events = stream(monkeypatch, cli(tmp_path, body), claude_timeout_seconds=1)
    assert events[-1]["code"] == "claude_timeout"
    time.sleep(0.1)
    with pytest.raises(ProcessLookupError):
        os.kill(int(pid_file.read_text()), 0)


def test_fast_mode_uses_fast_model(client, fake):
    client.post("/api/chat", json={"question": "login", "mode": "fast"})
    client.post("/api/chat", json={"question": "login"})
    assert fake.calls[0][0][fake.calls[0][0].index("--model") + 1] == "sonnet"
    assert "--model" not in fake.calls[1][0]


def test_tasks_are_listed_without_prompts(client):
    tasks = client.get("/api/tasks").json()["tasks"]
    assert [t["id"] for t in tasks] == list(TASKS) and len(tasks) == 7
    assert all("prompt" not in t and t["fields"] for t in tasks)


def test_task_builds_prompt_from_inputs(client, fake):
    r = client.post("/api/chat", json={
        "task": "uba_audit", "inputs": {"screen": "Search form"}, "previous_report": "OLD REPORT"})
    assert r.status_code == 200
    sent = fake.calls[0][1]["input"]
    assert "<screen>\nSearch form\n</screen>" in sent and "<previous_report>\nOLD REPORT" in sent
    assert "Changes since the last report" in sent
    assert fake.calls[0][1]["timeout"] == 900


@pytest.mark.parametrize("payload", [
    {"task": "uba_audit", "inputs": {}},
    {"task": "nope", "inputs": {}},
    {"task": "uba_audit", "question": "x", "inputs": {"screen": "a"}},
    {"task": "uba_audit", "inputs": {"screen": "a" * 20_001}},
])
def test_bad_tasks_are_rejected(client, fake, payload):
    assert client.post("/api/chat", json=payload).status_code == 422
    assert fake.calls == []


@pytest.fixture
def git_repo(tmp_path):
    root = tmp_path / "GitApp"
    root.mkdir()

    def git(*args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false",
                        "-c", "core.hooksPath=/dev/null", *args], cwd=root, check=True, capture_output=True)

    git("init", "-q")
    (root / "Package.swift").write_text("one\n")
    git("add", "."), git("commit", "-qm", "first"), git("tag", "v1")
    (root / "Package.swift").write_text("two\n")
    (root / ".env").write_text("TOKEN=hunter2\n")
    (root / "keystore").mkdir()
    (root / "keystore" / "a.txt").write_text("hunter2\n")
    git("add", "-f", "."), git("commit", "-qm", "second change"), git("tag", "v2")
    return root


def test_release_changes_hide_secrets(git_repo):
    s = make_settings(ios_project_path=str(git_repo))
    text = release_changes(validate_repo(s, "ios"), "v1", "v2", s)
    assert "second change" in text and "+two" in text
    assert "hunter2" not in text and ".env" not in text


@pytest.mark.parametrize("base, head", [("--output=/tmp/x", "v2"), ("v1..v2", "v2"), ("missing", "v2"), ("v2", "v1"), ("", "v2")])
def test_release_changes_reject_bad_refs(git_repo, base, head):
    s = make_settings(ios_project_path=str(git_repo))
    with pytest.raises(GitError):
        release_changes(validate_repo(s, "ios"), base, head, s)


def test_refs_endpoint(monkeypatch, git_repo):
    monkeypatch.setattr(main, "settings", make_settings(ios_project_path=str(git_repo)))
    assert {"v1", "v2"} <= set(TestClient(main.app).get("/api/refs?platform=ios").json()["refs"])


def test_open_only_accepts_readable_repo_files(client, monkeypatch, fixture_repo):
    opened = []
    monkeypatch.setattr(main, "open_in_editor", lambda *a: opened.append(a) or True)
    ok = {"platform": "ios", "path": "Sources/Auth/LoginService.swift", "line": 10}
    assert client.post("/api/open", json=ok).status_code == 200
    assert opened == [("ios", fixture_repo.resolve() / ok["path"], 10)]
    for bad in (".env", "../x.swift", "/etc/passwd", "Missing.swift"):
        assert client.post("/api/open", json={**ok, "path": bad}).status_code == 404
    assert len(opened) == 1


def test_other_sites_and_hosts_are_refused(client):
    assert client.get("/api/tasks", headers={"Origin": "https://evil.example"}).status_code == 403
    assert client.get("/api/tasks", headers={"Origin": "http://localhost:5173"}).status_code == 200
    assert client.get("/api/tasks", headers={"Host": "evil.example"}).status_code == 400
