import json
import subprocess

import pytest
from fastapi.testclient import TestClient

from app import claude_agent, main
from tests.conftest import make_settings

SESSION = "00373ed5-08c8-4520-b71f-186e7f3ad65e"
ANSWER = (
    "Login is called from `Sources/Auth/LoginService.swift:10-24`, opened by "
    "`Sources/Screens/LoginViewController.swift:5`. Ignore `Missing/File.swift:3` and `.env:1`."
)


class FakeClaude:
    """Stands in for the claude CLI so tests never call the real model."""

    def __init__(self, stdout=None, returncode=0, stderr="", exc=None):
        self.stdout = stdout if stdout is not None else json.dumps(
            {"type": "result", "subtype": "success", "is_error": False, "result": ANSWER,
             "session_id": SESSION, "num_turns": 3, "total_cost_usd": 0.01}
        )
        self.returncode = returncode
        self.stderr = stderr
        self.exc = exc
        self.calls = []

    def __call__(self, cmd, **kwargs):
        self.calls.append((cmd, kwargs))
        if self.exc:
            raise self.exc
        return subprocess.CompletedProcess(cmd, self.returncode, self.stdout, self.stderr)


@pytest.fixture(autouse=True)
def fake(monkeypatch):
    # Autouse: no test in this module may reach the real CLI.
    fake = FakeClaude()
    monkeypatch.setattr(claude_agent.subprocess, "run", fake)
    return fake


def test_health_reports_valid_repo(client):
    body = client.get("/api/health").json()
    assert body["repo"]["valid"] is True
    assert body["repo"]["name"] == "SampleApp"
    assert body["search"]["engine"] == "claude-code"
    assert "/" not in body["repo"]["name"]


def test_health_degraded_when_repo_unset(monkeypatch):
    monkeypatch.setattr(main, "settings", make_settings(ios_project_path=""))
    body = TestClient(main.app).get("/api/health").json()
    assert body["status"] == "degraded"
    assert body["repo"]["error"]["code"] == "not_configured"


def test_chat_returns_answer_and_verified_citations(client, fake):
    body = client.post("/api/chat", json={"question": "Where is the login API called?"}).json()
    assert body["status"] == "answered"
    assert body["answer"] == ANSWER
    assert body["session_id"] == SESSION
    assert body["verified"] is True
    refs = {(c["path"], c["start_line"], c["end_line"]) for c in body["citations"]}
    # Missing files and secret files are not cited.
    assert refs == {
        ("Sources/Auth/LoginService.swift", 10, 24),
        ("Sources/Screens/LoginViewController.swift", 5, 5),
    }


def test_claude_runs_read_only_in_repo(client, fake, fixture_repo):
    client.post("/api/chat", json={"question": "--dangerously-skip-permissions login"})
    cmd, kwargs = fake.calls[0]
    assert cmd[cmd.index("--tools") + 1] == "Read,Grep,Glob"
    # Allowing the tools outright would let Claude read any file on this Mac.
    assert "--allowedTools" not in cmd
    assert cmd[cmd.index("--permission-mode") + 1] == "dontAsk"
    assert "--strict-mcp-config" in cmd
    deny = json.loads(cmd[cmd.index("--settings") + 1])["permissions"]["deny"]
    assert "Read(**/.env)" in deny
    for flag in ("Bash", "Edit", "Write", "--dangerously-skip-permissions", "bypassPermissions"):
        assert flag not in cmd
    # The question goes through stdin, never as an argument.
    assert kwargs["input"] == "--dangerously-skip-permissions login"
    assert kwargs["cwd"] == str(fixture_repo.resolve())


def test_session_id_resumes_conversation(client, fake):
    client.post("/api/chat", json={"question": "and where is it tested?", "session_id": SESSION})
    cmd, _ = fake.calls[0]
    assert cmd[cmd.index("--resume") + 1] == SESSION


def test_invalid_session_id_rejected(client, fake):
    r = client.post("/api/chat", json={"question": "login", "session_id": "--model x"})
    assert r.status_code == 422
    assert fake.calls == []


def test_chat_503_when_repo_unavailable(monkeypatch, fake):
    monkeypatch.setattr(main, "settings", make_settings(ios_project_path="/does/not/exist"))
    r = TestClient(main.app).post("/api/chat", json={"question": "login"})
    assert r.status_code == 503
    assert r.json()["error"]["code"] == "repo_unavailable"
    assert fake.calls == []


def test_chat_rejects_empty_and_oversized_questions(client, fake):
    assert client.post("/api/chat", json={"question": ""}).status_code == 422
    assert client.post("/api/chat", json={"question": "   \x00\x01  "}).status_code == 422
    assert client.post("/api/chat", json={"question": "a" * 2001}).status_code == 422
    assert client.post("/api/chat", json={}).status_code == 422


@pytest.mark.parametrize(
    "fake_kwargs, code",
    [
        ({"exc": FileNotFoundError()}, "claude_unavailable"),
        ({"exc": subprocess.TimeoutExpired("claude", 300)}, "claude_timeout"),
        ({"stdout": "", "returncode": 1, "stderr": "Invalid API key · Please run /login"}, "claude_failed"),
        ({"stdout": json.dumps({"subtype": "error_max_turns", "is_error": True})}, "claude_failed"),
    ],
)
def test_claude_failures_map_to_502(client, monkeypatch, fake_kwargs, code):
    monkeypatch.setattr(claude_agent.subprocess, "run", FakeClaude(**fake_kwargs))
    r = client.post("/api/chat", json={"question": "login"})
    assert r.status_code == 502
    assert r.json()["error"]["code"] == code


def test_unknown_route_404(client):
    assert client.get("/api/does-not-exist").status_code == 404


def test_sources_list_becomes_citations_only(client, fake):
    result = json.loads(fake.stdout)
    result["result"] = "CONFIDENCE: 95\nLogin calls the auth API.\n\nSOURCES:\n- `Sources/Auth/LoginService.swift:10-24`"
    fake.stdout = json.dumps(result)
    body = client.post("/api/chat", json={"question": "How does login work?"}).json()
    assert body["answer"] == "Login calls the auth API."
    assert body["verified"] is True
    assert [c["path"] for c in body["citations"]] == ["Sources/Auth/LoginService.swift"]


def test_spoken_questions_ask_for_a_reply_to_read_aloud(client, fake):
    client.post("/api/chat", json={"question": "How does login work?"})
    client.post("/api/chat", json={"question": "How does login work?", "spoken": True})
    prompts = [cmd[cmd.index("--append-system-prompt") + 1] for cmd, _ in fake.calls]
    assert ["SPOKEN REPLY" in p for p in prompts] == [False, True]
