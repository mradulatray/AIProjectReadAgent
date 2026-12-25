"""Answers questions by running the local Claude Code CLI against the iOS, Android, Web and M Site repos.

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

from .config import SECRET_DIRS, SECRET_FILE_GLOBS, Settings
from .repo import PLATFORM_NAMES, RepoInfo, resolve_inside_repo

logger = logging.getLogger("agent")

READ_ONLY_TOOLS = "Read,Grep,Glob"

PLATFORM_LABELS = {
    "ios": "iOS (Swift)",
    "android": "Android (Kotlin/Java)",
    "web": "Web (JavaScript/TypeScript)",
    "msite": "M Site (mobile website, JavaScript/TypeScript)",
}
CITE_EXAMPLES = {"ios": "File.swift", "android": "File.kt", "web": "file.ts", "msite": "file.ts"}

COMMON_PROMPT = """You have read-only access: you can read and search files, but you cannot edit files or run commands. Never claim to have changed anything.
Explore the code before answering. Base every statement on code you actually read; if you could not find something, say so instead of guessing.
Write the answer in Markdown for a developer. If the user asks for a format, such as a table, use it; when comparing platforms in a table, include a platform column or one column per platform.
ANSWER QUALITY: relevance and accuracy matter more than brevity. Answer exactly what was asked, starting with the direct answer. Then include every detail that is needed to fully and correctly answer it (the relevant files, functions, flow steps, conditions, and short code excerpts), and nothing unrelated. Do not pad: no preamble, no recap, no generic background, no speculation. Trace the real code path end to end and verify each claim in the code before stating it; cite each claim with `path:line`. If something is unclear or not found, say so rather than guessing.
Always write each cited path in full, from the repository root. Never shorten it to a folder name or write it relative to another file.

