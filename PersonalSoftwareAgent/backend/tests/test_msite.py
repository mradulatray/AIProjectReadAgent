import shutil

import pytest
from fastapi.testclient import TestClient

from app import claude_agent, main
from app.claude_agent import build_system_prompt, extract_citations
from app.repo import RepoError, resolve_repos, validate_repo
from tests.conftest import SESSION_ANDROID, SESSION_REPO, SESSION_WEB, make_settings
from tests.test_api import FakeClaude


@pytest.fixture
def msite(tmp_path):
    root = tmp_path / "SampleMsite"
    shutil.copytree(SESSION_WEB, root)
    return root.resolve()


@pytest.fixture
def all_four(msite):
    return make_settings(
        android_project_path=str(SESSION_ANDROID), web_project_path=str(SESSION_WEB), msite_project_path=str(msite)
    )


@pytest.fixture(autouse=True)
def fake(monkeypatch):
    f = FakeClaude()
    monkeypatch.setattr(claude_agent.subprocess, "run", f)
    return f


def test_ios_repo_is_not_an_msite_project():
    with pytest.raises(RepoError) as e:
        validate_repo(make_settings(msite_project_path=str(SESSION_REPO)), "msite")
    assert e.value.code == "not_msite_project"


def test_all_includes_msite_in_prompt_and_citations(all_four):
    repos = resolve_repos(all_four, "all")
    assert [r.platform for r in repos] == ["ios", "android", "web", "msite"]
    assert "iOS, Android, Web and M Site" in build_system_prompt(repos)
    got = extract_citations("`msite/src/auth/login.ts:1` `msite/.npmrc:1`", repos, all_four)
    assert [(c["platform"], c["path"]) for c in got] == [("msite", "src/auth/login.ts")]


def test_chat_msite_only_runs_in_msite_repo(monkeypatch, fake, all_four, msite):
    monkeypatch.setattr(main, "settings", all_four)
    r = TestClient(main.app).post("/api/chat", json={"question": "login", "platform": "msite"})
    assert r.status_code == 200
    cmd, kwargs = fake.calls[0]
    assert kwargs["cwd"] == str(msite) and "--add-dir" not in cmd


def test_unconfigured_msite_is_reported_without_breaking_others(client, fake):
    body = client.get("/api/health").json()
    assert body["status"] == "ok" and body["repos"]["msite"]["configured"] is False
    r = client.post("/api/chat", json={"question": "login", "platform": "msite"})
    assert r.status_code == 503 and "MSITE_PROJECT_PATH" in r.json()["error"]["message"]
    assert client.post("/api/chat", json={"question": "login", "platform": "all"}).status_code == 200


def test_only_selected_platforms_are_read(monkeypatch, fake, all_four):
    monkeypatch.setattr(main, "settings", all_four)
    client = TestClient(main.app)
    # Order and duplicates in the request do not matter.
    r = client.post("/api/chat", json={"question": "login", "platforms": ["android", "ios", "android"]})
    assert r.status_code == 200
    cmd, kwargs = fake.calls[0]
    assert kwargs["cwd"] == str(SESSION_REPO.resolve())
    assert [cmd[i + 1] for i, a in enumerate(cmd) if a == "--add-dir"] == [str(SESSION_ANDROID.resolve())]

    client.post("/api/chat", json={"question": "login", "platforms": ["android"]})
    cmd, kwargs = fake.calls[1]
    assert kwargs["cwd"] == str(SESSION_ANDROID.resolve()) and "--add-dir" not in cmd


def test_selection_must_be_valid_and_configured(client, fake):
    assert client.post("/api/chat", json={"question": "x", "platforms": []}).status_code == 422
    assert client.post("/api/chat", json={"question": "x", "platforms": ["windows"]}).status_code == 422
    assert client.post("/api/chat", json={"question": "x", "platforms": ["ios", "msite"]}).status_code == 503
    assert fake.calls == []


def test_prompt_treats_selected_platforms_as_the_scope(all_four):
    prompt = build_system_prompt(resolve_repos(all_four, ["ios", "msite"]))
    assert "already chosen the platforms in the app: iOS, M Site." in prompt
    assert "Never ask which platform" in prompt and "{platforms}" not in prompt
    assert "in the app: Android." in build_system_prompt(resolve_repos(all_four, ["android"]))
