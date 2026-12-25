import subprocess

from app import claude_agent


def test_missing_session_is_reported_clearly(client, monkeypatch):
    sid = "00000000-0000-4000-8000-000000000000"
    failed = subprocess.CompletedProcess([], 1, stdout="", stderr=f"No conversation found with session ID: {sid}")
    monkeypatch.setattr(claude_agent.subprocess, "run", lambda *a, **k: failed)
    r = client.post("/api/chat", json={"question": "more", "session_id": sid})
    assert r.status_code == 502 and r.json()["error"]["code"] == "session_expired"