CONFIDENCE PROTOCOL (mandatory). The very first line of every reply must be exactly `CONFIDENCE: <0-100>`, your honest confidence that you can answer the user's question correctly and completely.
- The user has already chosen the platforms in the app: {platforms}. Never ask which platform they mean. Unless the question itself names fewer, cover every one of them, and say so if one has no matching code.
- When the question matches several screens, buttons, flows or versions (for example old and new), do not ask which one. Explore them and cover each of them, clearly labelled, most likely meaning first. This is not a reason to rate low.
- Rate low (below {threshold}) only when you cannot tell what is being asked even after exploring the code, or when the possible meanings are so different or so many that covering them would not be useful.
- If your confidence is below {threshold}: after that first line write ONLY 1-3 short, specific clarifying questions as a bullet list. Do not attempt an answer yet.
- If your confidence is {threshold} or higher: after that first line write the answer.
- When the user replies to your clarifying questions, re-explore if needed and then give the accurate answer (it should now be {threshold}+ confidence; only ask again if something essential is still missing)."""


def build_system_prompt(repos: List[RepoInfo], threshold: int = 80) -> str:
    selected = ", ".join(PLATFORM_NAMES[r.platform] for r in repos)
    common = COMMON_PROMPT.replace("{threshold}", str(threshold)).replace("{platforms}", selected)
    if len(repos) == 1:
        repo = repos[0]
        ext = CITE_EXAMPLES[repo.platform]
        return (
            f"You answer questions about the {PLATFORM_LABELS[repo.platform]} codebase in the current working directory.\n"
            f"{common}\n"
            f"Cite code as `relative/path/{ext}:LINE` or `relative/path/{ext}:START-END`, with paths relative to the repository root."
        )
    lines = [f"- {PLATFORM_LABELS[r.platform]}: {r.root}  (cite as `{r.platform}/<path relative to that repo root>`)" for r in repos]
    names = [PLATFORM_NAMES[r.platform] for r in repos]
    joined = " and ".join(names) if len(names) == 2 else ", ".join(names[:-1]) + " and " + names[-1]
    prefixes = " or ".join(f"`{r.platform}/<path>:LINE`" for r in repos)
    return (
        f"You answer questions about the {joined} codebases of the same product. {len(repos)} repositories are readable:\n"
        + "\n".join(lines) + "\n"
        "Search the repository that matches the question. When the question compares platforms, read each relevant repository and say clearly which behaviour belongs to which platform. "
        "If the question names one platform, use only that repository.\n"
        f"{common}\n"
        f"Cite code as {prefixes} (or `:START-END`), with the path relative to that platform's repository root."
    )


# `path/File.swift:12` or `path/File.swift:12-40`, optionally wrapped in backticks.
CITATION_PATTERN = re.compile(r"([A-Za-z0-9_@+\-./]+\.[A-Za-z0-9]+):(\d+)(?:-(\d+))?")


CONFIDENCE_PATTERN = re.compile(r"^\s*\**CONFIDENCE:?\**\s*(\d{1,3})\s*%?\**[ \t]*\n?", re.IGNORECASE)


def parse_confidence(text: str, threshold: int):
    """Split the leading `CONFIDENCE: N` line from the reply.

    Returns (body, confidence, needs_clarification). A reply without the line is
    treated as an ordinary answer (confidence None).
    """
    match = CONFIDENCE_PATTERN.match(text)
    if not match:
        return text.strip(), None, False
    confidence = min(100, int(match.group(1)))
    return text[match.end():].strip(), confidence, confidence < threshold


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
    confidence: Optional[int] = None
    needs_clarification: bool = False


def _permission_settings() -> str:
    # Claude Code also applies Read deny rules to Grep and Glob.
    deny = [f"Read(**/{glob})" for glob in SECRET_FILE_GLOBS]
    deny += [f"Read(**/{d}/**)" for d in SECRET_DIRS]
    return json.dumps({"permissions": {"deny": deny}})


def build_command(settings: Settings, session_id: Optional[str], repos: List[RepoInfo]) -> List[str]:
    cmd = [
        settings.claude_bin,
        "-p",
        "--output-format", "json",
        "--tools", READ_ONLY_TOOLS,
        "--allowedTools", READ_ONLY_TOOLS,
        "--permission-mode", "dontAsk",
        "--strict-mcp-config",
        "--settings", _permission_settings(),
        "--append-system-prompt", build_system_prompt(repos, settings.confidence_threshold),
    ]
    # The first repo is the working directory; any others are added as readable folders.
    for extra in repos[1:]:
        cmd += ["--add-dir", str(extra.root)]
    if settings.claude_model.strip():
        cmd += ["--model", settings.claude_model.strip()]
    if session_id:
        cmd += ["--resume", session_id]
    return cmd


def ask_claude(repos: List[RepoInfo], question: str, settings: Settings, session_id: Optional[str] = None) -> ClaudeAnswer:
    # The question goes in on stdin, never as an argument, so it cannot be read as a CLI flag.
    try:
        proc = subprocess.run(
            build_command(settings, session_id, repos),
            input=question,
            cwd=str(repos[0].root),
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
        if session_id and "no conversation found" in (proc.stderr or "").lower():
            raise ClaudeError(
                "session_expired",
                "Claude no longer has this conversation, so it cannot be continued. Start a new conversation to ask again.",
            )
        raise ClaudeError("claude_failed", _failure_message(proc.stderr))

    if result.get("is_error") or result.get("subtype") != "success":
        logger.warning("claude error result subtype=%s", result.get("subtype"))
        raise ClaudeError("claude_failed", str(result.get("result") or "Claude could not answer this question."))

    raw = str(result.get("result") or "").strip()
    text, confidence, needs_clarification = parse_confidence(raw, settings.confidence_threshold)
    return ClaudeAnswer(
        text=text,
        confidence=confidence,
        needs_clarification=needs_clarification,
        session_id=result.get("session_id"),
        citations=[] if needs_clarification else extract_citations(text, repos, settings),
        num_turns=int(result.get("num_turns") or 0),
        cost_usd=result.get("total_cost_usd"),
    )


def _failure_message(stderr: str) -> str:
    lowered = (stderr or "").lower()
    if "login" in lowered or "auth" in lowered or "api key" in lowered:
        return "Claude Code is not logged in. Run `claude` in a terminal, log in, then try again."
    return "Claude Code failed to answer. Check runtime/backend.log."


def _locate(path: str, repos: List[RepoInfo], settings: Settings):
    """Map a cited path to (repo, repo-relative path), or None if it is not a readable repo file."""
    for repo in repos:  # absolute path inside a repo
        prefix = str(repo.root) + "/"
        if path.startswith(prefix):
            rel = path[len(prefix):]
            return (repo, rel) if resolve_inside_repo(repo, rel, settings) else None
    if len(repos) > 1:  # `ios/...`, `android/...`, `web/...` or `msite/...`
        for repo in repos:
            prefix = repo.platform + "/"
            if path.startswith(prefix):
                rel = path[len(prefix):]
                return (repo, rel) if resolve_inside_repo(repo, rel, settings) else None
    for repo in repos:
        if resolve_inside_repo(repo, path, settings):
            return repo, path
    return None


def extract_citations(text: str, repos, settings: Settings) -> List[dict]:
    """Collect `path:line` references from the answer that point to real repo files."""
    if isinstance(repos, RepoInfo):
        repos = [repos]
    seen = set()
    citations = []
    for match in CITATION_PATTERN.finditer(text):
        path = match.group(1).removeprefix("./")
        start = int(match.group(2))
        end = int(match.group(3) or start)
        located = _locate(path, repos, settings)
        if located is None:
            continue
        repo, rel = located
        key = (repo.platform, rel, start, end)
        if key in seen:
            continue
        seen.add(key)
        citations.append({
            "path": rel, "platform": repo.platform,
            "start_line": start, "end_line": max(start, end), "terms": [],
        })
    return citations
