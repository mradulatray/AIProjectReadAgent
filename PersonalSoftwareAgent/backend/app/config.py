from functools import lru_cache
from pathlib import Path
from typing import List

from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]
FRONTEND_DIST = PROJECT_ROOT / "frontend" / "dist"
NETWORK_PASSWORD_MIN_CHARS = 10
RUNTIME_DIR = PROJECT_ROOT / "runtime"

# Directories that are never searched or read, wherever they appear in the repo.
DEFAULT_EXCLUDED_DIRS = [
    ".git",
    "DerivedData",
    "Pods",
    "Carthage",
    "build",
    "Build",
    ".build",
    ".swiftpm",
    "node_modules",
    "xcuserdata",
    ".idea",
    # Android
    ".gradle",
    "keystore",
    "captures",
    # Web
    "dist",
    ".next",
    ".nuxt",
    ".angular",
    ".svelte-kit",
    ".turbo",
    ".cache",
    "coverage",
]

# Directories whose contents may hold credentials. Claude is denied Read access to them.
SECRET_DIRS = ["keystore"]

# Files that may hold credentials. They are never searched or returned.
SECRET_FILE_GLOBS = [
    ".env",
    ".env.*",
    "*.p12",
    "*.pem",
    "*.key",
    "*.mobileprovision",
    "*.cer",
    "*.keystore",
    "*.jks",
    "*.netrc",
    "*secret*",
    "*Secret*",
    "*credential*",
    "*Credential*",
    "GoogleService-Info.plist",
    # Android
    "google-services.json",
    "keystore.properties",
    "local.properties",
    "*.apks",
    "*.aab",
    # Web
    ".npmrc",
    ".yarnrc.yml",
]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Absolute path to the iOS repository. Required.
    ios_project_path: str = ""
    # Optional: the expected project name. If set, the repo must match it.
    ios_project_name: str = ""
    # Absolute path to the Android repository. Optional; enables Android questions.
    android_project_path: str = ""
    android_project_name: str = ""
    # Absolute path to the Web repository. Optional; enables Web questions.
    web_project_path: str = ""
    web_project_name: str = ""
    # Absolute path to the M Site (mobile web) repository. Optional; enables M Site questions.
    msite_project_path: str = ""
    msite_project_name: str = ""
    # Extra directory names to exclude, comma separated.
    extra_excluded_dirs: str = ""

    # Claude Code CLI. It runs under the login of whoever starts the backend.
    claude_bin: str = "claude"
    # Empty uses the CLI's default model.
    claude_model: str = ""
    # Model for the "Fast" switch. "Detailed" uses claude_model.
    claude_fast_model: str = "sonnet"
    claude_timeout_seconds: int = 300
    # The tools read much more code than a single question.
    task_timeout_seconds: int = 900
    # Below this self-rated confidence (0-100) the agent asks clarifying questions before answering.
    confidence_threshold: int = 80
    question_max_chars: int = 2_000

    # Jira and GitLab, for ticket IDs and merge request links. Read-only tokens are enough.
    jira_url: str = ""
    jira_email: str = ""  # Jira Cloud only
    jira_token: str = ""
    gitlab_url: str = ""
    gitlab_token: str = ""

    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    log_level: str = "INFO"
    # Set to let other devices on the network use the dashboard after logging in. Empty: this Mac only.
    network_password: str = ""

    @property
    def network_enabled(self) -> bool:
        return len(self.network_password.strip()) >= NETWORK_PASSWORD_MIN_CHARS

    @property
    def bind_host(self) -> str:
        return "0.0.0.0" if self.network_enabled else "127.0.0.1"

    @property
    def excluded_dirs(self) -> List[str]:
        extra = [d.strip() for d in self.extra_excluded_dirs.split(",") if d.strip()]
        return DEFAULT_EXCLUDED_DIRS + extra

    @property
    def cors_origin_list(self) -> List[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
