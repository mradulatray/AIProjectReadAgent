import json
import logging
import re
import subprocess
from functools import lru_cache
from typing import Dict, List, Literal, Optional, Tuple

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, Field, field_validator, model_validator
from fastapi.staticfiles import StaticFiles

from .access import Access
from .claude_agent import ClaudeAnswer, ClaudeError, ask_claude, stream_claude
from .config import FRONTEND_DIST, Settings, get_settings
from .editor import open_in_editor
from .git_info import GitError, list_refs, release_changes
from .repo import (
    PLATFORMS, RepoError, RepoInfo, _platform_settings, resolve_inside_repo, resolve_repos, validate_repo,
)
from .speech import SpeechError, list_voices, synthesize
from .tasks import TASKS, TaskError, build_task_prompt, list_tasks

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("agent")

CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
SESSION_ID = re.compile(r"^[0-9a-fA-F-]{36}$")

settings: Settings = get_settings()

app = FastAPI(title="Personal iOS + Android + Web + M Site Code Agent", version="0.4.0", docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)


Access(lambda: settings).install(app)


PlatformName = Literal["ios", "android", "web", "msite"]


class OpenRequest(BaseModel):
    platform: PlatformName
    path: str = Field(min_length=1, max_length=1000)
    line: int = Field(default=1, ge=1, le=10_000_000)


