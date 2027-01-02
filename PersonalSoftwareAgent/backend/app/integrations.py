"""Read-only lookups in Jira and GitLab. Claude itself never gets network access or the tokens."""

import re
from fnmatch import fnmatch
from typing import List, Optional, Tuple
from urllib.parse import quote, unquote, urlsplit

import httpx

from .config import SECRET_DIRS, SECRET_FILE_GLOBS, Settings
from .git_info import MAX_DIFF_CHARS, NOISY_FILES, GitError, cut, default_branch, project_path, release_changes
from .repo import RepoInfo
from .tasks import TASKS, TaskError

TICKET_KEY = re.compile(r"[A-Z][A-Z0-9_]{1,30}-\d{1,9}")
MERGE_REQUEST = re.compile(r"/(.+?)(?:/-)?/merge_requests/(\d+)(?:/.*)?")
MAX_TICKET_CHARS = 30_000
MAX_COMMENTS = 10


def _get(what: str, url: str, **kwargs) -> dict:
    try:
        # Redirects are not followed, so the token only ever goes to the configured address.
        response = httpx.get(url, timeout=30, follow_redirects=False, **kwargs)
    except (httpx.HTTPError, httpx.InvalidURL) as exc:
        raise TaskError(f"{what} could not be reached. Check its address in .env and your VPN.") from exc
    if response.status_code in (401, 403):
        raise TaskError(f"{what} refused the login. Check its token in .env.")
    if response.status_code == 404:
        raise TaskError(f"{what} did not find this, or your token may not see it.")
    if response.status_code != 200:
        raise TaskError(f"{what} answered with an error ({response.status_code}).")
    try:
        data = response.json()
    except ValueError as exc:
        raise TaskError(f"{what} sent a login page instead of data. Check its address and token in .env.") from exc
    if not isinstance(data, dict):
        raise TaskError(f"{what} sent an unexpected answer.")
    return data


# --- Jira

def ticket_key(text: str, settings: Settings) -> Optional[str]:
    """The ticket ID when `text` is only an ID or a link to the configured Jira."""
    text = text.strip()
    if TICKET_KEY.fullmatch(text):
        return text
    base = settings.jira_url.strip().rstrip("/")
    if base and text.startswith(base + "/browse/"):
        match = TICKET_KEY.match(text[len(base) + len("/browse/"):])
        return match.group(0) if match else None
    return None


def jira_ticket(key: str, settings: Settings) -> str:
    base, token = settings.jira_url.strip().rstrip("/"), settings.jira_token.strip()
    if not base or not token:
        raise TaskError(f"To read {key} from Jira, set JIRA_URL, JIRA_EMAIL and JIRA_TOKEN in .env and restart. Or paste the ticket text.")
    email = settings.jira_email.strip()
    # Jira Cloud wants email and token; Jira Server and Data Center want the token alone.
    login = {"auth": (email, token)} if email else {"headers": {"Authorization": f"Bearer {token}"}}
    issue = _get("Jira", f"{base}/rest/api/2/issue/{key}", params={"fields": "*all", "expand": "names"}, **login)
    fields, names = issue.get("fields") or {}, issue.get("names") or {}

    def name_of(field: str) -> str:
        return str((fields.get(field) or {}).get("name") or "-")

    parts = [
        f"{key}: {fields.get('summary') or ''}",
        f"Type: {name_of('issuetype')} | Status: {name_of('status')} | Priority: {name_of('priority')}",
        f"DESCRIPTION\n{fields.get('description') or '(empty)'}",
    ]
    for field, value in fields.items():
        if isinstance(value, str) and value.strip() and "acceptance" in str(names.get(field, "")).lower():
            parts.append(f"{names[field].upper()}\n{value}")
    comments = ((fields.get("comment") or {}).get("comments") or [])[-MAX_COMMENTS:]
    if comments:
        parts.append("LATEST COMMENTS\n" + "\n---\n".join(str(c.get("body") or "") for c in comments))
    return cut("\n\n".join(parts), MAX_TICKET_CHARS, "Ticket")


def fill_tickets(task_id: str, inputs: dict, settings: Settings) -> dict:
    """Replace a ticket ID or link with the text of that ticket."""
    filled = dict(inputs)
    for field in TASKS[task_id].fields:
        key = ticket_key(inputs.get(field.name) or "", settings) if field.kind == "ticket" else None
        if key:
            filled[field.name] = jira_ticket(key, settings)
    return filled


# --- GitLab

def _hidden(path: str, settings: Settings) -> bool:
    *folders, name = path.split("/")
    return (
        any(folder in SECRET_DIRS + settings.excluded_dirs for folder in folders)
        or any(fnmatch(name, glob) for glob in SECRET_FILE_GLOBS + NOISY_FILES)
    )


def _merge_request(link: str, settings: Settings) -> Tuple[str, str]:
    base = settings.gitlab_url.strip().rstrip("/")
    if not base or not settings.gitlab_token.strip():
        raise TaskError("To read a merge request link, set GITLAB_URL and GITLAB_TOKEN in .env and restart. Or enter the branch name.")
    given, allowed = urlsplit(link), urlsplit(base)
    match = MERGE_REQUEST.fullmatch(unquote(given.path)[len(allowed.path):])
    if given.netloc.lower() != allowed.netloc.lower() or not match:
        raise TaskError(f"This is not a merge request link of {allowed.netloc}.")
    return match.group(1), match.group(2)


def _gitlab_changes(repo: RepoInfo, link: str, settings: Settings) -> str:
    project, number = _merge_request(link, settings)
    own = project_path(repo)
    if own.lower() != project.lower():
        raise TaskError(f"This merge request belongs to '{project}', but the selected platform is '{own or repo.name}'. Select the matching platform.")
    data = _get(
        "GitLab",
        f"{settings.gitlab_url.strip().rstrip('/')}/api/v4/projects/{quote(project, safe='')}/merge_requests/{number}/changes",
        headers={"PRIVATE-TOKEN": settings.gitlab_token.strip()},
    )
    files: List[str] = []
    diffs: List[str] = []
    for change in data.get("changes") or []:
        old, new = str(change.get("old_path") or ""), str(change.get("new_path") or "")
        if _hidden(old, settings) or _hidden(new, settings):
            continue
        kind = "added" if change.get("new_file") else "deleted" if change.get("deleted_file") else "changed"
        files.append(f"{kind}: {new}")
        diffs.append(f"--- {old}\n+++ {new}\n{change.get('diff') or '[GitLab left this diff out: too large]'}")
    if not files:
        raise TaskError("This merge request has no code changes to review.")
    note = "\n[GitLab cut this merge request short: some files are missing]" if data.get("overflow") else ""
    return (
        f"MERGE REQUEST\n{data.get('title') or ''}\n{data.get('source_branch')} into {data.get('target_branch')}\n"
        f"{cut(str(data.get('description') or ''), 5_000, 'Description')}\n\n"
        "FILES CHANGED\n" + "\n".join(files) + note + "\n\nDIFF\n" + cut("\n".join(diffs), MAX_DIFF_CHARS, "Diff")
    )


def review_changes(repo: RepoInfo, change: str, target: str, settings: Settings) -> str:
    """The changes of a merge request link, or of a local branch compared with `target`."""
    change, target = change.strip(), target.strip()
    if re.match(r"https?://", change):
        return _gitlab_changes(repo, change, settings)
    target = target or default_branch(repo)
    if not target:
        raise GitError("Fill in 'Merge into': this project has no default branch set.")
    return release_changes(repo, target, change, settings)
