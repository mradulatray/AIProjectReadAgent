import pytest
from fastapi.testclient import TestClient

from app import claude_agent, main
from app.claude_agent import build_system_prompt, extract_citations
from app.repo import RepoError, resolve_inside_repo, resolve_repos, validate_repo
from tests.conftest import SESSION_ANDROID, SESSION_REPO, SESSION_WEB, make_settings
from tests.test_api import FakeClaude


def all_three(**kw):
    return make_settings(android_project_path=str(SESSION_ANDROID), web_project_path=str(SESSION_WEB), **kw)


@pytest.fixture(autouse=True)
def fake(monkeypatch):
    f = FakeClaude()
    monkeypatch.setattr(claude_agent.subprocess, "run", f)
    return f


def test_web_repo_validates():
    info = validate_repo(all_three(), "web")
    assert info.platform == "web" and "package.json" in info.markers


def test_ios_repo_is_not_a_web_project():
    with pytest.raises(RepoError) as e:
        validate_repo(make_settings(web_project_path=str(SESSION_REPO)), "web")
    assert e.value.code == "not_web_project"


def test_web_secrets_and_build_output_are_not_readable():
    s = all_three()
    info = validate_repo(s, "web")
    assert resolve_inside_repo(info, "src/auth/login.ts", s) is not None
    assert resolve_inside_repo(info, ".npmrc", s) is None
    assert resolve_inside_repo(info, "dist/bundle.js", s) is None


def test_all_uses_every_configured_repo_and_both_is_an_alias():
    s = all_three()
    assert [r.platform for r in resolve_repos(s, "all")] == ["ios", "android", "web"]
    assert [r.platform for r in resolve_repos(s, "both")] == ["ios", "android", "web"]


def test_prompt_names_all_three_platforms():
    prompt = build_system_prompt(resolve_repos(all_three(), "all"))
    assert "iOS, Android and Web" in prompt and "`web/<path>:LINE`" in prompt


def test_citations_map_to_web():
    s = all_three()
    got = extract_citations("See `web/src/auth/login.ts:1` and `web/.npmrc:1`.", resolve_repos(s, "all"), s)
    assert [(c["platform"], c["path"]) for c in got] == [("web", "src/auth/login.ts")]


def test_chat_all_adds_android_and_web_dirs(monkeypatch, fake):
    monkeypatch.setattr(main, "settings", all_three())
    r = TestClient(main.app).post("/api/chat", json={"question": "compare login", "platform": "all"})
    assert r.status_code == 200
    cmd, kwargs = fake.calls[0]
    assert kwargs["cwd"] == str(SESSION_REPO.resolve())
    added = [cmd[i + 1] for i, a in enumerate(cmd) if a == "--add-dir"]
    assert added == [str(SESSION_ANDROID.resolve()), str(SESSION_WEB.resolve())]


def test_chat_web_only_runs_in_web_repo(monkeypatch, fake):
    monkeypatch.setattr(main, "settings", all_three())
    TestClient(main.app).post("/api/chat", json={"question": "login", "platform": "web"})
    cmd, kwargs = fake.calls[0]
    assert kwargs["cwd"] == str(SESSION_WEB.resolve()) and "--add-dir" not in cmd


def test_health_lists_web(monkeypatch):
    monkeypatch.setattr(main, "settings", all_three())
    body = TestClient(main.app).get("/api/health").json()
    assert body["repos"]["web"]["valid"] and body["status"] == "ok"
