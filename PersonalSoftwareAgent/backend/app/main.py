import logging
import re
import subprocess
from functools import lru_cache
from typing import Optional

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator

from .claude_agent import ClaudeError, ask_claude
from .config import Settings, get_settings
from .repo import RepoError, validate_repo

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("agent")

CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
SESSION_ID = re.compile(r"^[0-9a-fA-F-]{36}$")

settings: Settings = get_settings()

app = FastAPI(title="Personal iOS Code Agent", version="0.2.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)


class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    # Returned by the previous answer; lets Claude continue the same conversation.
    session_id: Optional[str] = None

    @field_validator("question")
    @classmethod
    def clean(cls, value: str) -> str:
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


def error_response(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": {"code": code, "message": message}})


@lru_cache
def _claude_version() -> Optional[str]:
    try:
        proc = subprocess.run([settings.claude_bin, "--version"], capture_output=True, text=True, timeout=15, check=False)
        return proc.stdout.strip().splitlines()[0] if proc.returncode == 0 and proc.stdout.strip() else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def _repo_status() -> tuple:
    try:
        repo = validate_repo(settings)
        return repo, {"configured": True, "valid": True, "name": repo.name, "markers": repo.markers, "error": None}
    except RepoError as exc:
        configured = bool(settings.ios_project_path.strip())
        return None, {
            "configured": configured,
            "valid": False,
            "name": None,
            "markers": [],
            "error": {"code": exc.code, "message": exc.message},
        }


@app.get("/api/health")
def health():
    _, repo_state = _repo_status()
    version = _claude_version()
    healthy = repo_state["valid"] and version is not None
    return {
        "status": "ok" if healthy else "degraded",
        "repo": repo_state,
        "search": {"engine": "claude-code", "available": version is not None, "version": version},
        "answer_provider": "claude-code (read-only)",
    }


@app.post("/api/chat")
def chat(body: ChatRequest):
    repo, state = _repo_status()
    if repo is None:
        return error_response(503, "repo_unavailable", state["error"]["message"])

    try:
        result = ask_claude(repo, body.question, settings, body.session_id)
    except ClaudeError as exc:
        return error_response(502, exc.code, exc.message)

    logger.info(
        "question chars=%d turns=%d citations=%d cost_usd=%s",
        len(body.question), result.num_turns, len(result.citations), result.cost_usd,
    )

    return {
        "status": "answered",
        "answer": result.text,
        "verified": bool(result.citations),
        "citations": result.citations,
        "terms": [],
        "session_id": result.session_id,
    }


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception):
    logger.exception("unhandled error on %s", request.url.path)
    return error_response(500, "internal_error", "The agent hit an unexpected error. Check the backend log.")
