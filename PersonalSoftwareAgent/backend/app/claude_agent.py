"""Answers questions by running the local Claude Code CLI against the iOS repo.

Claude gets only the Read, Grep and Glob tools, so it can explore the code but
cannot edit files, run commands or reach the network. It runs under the Claude
Code login of whoever started the backend, which is why this app is for
personal use on that person's Mac only (see README, "AI provider").
"""

import json
import logging
import re
import subprocess
from dataclasses import dataclass
from typing import List, Optional

from .config import SECRET_FILE_GLOBS, Settings
from .repo import RepoInfo, resolve_inside_repo

logger = logging.getLogger("agent")

READ_ONLY_TOOLS = "Read,Grep,Glob"

SYSTEM_PROMPT = """You answer questions about the iOS codebase in the current working directory.
You have read-only access: you can read and search files, but you cannot edit files or run commands. Never claim to have changed anything.
Explore the code before answering. Base every statement on code you actually read; if you could not find something, say so instead of guessing.
Write the answer in Markdown for a developer. Cite code as `relative/path/File.swift:LINE` or `relative/path/File.swift:START-END`, with paths relative to the repository root.
Keep the answer focused on the question. Include short code excerpts only where they help."""

# `path/File.swift:12` or `path/File.swift:12-40`, optionally wrapped in backticks.
CITATION_PATTERN = re.compile(r"([A-Za-z0-9_@+\-./]+\.[A-Za-z0-9]+):(\d+)(?:-(\d+))?")


class ClaudeError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class ClaudeAnswer:
    text: str
    session_id: Optional[str]
    citations: List[dict]
    num_turns: int
    cost_usd: Optional[float]


def _permission_settings() -> str:
    # Claude Code also applies Read deny rules to Grep and Glob.
    deny = [f"Read(**/{glob})" for glob in SECRET_FILE_GLOBS]
    return json.dumps({"permissions": {"deny": deny}})


def build_command(settings: Settings, session_id: Optional[str]) -> List[str]:
    cmd = [
        settings.claude_bin,
        "-p",
        "--output-format", "json",
        "--tools", READ_ONLY_TOOLS,
        "--allowedTools", READ_ONLY_TOOLS,
        "--permission-mode", "dontAsk",
        "--strict-mcp-config",
        "--settings", _permission_settings(),
        "--append-system-prompt", SYSTEM_PROMPT,
    ]
    if settings.claude_model.strip():
        cmd += ["--model", settings.claude_model.strip()]
    if session_id:
        cmd += ["--resume", session_id]
    return cmd


def ask_claude(repo: RepoInfo, question: str, settings: Settings, session_id: Optional[str] = None) -> ClaudeAnswer:
    # The question goes in on stdin, never as an argument, so it cannot be read as a CLI flag.
    try:
        proc = subprocess.run(
            build_command(settings, session_id),
            input=question,
            cwd=str(repo.root),
            capture_output=True,
            text=True,
            timeout=settings.claude_timeout_seconds,
            check=False,
        )
    except FileNotFoundError:
        raise ClaudeError("claude_unavailable", f"Claude Code CLI not found ({settings.claude_bin}). Install it and log in.")
    except subprocess.TimeoutExpired:
        raise ClaudeError("claude_timeout", f"Claude did not answer within {settings.claude_timeout_seconds} seconds.")

    try:
        result = json.loads(proc.stdout)
    except (json.JSONDecodeError, TypeError):
        logger.warning("claude exited %s, stderr=%s", proc.returncode, proc.stderr.strip()[:500])
        raise ClaudeError("claude_failed", _failure_message(proc.stderr))

    if result.get("is_error") or result.get("subtype") != "success":
        logger.warning("claude error result subtype=%s", result.get("subtype"))
        raise ClaudeError("claude_failed", str(result.get("result") or "Claude could not answer this question."))

    text = str(result.get("result") or "").strip()
    return ClaudeAnswer(
        text=text,
        session_id=result.get("session_id"),
        citations=extract_citations(text, repo, settings),
        num_turns=int(result.get("num_turns") or 0),
        cost_usd=result.get("total_cost_usd"),
    )


def _failure_message(stderr: str) -> str:
    lowered = (stderr or "").lower()
    if "login" in lowered or "auth" in lowered or "api key" in lowered:
        return "Claude Code is not logged in. Run `claude` in a terminal, log in, then try again."
    return "Claude Code failed to answer. Check runtime/backend.log."


def extract_citations(text: str, repo: RepoInfo, settings: Settings) -> List[dict]:
    """Collect `path:line` references from the answer that point to real repo files."""
    seen = set()
    citations = []
    for match in CITATION_PATTERN.finditer(text):
        path = match.group(1).removeprefix("./")
        start = int(match.group(2))
        end = int(match.group(3) or start)
        key = (path, start, end)
        if key in seen or resolve_inside_repo(repo, path, settings) is None:
            continue
        seen.add(key)
        citations.append({"path": path, "start_line": start, "end_line": max(start, end), "terms": []})
    return citations
