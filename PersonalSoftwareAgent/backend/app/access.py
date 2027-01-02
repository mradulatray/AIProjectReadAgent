"""Who may use the agent.

This Mac: no login. Other devices: only when NETWORK_PASSWORD is set, and only after logging in.
"""

import hmac
import ipaddress
import re
import secrets
import time
from collections import deque
from html import escape
from typing import Callable, Deque, Dict, Optional
from urllib.parse import parse_qs, urlsplit

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from .config import Settings

LOCAL_CLIENTS = {"127.0.0.1", "::1"}
LOCAL_HOSTS = {"127.0.0.1", "localhost"}
LOCAL_ONLY_PATHS = ("/api/open", "/api/schedules")  # acts on this Mac's screen; shows the owner's saved reports
COOKIE = "agent_session"
# Only a plain name or IPv4 address with an optional port. Anything else in the Host header is an attack.
HOST = re.compile(r"([A-Za-z0-9.-]+)(?::\d{1,5})?")
CONTENT_POLICY = (
    "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
    "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
)
SESSION_SECONDS = 12 * 3600
MAX_FAILURES = 5  # per device
MAX_FAILURES_TOTAL = 30  # all devices together
LOCK_SECONDS = 15 * 60

PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Log in</title>
<meta name="viewport" content="width=device-width,initial-scale=1"><style>
:root{color-scheme:light dark}body{font:16px/1.5 -apple-system,"Segoe UI",sans-serif;display:grid;place-items:center;min-height:90vh;margin:0 16px}
form{display:flex;flex-direction:column;gap:12px;width:min(320px,100%)}h1{font-size:1.2rem;margin:0}
input,button{font:inherit;padding:10px;border-radius:8px;border:1px solid #8886}button{background:#2563eb;color:#fff;border:0;cursor:pointer}
p{margin:0;color:#d33}</style></head><body><form method="post" action="/login"><h1>Code Agent</h1>
<label for="p">Password</label><input id="p" name="password" type="password" autocomplete="current-password" required autofocus>
<!--error--><button>Log in</button></form></body></html>"""


def _error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": {"code": code, "message": message}})


class Access:
    def __init__(self, get_settings: Callable[[], Settings]):
        self.get_settings = get_settings
        self.sessions: Dict[str, float] = {}
        self.failures: Dict[str, Deque[float]] = {}

    def install(self, app: FastAPI) -> None:
        app.middleware("http")(self.check)
        app.get("/login", include_in_schema=False)(self.login_page)
        app.post("/login", include_in_schema=False)(self.login)

    # --- every request

    async def check(self, request: Request, call_next) -> Response:
        settings = self.get_settings()
        host = request.headers.get("host", "")
        if not self._host_allowed(host, settings):
            return _error(400, "forbidden_host", "This address is not allowed.")
        origin = request.headers.get("origin")
        if origin and origin not in settings.cors_origin_list:
            # The dashboard itself, opened by IP or .local name. The host was checked above.
            if not (settings.network_enabled and urlsplit(origin).netloc == host):
                return _error(403, "forbidden_origin", "Requests from this site are not allowed.")

        # Not request.url.path: that is rebuilt from the Host header, which the caller controls (CVE-2026-48710).
        path = request.scope["path"]
        if not self._is_local(request):
            if not settings.network_enabled:
                return _error(403, "network_off", "Network access is turned off.")
            if path != "/login" and not self._logged_in(request):
                if path.startswith("/api/"):
                    return _error(401, "login_required", "Please log in again.")
                return RedirectResponse("/login", status_code=303)
            if any(path == p or path.startswith(p + "/") for p in LOCAL_ONLY_PATHS):
                return _error(403, "local_only", "This works only on the Mac that runs the agent.")
        response = await call_next(request)
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-Content-Type-Options"] = "nosniff"
        # "no-referrer" would make browsers send the login form with "Origin: null", which is refused.
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["Content-Security-Policy"] = CONTENT_POLICY
        if response.headers.get("content-type", "").startswith("text/html"):
            # Otherwise a browser can keep using the page of an older version, which does not understand newer answers.
            response.headers.setdefault("Cache-Control", "no-cache")
        return response

    @staticmethod
    def _is_local(request: Request) -> bool:
        return request.client is not None and request.client.host in LOCAL_CLIENTS

    @staticmethod
    def _host_allowed(host: str, settings: Settings) -> bool:
        match = HOST.fullmatch(host)
        if not match:
            return False
        name = match.group(1).lower().rstrip(".")
        if name in LOCAL_HOSTS:
            return True
        if not settings.network_enabled:
            return False
        # IP addresses and .local names cannot be pointed here by another website's DNS.
        if name.endswith(".local"):
            return True
        try:
            ipaddress.ip_address(name)
            return True
        except ValueError:
            return False

    def _logged_in(self, request: Request) -> bool:
        return self.sessions.get(request.cookies.get(COOKIE, ""), 0) > time.time()

    # --- login

    def _locked(self, device: str) -> bool:
        since = time.time() - LOCK_SECONDS
        for key in list(self.failures):
            times = self.failures[key]
            while times and times[0] < since:
                times.popleft()
            if not times:
                del self.failures[key]
        total = sum(len(t) for t in self.failures.values())
        return len(self.failures.get(device, ())) >= MAX_FAILURES or total >= MAX_FAILURES_TOTAL

    @staticmethod
    def _page(status: int = 200, error: Optional[str] = None) -> HTMLResponse:
        html = PAGE.replace("<!--error-->", f'<p role="alert">{escape(error)}</p>' if error else "")
        return HTMLResponse(html, status_code=status, headers={"Cache-Control": "no-store"})

    async def login_page(self) -> HTMLResponse:
        return self._page()

    async def login(self, request: Request) -> Response:
        settings = self.get_settings()
        if not settings.network_enabled:
            return RedirectResponse("/", status_code=303)
        device = request.client.host if request.client else "unknown"
        if self._locked(device):
            return self._page(429, "Too many wrong passwords. Try again in 15 minutes.")
        body = b""
        async for chunk in request.stream():
            body += chunk
            if len(body) > 4096:
                return self._page(413, "That is too long.")
        given = parse_qs(body.decode(errors="replace")).get("password", [""])[0]
        if not hmac.compare_digest(given.strip().encode(), settings.network_password.strip().encode()):
            self.failures.setdefault(device, deque()).append(time.time())
            return self._page(401, "Wrong password.")
        self.failures.pop(device, None)
        now = time.time()
        self.sessions = {token: end for token, end in self.sessions.items() if end > now}
        token = secrets.token_urlsafe(32)
        self.sessions[token] = now + SESSION_SECONDS
        response = RedirectResponse("/", status_code=303)
        response.set_cookie(COOKIE, token, max_age=SESSION_SECONDS, httponly=True, samesite="strict")
        return response
