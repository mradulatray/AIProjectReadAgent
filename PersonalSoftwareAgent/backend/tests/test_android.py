import json

import pytest
from fastapi.testclient import TestClient

from app import claude_agent, main
from app.claude_agent import extract_citations
from app.repo import RepoError, resolve_inside_repo, resolve_repos, validate_repo
from tests.conftest import SESSION_ANDROID, SESSION_REPO, make_settings
from tests.test_api import ANSWER, SESSION, FakeClaude


def both(**kw):
    return make_settings(android_project_path=str(SESSION_ANDROID), **kw)


@pytest.fixture(autouse=True)
def fake(monkeypatch):
    f = FakeClaude()
    monkeypatch.setattr(claude_agent.subprocess, "run", f)
    return f


def test_android_repo_validates():
    info = validate_repo(both(), "android")
    assert info.platform == "android" and "settings.gradle" in info.markers


def test_ios_repo_is_not_an_android_project():
    s = make_settings(android_project_path=str(SESSION_REPO))
    with pytest.raises(RepoError) as e:
        validate_repo(s, "android")
    assert e.value.code == "not_android_project"


def test_android_secrets_are_not_readable():
    s = both()
    info = validate_repo(s, "android")
    assert resolve_inside_repo(info, "app/src/main/java/com/x/LoginRepository.kt", s) is not None
    assert resolve_inside_repo(info, "app/google-services.json", s) is None
    assert resolve_inside_repo(info, "keystore/release.txt", s) is None


def test_both_uses_every_configured_repo():
    assert [r.platform for r in resolve_repos(both(), "both")] == ["ios", "android"]
    assert [r.platform for r in resolve_repos(make_settings(), "both")] == ["ios"]


def test_explicit_android_without_config_errors():
    with pytest.raises(RepoError) as e:
        resolve_repos(make_settings(), "android")
    assert e.value.code == "not_configured"


def test_broken_configured_repo_is_reported_in_both_mode():
    with pytest.raises(RepoError):
        resolve_repos(make_settings(android_project_path="/does/not/exist"), "both")


def test_citations_map_to_the_right_platform():
    s = both()
    repos = resolve_repos(s, "both")
    text = (
        "iOS `ios/Sources/Auth/LoginService.swift:10`, Android `android/app/src/main/java/com/x/LoginRepository.kt:2`, "
        f"abs `{SESSION_ANDROID.resolve()}/app/build.gradle:1`, secret `android/app/google-services.json:1`, missing `ios/Nope.swift:1`."
    )
    got = {(c["platform"], c["path"]) for c in extract_citations(text, repos, s)}
    assert got == {
        ("ios", "Sources/Auth/LoginService.swift"),
        ("android", "app/src/main/java/com/x/LoginRepository.kt"),
        ("android", "app/build.gradle"),
    }


def test_chat_both_adds_android_dir_and_denies_secrets(monkeypatch, fake):
    monkeypatch.setattr(main, "settings", both())
    r = TestClient(main.app).post("/api/chat", json={"question": "compare login", "platform": "both"})
    assert r.status_code == 200
    cmd, kwargs = fake.calls[0]
    assert kwargs["cwd"] == str(SESSION_REPO.resolve())
    assert cmd[cmd.index("--add-dir") + 1] == str(SESSION_ANDROID.resolve())
    deny = json.loads(cmd[cmd.index("--settings") + 1])["permissions"]["deny"]
    assert "Read(**/google-services.json)" in deny and "Read(**/keystore/**)" in deny
    assert "Bash" not in cmd and "Edit" not in cmd


def test_chat_android_only_runs_in_android_repo(monkeypatch, fake):
    monkeypatch.setattr(main, "settings", both())
    TestClient(main.app).post("/api/chat", json={"question": "login", "platform": "android"})
    cmd, kwargs = fake.calls[0]
    assert kwargs["cwd"] == str(SESSION_ANDROID.resolve())
    assert "--add-dir" not in cmd


def test_invalid_platform_rejected(monkeypatch, fake):
    monkeypatch.setattr(main, "settings", both())
    assert TestClient(main.app).post("/api/chat", json={"question": "x", "platform": "windows"}).status_code == 422


def test_health_lists_both_repos(monkeypatch):
    monkeypatch.setattr(main, "settings", both())
    body = TestClient(main.app).get("/api/health").json()
    assert body["repos"]["ios"]["valid"] and body["repos"]["android"]["valid"]
    assert body["status"] == "ok"