class SpeakRequest(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    voice: str = Field(default="", max_length=100)
    speed: float = Field(default=1, ge=0.5, le=2)


class ChatRequest(BaseModel):
    # Either a question, or a tool (`task`) with its form values (`inputs`).
    question: Optional[str] = Field(default=None, min_length=1, max_length=2000)
    task: Optional[str] = Field(default=None, max_length=50)
    inputs: Dict[str, str] = Field(default_factory=dict, max_length=10)
    # An earlier answer of the same tool, to report what changed since.
    previous_report: Optional[str] = Field(default=None, max_length=100_000)
    mode: Literal["fast", "detailed"] = "detailed"
    # The answer will be read aloud: keep it short and free of formatting.
    spoken: bool = False
    # Returned by the previous answer; lets Claude continue the same conversation.
    session_id: Optional[str] = None
    # Which codebase to read. "all" uses every configured repo; "both" is the older name for it.
    platform: Literal["ios", "android", "web", "msite", "all", "both"] = "all"
    # The selected platforms: only these repos are read. Takes precedence over `platform`.
    platforms: Optional[List[PlatformName]] = Field(default=None, min_length=1)

    @field_validator("question")
    @classmethod
    def clean(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = CONTROL_CHARS.sub("", value).strip()
        if not cleaned:
            raise ValueError("Question must not be empty.")
        return cleaned

    @field_validator("session_id")
    @classmethod
    def check_session(cls, value: Optional[str]) -> Optional[str]:
        if value is not None and not SESSION_ID.match(value):
            raise ValueError("Invalid session id.")
        return value

    @model_validator(mode="after")
    def question_or_task(self):
        if (self.question is None) == (self.task is None):
            raise ValueError("Send either a question or a task.")
        return self


def error_response(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": {"code": code, "message": message}})


@lru_cache
def _claude_version() -> Optional[str]:
    try:
        proc = subprocess.run([settings.claude_bin, "--version"], capture_output=True, text=True, timeout=15, check=False)
        return proc.stdout.strip().splitlines()[0] if proc.returncode == 0 and proc.stdout.strip() else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def _one_repo_status(platform: str) -> dict:
    raw = _platform_settings(settings, platform)[0]
    try:
        repo = validate_repo(settings, platform)
        return {"configured": True, "valid": True, "name": repo.name, "markers": repo.markers, "error": None}
    except RepoError as exc:
        return {
            "configured": bool(raw.strip()),
            "valid": False,
            "name": None,
            "markers": [],
            "error": {"code": exc.code, "message": exc.message},
        }


@app.get("/api/health")
def health():
    repos = {plat: _one_repo_status(plat) for plat in PLATFORMS}
    version = _claude_version()
    # Healthy when Claude is available and every repo that is configured is valid (at least one).
    configured = [r for r in repos.values() if r["configured"]]
    healthy = bool(configured) and all(r["valid"] for r in configured) and version is not None
    return {
        "status": "ok" if healthy else "degraded",
        "repo": repos["ios"],  # kept for older clients
        "repos": repos,
        "search": {"engine": "claude-code", "available": version is not None, "version": version},
        "answer_provider": "claude-code (read-only)",
    }


@app.get("/api/tasks")
def tasks():
    return {"tasks": list_tasks()}


@app.get("/api/refs")
def refs(platform: PlatformName):
    try:
        return {"refs": list_refs(validate_repo(settings, platform))}
    except RepoError as exc:
        return error_response(503, "repo_unavailable", exc.message)
    except GitError as exc:
        return error_response(422, "git_failed", str(exc))


@app.post("/api/open")
def open_file(body: OpenRequest):
    """Open a cited file in the editor. Only readable, non-secret repo files are accepted."""
    try:
        path = resolve_inside_repo(validate_repo(settings, body.platform), body.path, settings)
    except RepoError as exc:
        return error_response(503, "repo_unavailable", exc.message)
    if path is None:
        return error_response(404, "file_not_found", "This file is no longer in the project.")
    if not open_in_editor(body.platform, path, body.line):
        return error_response(502, "editor_failed", "The editor could not be opened.")
    return {"opened": True}


@app.get("/api/voices")
def voices():
    try:
        return {"voices": list_voices()}
    except SpeechError as exc:
        return error_response(502, "speech_failed", str(exc))


@app.post("/api/speak")
def speak(body: SpeakRequest):
    try:
        return Response(synthesize(body.text, body.voice, body.speed), media_type="audio/wav")
    except SpeechError as exc:
        return error_response(502, "speech_failed", str(exc))


def _prepare(body: ChatRequest) -> Tuple[List[RepoInfo], str, int]:
    """Return (repos, prompt, timeout) for a question or a tool."""
    repos = resolve_repos(settings, body.platforms or body.platform)
    if body.task is None:
        return repos, body.question or "", settings.claude_timeout_seconds
    task = TASKS.get(body.task)
    if task is None:
        raise TaskError("Unknown tool.")
    if task.single_platform and len(repos) != 1:
        raise TaskError(f"Select exactly one platform for '{task.title}'.")
    extra = {}
    if task.id == "release_check":
        base, head = body.inputs.get("base", ""), body.inputs.get("head", "")
        extra["git_changes"] = release_changes(repos[0], base, head, settings)
    if body.previous_report:
        extra["previous_report"] = body.previous_report
    return repos, build_task_prompt(task, body.inputs, extra), settings.task_timeout_seconds


def _prepare_error(exc: Exception) -> JSONResponse:
    if isinstance(exc, RepoError):
        return error_response(503, "repo_unavailable", exc.message)
    return error_response(422, "git_failed" if isinstance(exc, GitError) else "bad_task", str(exc))


def _payload(result: ClaudeAnswer, repos: List[RepoInfo], body: ChatRequest) -> dict:
    logger.info(
        "question platform=%s task=%s mode=%s turns=%d citations=%d cost_usd=%s",
        "+".join(r.platform for r in repos), body.task, body.mode, result.num_turns, len(result.citations), result.cost_usd,
    )
    return {
        "status": "needs_clarification" if result.needs_clarification else "answered",
        "confidence": result.confidence,
        "answer": result.text,
        "verified": bool(result.citations),
        "citations": result.citations,
        "terms": [],
        "session_id": result.session_id,
        "cost_usd": result.cost_usd,
        "mode": body.mode,
    }


@app.post("/api/chat")
def chat(body: ChatRequest):
    try:
        repos, prompt, timeout = _prepare(body)
    except (RepoError, TaskError, GitError) as exc:
        return _prepare_error(exc)
    try:
        result = ask_claude(repos, prompt, settings, body.session_id, body.mode == "fast", timeout, body.spoken)
    except ClaudeError as exc:
        return error_response(502, exc.code, exc.message)
    return _payload(result, repos, body)


@app.post("/api/chat/stream")
async def chat_stream(body: ChatRequest, request: Request):
    """Same as /api/chat, as one JSON object per line: progress lines, then `done` or `error`."""
    try:
        repos, prompt, timeout = await run_in_threadpool(_prepare, body)
    except (RepoError, TaskError, GitError) as exc:
        return _prepare_error(exc)

    async def lines():
        try:
            async for item in stream_claude(
                repos, prompt, settings, body.session_id, body.mode == "fast", timeout, request.is_disconnected, body.spoken
            ):
                if isinstance(item, str):
                    yield json.dumps({"type": "progress", "text": item}) + "\n"
                else:
                    yield json.dumps({"type": "done", "response": _payload(item, repos, body)}) + "\n"
        except ClaudeError as exc:
            yield json.dumps({"type": "error", "code": exc.code, "message": exc.message}) + "\n"
        except Exception:
            logger.exception("unhandled error while streaming")
            yield json.dumps({"type": "error", "code": "internal_error", "message": "The agent hit an unexpected error. Check the backend log."}) + "\n"

    return StreamingResponse(lines(), media_type="application/x-ndjson")


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception):
    logger.exception("unhandled error on %s", request.url.path)
    return error_response(500, "internal_error", "The agent hit an unexpected error. Check the backend log.")


# The built dashboard, for other devices. Last, so it never hides an API route.
if FRONTEND_DIST.is_dir():
    app.mount("/", StaticFiles(directory=FRONTEND_DIST, html=True), name="dashboard")
