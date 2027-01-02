"""Answers questions by running the local Claude Code CLI against the iOS, Android, Web and M Site repos.

Claude gets only the Read, Grep and Glob tools, so it can explore the code but
cannot edit files, run commands or reach the network. It runs under the Claude
Code login of whoever started the backend, which is why this app is for
personal use on that person's Mac only (see README, "AI provider").
"""

import asyncio
import json
import logging
import os
import re
import signal
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import AsyncIterator, Awaitable, Callable, List, Optional, Union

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
ANSWER QUALITY: relevance and accuracy matter more than brevity. Answer exactly what was asked, starting with the direct answer. Then include every detail that is needed to fully and correctly answer it (the behaviour, flow steps, conditions and values, with a short code excerpt only when it helps), and nothing unrelated. Do not pad: no preamble, no recap, no generic background, no speculation. Trace the real code path end to end and verify each claim in the code before stating it. If something is unclear or not found, say so rather than guessing.
READABILITY: explain in plain words, using short paragraphs, bullets or a table. Keep file paths and line numbers out of the answer text; name a screen, class or function when that helps. Exception: when the user asks for files, locations or code references (for example "where is X", or a requested table with a code column), put those references in the answer itself.
SOURCES (mandatory for every answer): after the answer, write a line that is exactly `SOURCES:`, then a bullet list of the code references that support it, one per line, most important first, and nothing after it. The app shows this list separately, so never mention it in the answer.
Write each path in full, from the repository root. Never shorten it to a folder name or write it relative to another file.

