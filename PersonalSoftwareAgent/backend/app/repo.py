"""Validation and path guards for the configured iOS repository.

The repository is treated as read-only. Every path that reaches the file
system goes through `resolve_inside_repo`, which rejects anything that would
escape the repository root or point at an excluded or secret file.
"""

import fnmatch
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

from .config import PROJECT_ROOT, SECRET_FILE_GLOBS, Settings


class RepoError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class RepoInfo:
    root: Path
    name: str
    markers: List[str]


def _is_within(path: Path, parent: Path) -> bool:
    try:
        path.relative_to(parent)
        return True
    except ValueError:
        return False


def validate_repo(settings: Settings) -> RepoInfo:
    raw = settings.ios_project_path.strip()
    if not raw:
        raise RepoError("not_configured", "IOS_PROJECT_PATH is not set in .env.")

    candidate = Path(raw).expanduser()
    if not candidate.is_absolute():
        raise RepoError("not_absolute", "IOS_PROJECT_PATH must be an absolute path.")
    if not candidate.exists():
        raise RepoError("not_found", "IOS_PROJECT_PATH does not exist.")

    root = candidate.resolve()
    if not root.is_dir():
        raise RepoError("not_directory", "IOS_PROJECT_PATH must point to a directory.")

    home = Path.home().resolve()
    if root == Path(root.anchor) or root == home:
        raise RepoError("too_broad", "IOS_PROJECT_PATH is too broad (root or home folder).")

    # The agent must never live inside the iOS repo, and the repo must not
    # contain the agent. Either would break the isolation rule.
    if _is_within(PROJECT_ROOT, root) or _is_within(root, PROJECT_ROOT):
        raise RepoError("overlap", "The agent folder and the iOS repo must be separate folders.")

    markers = _detect_markers(root)
    if not markers:
        raise RepoError(
            "not_ios_project",
            "No Xcode project, workspace, Package.swift, Podfile or Swift files found at the top levels.",
        )

    name = root.name
    if settings.ios_project_name.strip():
        expected = settings.ios_project_name.strip()
        names = {name} | {m.rsplit(".", 1)[0] for m in markers if m.endswith((".xcodeproj", ".xcworkspace"))}
        if expected not in names:
            raise RepoError(
                "wrong_project",
                f"Expected project '{expected}' but found {sorted(names)}. Check IOS_PROJECT_PATH.",
            )

    return RepoInfo(root=root, name=name, markers=markers)


def _detect_markers(root: Path) -> List[str]:
    found: List[str] = []
    # Check the top two levels only, so validation stays fast on large repos.
    for entry in root.iterdir():
        if entry.name in ("Package.swift", "Podfile") and entry.is_file():
            found.append(entry.name)
        elif entry.suffix in (".xcodeproj", ".xcworkspace") and entry.is_dir():
            found.append(entry.name)
        elif entry.is_dir() and entry.name not in ("DerivedData", "Pods", ".git"):
            for child in entry.iterdir():
                if child.suffix in (".xcodeproj", ".xcworkspace") and child.is_dir():
                    found.append(f"{entry.name}/{child.name}")
                elif child.suffix == ".swift" and child.is_file():
                    found.append(f"{entry.name}/{child.name}")
                    break
        elif entry.suffix == ".swift" and entry.is_file():
            found.append(entry.name)
    return found


def is_excluded(rel_parts: tuple, settings: Settings) -> bool:
    excluded = set(settings.excluded_dirs)
    return any(part in excluded for part in rel_parts[:-1])


def is_secret_file(name: str) -> bool:
    return any(fnmatch.fnmatch(name, pattern) for pattern in SECRET_FILE_GLOBS)


def resolve_inside_repo(repo: RepoInfo, rel_path: str, settings: Settings) -> Optional[Path]:
    """Return the absolute path for a repo-relative path, or None if it is not allowed."""
    if not rel_path or rel_path.startswith("/") or ".." in Path(rel_path).parts:
        return None
    candidate = (repo.root / rel_path).resolve()
    if not _is_within(candidate, repo.root):
        return None
    rel_parts = candidate.relative_to(repo.root).parts
    if not rel_parts or is_excluded(rel_parts, settings) or is_secret_file(rel_parts[-1]):
        return None
    if not candidate.is_file():
        return None
    return candidate
