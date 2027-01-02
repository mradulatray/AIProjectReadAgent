"""Read-only git queries for the release check. Claude itself never gets to run git."""

import os
import re
import subprocess
from typing import List

from .config import SECRET_DIRS, SECRET_FILE_GLOBS, Settings
from .repo import RepoInfo

REF = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/+@-]{0,199}$")
MAX_LOG_CHARS = 15_000
MAX_STAT_CHARS = 25_000
MAX_DIFF_CHARS = 150_000
NOISY_FILES = ["package-lock.json", "yarn.lock", "Podfile.lock", "*.pbxproj", "*.min.js", "*.svg", "*.map"]


class GitError(Exception):
    pass


def _git(repo: RepoInfo, *args: str) -> str:
    try:
        proc = subprocess.run(
            ["git", "-c", "core.fsmonitor=false", "--no-pager", *args],
            cwd=str(repo.root), capture_output=True, text=True, errors="replace", timeout=60, check=False,
            env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"},
        )
    except (OSError, subprocess.TimeoutExpired):
        raise GitError("Git did not respond for this project.")
    if proc.returncode != 0:
        raise GitError("Git could not read this project's history.")
    return proc.stdout


def list_refs(repo: RepoInfo) -> List[str]:
    """Branches and tags, most recent first."""
    out = _git(
        repo, "for-each-ref", "--count=300", "--sort=-creatordate", "--format=%(refname:short)",
        "refs/heads", "refs/tags", "refs/remotes",
    )
    return [r for r in out.splitlines() if REF.match(r) and not r.endswith("/HEAD")]


def _commit(repo: RepoInfo, ref: str) -> str:
    ref = ref.strip()
    if not REF.match(ref) or ".." in ref:
        raise GitError(f"'{ref[:80]}' is not a valid branch or tag name.")
    try:
        return _git(repo, "rev-parse", "--verify", "--quiet", "--end-of-options", ref + "^{commit}").strip()
    except GitError:
        raise GitError(f"Branch or tag '{ref}' was not found in {repo.name}. Fetch it first if it is new.")


def cut(text: str, limit: int, what: str) -> str:
    return text if len(text) <= limit else text[:limit] + f"\n[{what} cut short: {len(text) - limit} more characters not shown]"


def default_branch(repo: RepoInfo) -> str:
    try:
        return _git(repo, "symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD").strip()
    except GitError:
        return ""


def project_path(repo: RepoInfo) -> str:
    """`group/project` from the address of the origin remote, or an empty string."""
    try:
        url = _git(repo, "remote", "get-url", "origin").strip()
    except GitError:
        return ""
    match = re.match(r"(?:[a-z+]+://[^/]+/|[^/:]+:)(.+?)(?:\.git)?/?$", url)
    return match.group(1) if match else ""


def release_changes(repo: RepoInfo, base: str, head: str, settings: Settings) -> str:
    a, b = _commit(repo, base), _commit(repo, head)
    hidden = SECRET_FILE_GLOBS + NOISY_FILES + [f"{d}/**" for d in SECRET_DIRS + settings.excluded_dirs]
    paths = ["--", "."] + [f":(exclude,glob)**/{pattern}" for pattern in hidden]
    diff_args = ["diff", "--no-ext-diff", "--no-textconv", "--no-color", "--relative", f"{a}...{b}"]
    try:
        log = _git(repo, "log", "--no-color", "--no-merges", "--format=%h %s", f"{a}..{b}", *paths)
        stat = _git(repo, *diff_args[:-1], "--stat=200", diff_args[-1], *paths)
        diff = _git(repo, *diff_args, *paths)
    except GitError:
        raise GitError(f"'{base}' and '{head}' could not be compared. They may not share any history.")
    if not diff.strip():
        raise GitError(f"No code changes found going from '{base}' to '{head}'. Check that the older version is first.")
    return (
        f"COMMITS\n{cut(log, MAX_LOG_CHARS, 'Commit list')}\n\n"
        f"FILES CHANGED\n{cut(stat, MAX_STAT_CHARS, 'File list')}\n\n"
        f"DIFF\n{cut(diff, MAX_DIFF_CHARS, 'Diff')}"
    )
