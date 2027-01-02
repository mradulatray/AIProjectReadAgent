import httpx
import pytest

from app import integrations
from app.git_info import GitError, project_path
from app.integrations import fill_tickets, review_changes, ticket_key
from app.repo import validate_repo
from app.tasks import TaskError
from tests.conftest import make_settings
from tests.test_features import git_repo  # noqa: F401

JIRA = {"jira_url": "https://jira.example.com/", "jira_email": "me@example.com", "jira_token": "t0ken"}
GITLAB = {"gitlab_url": "http://gitlab.example.com", "gitlab_token": "t0ken"}
LINK = "http://gitlab.example.com/group/app/-/merge_requests/12/diffs"


@pytest.fixture
def web(monkeypatch):
    state = {"calls": [], "status": 200, "json": {}}

    def get(url, **kwargs):
        state["calls"].append((url, kwargs))
        return httpx.Response(state["status"], json=state["json"])

    monkeypatch.setattr(integrations.httpx, "get", get)
    return state


def test_only_a_lone_id_or_own_link_is_a_ticket():
    s = make_settings(**JIRA)
    assert ticket_key(" APP-12 ", s) == "APP-12"
    assert ticket_key("https://jira.example.com/browse/APP-12?focus=1", s) == "APP-12"
    for text in ("Fix APP-12 please", "https://evil.example.com/browse/APP-12", "Search form", ""):
        assert ticket_key(text, s) is None


def test_ticket_text_replaces_the_id(web):
    web["json"] = {
        "names": {"customfield_1": "Acceptance Criteria", "customfield_2": "Other"},
        "fields": {"summary": "Add filter", "description": "As a user", "issuetype": {"name": "Story"}, "priority": None,
                   "customfield_1": "Must work offline", "customfield_2": "noise", "comment": {"comments": [{"body": "Agreed"}]}},
    }
    text = fill_tickets("requirement_plan", {"requirement": "APP-12"}, make_settings(**JIRA))["requirement"]
    for expected in ("APP-12: Add filter", "As a user", "Type: Story", "Must work offline", "Agreed"):
        assert expected in text
    assert "noise" not in text
    url, kwargs = web["calls"][0]
    assert url == "https://jira.example.com/rest/api/2/issue/APP-12"
    assert kwargs["auth"] == ("me@example.com", "t0ken") and kwargs["follow_redirects"] is False


def test_jira_server_uses_a_bearer_token(web):
    fill_tickets("test_cases", {"feature": "APP-12"}, make_settings(**{**JIRA, "jira_email": ""}))
    assert web["calls"][0][1]["headers"] == {"Authorization": "Bearer t0ken"}


def test_plain_text_needs_no_jira(web):
    assert fill_tickets("requirement_plan", {"requirement": "Add a filter"}, make_settings())["requirement"] == "Add a filter"
    assert web["calls"] == []


@pytest.mark.parametrize("status", [302, 401, 404, 500])
def test_lookup_errors_are_explained_without_the_token(web, status):
    web["status"] = status
    with pytest.raises(TaskError) as error:
        fill_tickets("requirement_plan", {"requirement": "APP-12"}, make_settings(**JIRA))
    assert "Jira" in str(error.value) and "t0ken" not in str(error.value)


def test_missing_settings_are_explained(client):
    r = client.post("/api/chat", json={"task": "requirement_plan", "inputs": {"requirement": "APP-12"}})
    assert r.status_code == 422 and "JIRA_TOKEN" in r.json()["error"]["message"]


@pytest.fixture
def own_project(monkeypatch):
    monkeypatch.setattr(integrations, "project_path", lambda repo: "group/app")


def test_merge_request_hides_secret_files(web, own_project, settings):
    web["json"] = {"title": "New login", "source_branch": "f", "target_branch": "main", "overflow": True, "changes": [
        {"old_path": "A.swift", "new_path": "A.swift", "diff": "+one"},
        {"old_path": ".env", "new_path": ".env", "diff": "+hunter2"},
        {"old_path": "keystore/x.txt", "new_path": "moved.txt", "diff": "+hunter2"}]}
    s = make_settings(**GITLAB)
    text = review_changes(validate_repo(s, "ios"), LINK, "", s)
    assert "New login" in text and "+one" in text and "hunter2" not in text and "cut this merge request short" in text
    url, kwargs = web["calls"][0]
    assert url == "http://gitlab.example.com/api/v4/projects/group%2Fapp/merge_requests/12/changes"
    assert kwargs["headers"] == {"PRIVATE-TOKEN": "t0ken"}


@pytest.mark.parametrize("link", [
    "http://evil.example.com/group/app/-/merge_requests/12", "http://gitlab.example.com/group/app",
    "http://gitlab.example.com@evil.example.com/group/app/-/merge_requests/12",
    "http://gitlab.example.com/other/app/-/merge_requests/12",
])
def test_other_links_never_cause_a_request(web, own_project, link):
    s = make_settings(**GITLAB)
    with pytest.raises(TaskError):
        review_changes(validate_repo(s, "ios"), link, "", s)
    assert web["calls"] == []


def test_branch_review_needs_no_gitlab(web, git_repo):  # noqa: F811
    s = make_settings(ios_project_path=str(git_repo))
    repo = validate_repo(s, "ios")
    assert "+two" in review_changes(repo, "v2", "v1", s)
    with pytest.raises(GitError, match="Merge into"):
        review_changes(repo, "v2", "", s)
    assert web["calls"] == []


@pytest.mark.parametrize("url", [
    "http://user:pw@gitlab.example.com/group/sub/app.git", "git@gitlab.example.com:group/sub/app.git",
    "ssh://git@gitlab.example.com:22/group/sub/app",
])
def test_project_path(git_repo, url):  # noqa: F811
    import subprocess
    subprocess.run(["git", "remote", "add", "origin", url], cwd=git_repo, check=True)
    assert project_path(validate_repo(make_settings(ios_project_path=str(git_repo)), "ios")) == "group/sub/app"
