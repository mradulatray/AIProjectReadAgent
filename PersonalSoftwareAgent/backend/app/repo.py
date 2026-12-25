"""Validation and path guards for the configured iOS, Android, Web and M Site repositories.

The repositories are treated as read-only. Every path that reaches the file
system goes through `resolve_inside_repo`, which rejects anything that would
escape the repository root or point at an excluded or secret file.
"""

import fnmatch
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Sequence, Union

from .config import PROJECT_ROOT, SECRET_FILE_GLOBS, Settings

PLATFORMS = ("ios", "android", "web", "msite")
# Combined modes: every configured repo. "both" is the older name, kept for existing clients.
ALL_MODES = ("all", "both")
PLATFORM_NAMES = {"ios": "iOS", "android": "Android", "web": "Web", "msite": "M Site"}
ANDROID_ROOT_MARKERS = (
    "settings.gradle", "settings.gradle.kts", "build.gradle", "build.gradle.kts", "gradlew",
)
WEB_ROOT_MARKERS = (
    "package.json", "angular.json", "tsconfig.json", "index.html",
    "vite.config.ts", "vite.config.js", "next.config.js", "next.config.mjs", "next.config.ts",
    "nuxt.config.ts", "nuxt.config.js", "webpack.config.js", "svelte.config.js",
)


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
    platform: str = "ios"


def _is_within(path: Path, parent: Path) -> bool:
    try:
        path.relative_to(parent)
        return True
    except ValueError:
        return False


def _platform_settings(settings: Settings, platform: str) -> tuple:
    """Return (raw path, expected project name, env var name) for a platform."""
    if platform == "ios":
        return settings.ios_project_path, settings.ios_project_name, "IOS_PROJECT_PATH"
    if platform == "android":
        return settings.android_project_path, settings.android_project_name, "ANDROID_PROJECT_PATH"
    if platform == "web":
        return settings.web_project_path, settings.web_project_name, "WEB_PROJECT_PATH"
    if platform == "msite":
        return settings.msite_project_path, settings.msite_project_name, "MSITE_PROJECT_PATH"
    raise RepoError("bad_platform", f"Unknown platform '{platform}'.")


def validate_repo(settings: Settings, platform: str = "ios") -> RepoInfo:
    raw, expected_name, env_var = _platform_settings(settings, platform)
    label = PLATFORM_NAMES[platform]
    raw = raw.strip()
    if not raw:
        raise RepoError("not_configured", f"{env_var} is not set in .env.")

    candidate = Path(raw).expanduser()
    if not candidate.is_absolute():
        raise RepoError("not_absolute", f"{env_var} must be an absolute path.")
    if not candidate.exists():
        raise RepoError("not_found", f"{env_var} does not exist.")

    root = candidate.resolve()
    if not root.is_dir():
        raise RepoError("not_directory", f"{env_var} must point to a directory.")

    home = Path.home().resolve()
    if root == Path(root.anchor) or root == home:
        raise RepoError("too_broad", f"{env_var} is too broad (root or home folder).")

    # The agent must never live inside a repo, and a repo must not contain the
    # agent. Either would break the isolation rule.
    if _is_within(PROJECT_ROOT, root) or _is_within(root, PROJECT_ROOT):
        raise RepoError("overlap", f"The agent folder and the {label} repo must be separate folders.")

    if platform == "ios":
        markers = _detect_markers(root)
        if not markers:
            raise RepoError(
                "not_ios_project",
                "No Xcode project, workspace, Package.swift, Podfile or Swift files found at the top levels.",
            )
    elif platform == "android":
        markers = _detect_android_markers(root)
        if not markers:
            raise RepoError(
                "not_android_project",
                "No Gradle build files (settings.gradle, build.gradle, gradlew) found at the top levels.",
            )
    else:  # web and msite are both web projects
        markers = _detect_web_markers(root)
        if not markers:
            raise RepoError(
                f"not_{platform}_project",
                "No web project files (package.json, angular.json, tsconfig.json, index.html) found at the top levels.",
            )

    name = root.name
    expected = expected_name.strip()
    if expected:
        names = {name}
        if platform == "ios":
            names |= {m.rsplit(".", 1)[0] for m in markers if m.endswith((".xcodeproj", ".xcworkspace"))}
        if expected not in names:
            raise RepoError(
                "wrong_project",
                f"Expected project '{expected}' but found {sorted(names)}. Check {env_var}.",
            )

    return RepoInfo(root=root, name=name, markers=markers, platform=platform)


def resolve_repos(settings: Settings, platform: Union[str, Sequence[str]]) -> List[RepoInfo]:
    """Repos to search for a question.

    A platform name, or a list of them, uses exactly those repos and fails if one is
    not usable. 'all' (or 'both') uses every configured repo.
    """
    if not isinstance(platform, str):
        unknown = [p for p in platform if p not in PLATFORMS]
        if unknown or not platform:
            raise RepoError("bad_platform", f"Unknown platforms {unknown}." if unknown else "Select at least one platform.")
        # PLATFORMS order, without duplicates, whatever order they were selected in.
        return _require_separate([validate_repo(settings, p) for p in PLATFORMS if p in platform])
    if platform in PLATFORMS:
        return [validate_repo(settings, platform)]
    if platform not in ALL_MODES:
        raise RepoError("bad_platform", f"Unknown platform '{platform}'.")

    repos: List[RepoInfo] = []
    first_error: Optional[RepoError] = None
    for plat in PLATFORMS:
        raw, _, _ = _platform_settings(settings, plat)
        if not raw.strip():
            continue  # not configured: skip silently in 'all' mode
        try:
            repos.append(validate_repo(settings, plat))
        except RepoError as exc:
            first_error = first_error or exc
    if first_error is not None:
        raise first_error  # a configured repo is broken: say so rather than silently ignore it
    if not repos:
        raise RepoError(
            "not_configured", "None of IOS_PROJECT_PATH, ANDROID_PROJECT_PATH, WEB_PROJECT_PATH or MSITE_PROJECT_PATH is set in .env."
        )
    return _require_separate(repos)


def _require_separate(repos: List[RepoInfo]) -> List[RepoInfo]:
    for i, a in enumerate(repos):
        for b in repos[i + 1:]:
            if _is_within(a.root, b.root) or _is_within(b.root, a.root):
                raise RepoError(
                    "overlap", f"The {PLATFORM_NAMES[a.platform]} and {PLATFORM_NAMES[b.platform]} repos must be separate folders."
                )
    return repos


def _detect_web_markers(root: Path) -> List[str]:
    found: List[str] = []
    # Top level, plus one level down for monorepos (for example apps/web/package.json).
    for entry in root.iterdir():
        if entry.name in WEB_ROOT_MARKERS and entry.is_file():
            found.append(entry.name)
        elif entry.is_dir() and entry.name not in (".git", "node_modules", "dist", "build", ".next"):
            for child in entry.iterdir():
                if child.name in ("package.json", "angular.json") and child.is_file():
                    found.append(f"{entry.name}/{child.name}")
    return found


def _detect_android_markers(root: Path) -> List[str]:
    found: List[str] = []
    for entry in root.iterdir():
        if entry.name in ANDROID_ROOT_MARKERS and entry.is_file():
            found.append(entry.name)
        elif entry.is_dir() and entry.name not in (".git", ".gradle", "build"):
            for child in entry.iterdir():
                if child.name in ("build.gradle", "build.gradle.kts", "AndroidManifest.xml") and child.is_file():
                    found.append(f"{entry.name}/{child.name}")
    return found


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