CONFIDENCE PROTOCOL (mandatory). The very first line of every reply must be exactly `CONFIDENCE: <0-100>`, your honest confidence that you can answer the user's question correctly and completely.
- The user has already chosen the platforms in the app: {platforms}. Never ask which platform they mean. Unless the question itself names fewer, cover every one of them, and say so if one has no matching code.
- When the question matches several screens, buttons, flows or versions (for example old and new), do not ask which one. Explore them and cover each of them, clearly labelled, most likely meaning first. This is not a reason to rate low.
- Rate low (below {threshold}) only when you cannot tell what is being asked even after exploring the code, or when the possible meanings are so different or so many that covering them would not be useful.
- If your confidence is below {threshold}: after that first line write ONLY 1-3 short, specific clarifying questions as a bullet list. Do not attempt an answer yet.
- If your confidence is {threshold} or higher: after that first line write the answer.
- When the user replies to your clarifying questions, re-explore if needed and then give the accurate answer (it should now be {threshold}+ confidence; only ask again if something essential is still missing)."""


SPOKEN_PROMPT = """
SPOKEN REPLY: the user is talking to you and this reply will be read aloud. This overrides the formatting and level of detail asked for above; accuracy, the CONFIDENCE line and the closing SOURCES list still apply.
- Reply in 2 to 5 short, natural sentences, the direct answer first. Use no headings, lists, tables, code or file paths, unless the user explicitly asks to see them.
- If important detail is left out, offer it in one short closing question.
- The question comes from speech recognition, so read misheard words by their sound and context (for example "you be a events" means UBA events).
- If you must ask for clarification, ask one short question as a plain sentence, not a list."""


HINDI_PROMPT = """
- Answer in simple, everyday Hindi written in Devanagari, the way colleagues talk. Keep technical words and names from the code in English. The question may be Hindi or Hinglish. Keep the words CONFIDENCE and SOURCES in English."""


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


# The closing `SOURCES:` list. Every line after the marker must be a list item, so real answer text is never cut off.
SOURCES_PATTERN = re.compile(r"(?:^|\n)[ \t]*(?:#+[ \t]*)?\**SOURCES:?\**:?[ \t]*(?:\n[ \t]*(?:[-*][ \t]+[^\n]*)?)*\Z")


def strip_sources(text: str) -> str:
    """Remove the closing `SOURCES:` list; its references are returned as citations instead."""
    return SOURCES_PATTERN.sub("", text).strip()


SOURCES_MARK = "SOURCES:"
SOURCES_LINE = re.compile(r"^[ \t]*(?:#+[ \t]*)?\**SOURCES\b", re.MULTILINE)


def visible_draft(text: str) -> str:
    """The part of an unfinished reply that can be shown: no CONFIDENCE line and no SOURCES list.

    Empty until the CONFIDENCE line is complete, because text without it is only a remark between two searches.
    The result only ever grows as more text arrives.
    """
    match = CONFIDENCE_PATTERN.match(text)
    if not match or "\n" not in text.lstrip():
        return ""
    body = text[match.end():].lstrip()
    sources = SOURCES_LINE.search(body)
    if sources:
        return body[:sources.start()].rstrip()
    head, _, last = body.rpartition("\n")
    # The last line may still turn into the SOURCES marker: wait for more of it.
    return head.rstrip() if SOURCES_MARK.startswith(last.strip(" \t#*")) else body


@dataclass
class Draft:
    """More text of the answer being written. `reset` means that the text so far was not the answer."""
    text: str = ""
    reset: bool = False


class DraftReader:
    def __init__(self) -> None:
        self.text = ""
        self.sent = 0

    def read(self, event: dict) -> Optional[Draft]:
        if event.get("type") != "stream_event" or event.get("parent_tool_use_id"):
            return None
        inner = event.get("event") or {}
        if inner.get("type") == "message_start":
            had_text, self.text, self.sent = self.sent > 0, "", 0
            return Draft(reset=True) if had_text else None
        delta = inner.get("delta") or {}
        if inner.get("type") != "content_block_delta" or delta.get("type") != "text_delta":
            return None
        self.text += str(delta.get("text") or "")
        visible = visible_draft(self.text)
        new, self.sent = visible[self.sent:], max(self.sent, len(visible))
        return Draft(new) if new else None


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


def build_command(
    settings: Settings, session_id: Optional[str], repos: List[RepoInfo], fast: bool = False, stream: bool = False,
    spoken: bool = False, hindi: bool = False, attachments: Optional[Path] = None,
) -> List[str]:
    cmd = [
        settings.claude_bin,
        "-p",
        "--output-format", "stream-json" if stream else "json",
        "--tools", READ_ONLY_TOOLS,
        # No --allowedTools: that would allow these tools on every file of this Mac. Without it,
        # dontAsk permits them only inside the working directory and the --add-dir folders.
        "--permission-mode", "dontAsk",
        "--strict-mcp-config",
        "--settings", _permission_settings(),
        "--append-system-prompt", build_system_prompt(repos, settings.confidence_threshold) + (SPOKEN_PROMPT if spoken else "") + (HINDI_PROMPT if spoken and hindi else ""),
    ]
    # The first repo is the working directory; any others are added as readable folders.
    for extra in repos[1:]:
        cmd += ["--add-dir", str(extra.root)]
    if attachments:
        cmd += ["--add-dir", str(attachments)]
    if stream:
        cmd += ["--verbose", "--include-partial-messages"]  # stream-json requires --verbose
    model = (settings.claude_fast_model if fast else settings.claude_model).strip()
    if model:
        cmd += ["--model", model]
    if session_id:
        cmd += ["--resume", session_id]
    return cmd


def ask_claude(repos: List[RepoInfo], question: str, settings: Settings, session_id: Optional[str] = None,
               fast: bool = False, timeout: Optional[int] = None, spoken: bool = False,
               hindi: bool = False, attachments: Optional[Path] = None) -> ClaudeAnswer:
    timeout = timeout or settings.claude_timeout_seconds
    # The question goes in on stdin, never as an argument, so it cannot be read as a CLI flag.
    try:
        proc = subprocess.run(
            build_command(settings, session_id, repos, fast, spoken=spoken, hindi=hindi, attachments=attachments),
            input=question,
            cwd=str(repos[0].root),
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError:
        raise _not_installed(settings)
    except subprocess.TimeoutExpired:
        raise _timed_out(timeout)

    try:
        result = json.loads(proc.stdout)
    except (json.JSONDecodeError, TypeError):
        raise _no_result(proc.returncode, proc.stderr, session_id)
    return _to_answer(result, repos, settings)


def _not_installed(settings: Settings) -> ClaudeError:
    return ClaudeError("claude_unavailable", f"Claude Code CLI not found ({settings.claude_bin}). Install it and log in.")


def _timed_out(timeout: int) -> ClaudeError:
    return ClaudeError("claude_timeout", f"Claude did not answer within {timeout} seconds.")


def _no_result(returncode: Optional[int], stderr: str, session_id: Optional[str]) -> ClaudeError:
    logger.warning("claude exited %s, stderr=%s", returncode, (stderr or "").strip()[:500])
    if session_id and "no conversation found" in (stderr or "").lower():
        return ClaudeError(
            "session_expired",
            "Claude no longer has this conversation, so it cannot be continued. Start a new conversation to ask again.",
        )
    return ClaudeError("claude_failed", _failure_message(stderr))


def _to_answer(result: dict, repos: List[RepoInfo], settings: Settings) -> ClaudeAnswer:
    if result.get("is_error") or result.get("subtype") != "success":
        logger.warning("claude error result subtype=%s", result.get("subtype"))
        raise ClaudeError("claude_failed", str(result.get("result") or "Claude could not answer this question."))

    raw = str(result.get("result") or "").strip()
    text, confidence, needs_clarification = parse_confidence(raw, settings.confidence_threshold)
    return ClaudeAnswer(
        text=text if needs_clarification else strip_sources(text) or text,
        confidence=confidence,
        needs_clarification=needs_clarification,
        session_id=result.get("session_id"),
        citations=[] if needs_clarification else extract_citations(text, repos, settings),
        num_turns=int(result.get("num_turns") or 0),
        cost_usd=result.get("total_cost_usd"),
    )


def _describe(event: dict, repos: List[RepoInfo]) -> List[str]:
    """Turn the tool calls in a stream event into short progress lines."""
    lines = []
    if event.get("type") != "assistant":
        return lines
    for block in (event.get("message") or {}).get("content") or []:
        if not isinstance(block, dict) or block.get("type") != "tool_use":
            continue
        args = block.get("input") or {}
        if block.get("name") == "Read":
            path = str(args.get("file_path") or "")
            for repo in repos:
                if path.startswith(f"{repo.root}/"):
                    path = f"{PLATFORM_NAMES[repo.platform]}: {path[len(str(repo.root)) + 1:]}"
                    break
            lines.append(f"Reading {path}")
        else:
            lines.append(f"Searching for {args.get('pattern') or 'files'}"[:160])
    return lines


def _kill(proc: asyncio.subprocess.Process) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)  # its own group, so helper processes go too
    except ProcessLookupError:
        pass


async def stream_claude(
    repos: List[RepoInfo], question: str, settings: Settings, session_id: Optional[str], fast: bool, timeout: int,
    disconnected: Callable[[], Awaitable[bool]], spoken: bool = False, hindi: bool = False,
    attachments: Optional[Path] = None,
) -> AsyncIterator[Union[str, Draft, ClaudeAnswer]]:
    """Like ask_claude, but yields progress lines and the answer as it is written before the final answer.

    Claude is stopped as soon as the caller goes away, so an abandoned question uses no more quota.
    """
    with tempfile.TemporaryFile() as stdin, tempfile.TemporaryFile() as stderr:
        stdin.write(question.encode())
        stdin.seek(0)
        try:
            proc = await asyncio.create_subprocess_exec(
                *build_command(settings, session_id, repos, fast, stream=True, spoken=spoken, hindi=hindi, attachments=attachments),
                stdin=stdin, stdout=asyncio.subprocess.PIPE, stderr=stderr,
                cwd=str(repos[0].root), start_new_session=True, limit=32 * 1024 * 1024,
            )
        except FileNotFoundError:
            raise _not_installed(settings)
        deadline = time.monotonic() + timeout
        result = None
        reader = DraftReader()
        try:
            while True:
                try:
                    line = await asyncio.wait_for(proc.stdout.readline(), 1)
                except asyncio.TimeoutError:
                    if await disconnected():
                        logger.info("question stopped by the user")
                        return
                    if time.monotonic() > deadline:
                        raise _timed_out(timeout)
                    continue
                if not line:
                    break
                if time.monotonic() > deadline:  # checked here too: partial messages can arrive without a pause
                    raise _timed_out(timeout)
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if event.get("type") == "result":
                    result = event
                draft = reader.read(event)
                if draft:
                    yield draft
                for text in _describe(event, repos):
                    yield text
            await proc.wait()
        finally:
            if proc.returncode is None:
                _kill(proc)
                await asyncio.shield(proc.wait())
        if result is None:
            stderr.seek(0)
            raise _no_result(proc.returncode, stderr.read().decode(errors="replace"), session_id)
    yield _to_answer(result, repos, settings)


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
