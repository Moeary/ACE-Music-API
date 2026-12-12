"""Origin, body and authentication checks for a private, loopback-published WebUI."""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import time
from collections import defaultdict, deque
from urllib.parse import parse_qs

from starlette.datastructures import Headers
from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse

HOST = re.compile(r"(?:127\.0\.0\.1|localhost|\[::1\])(?::\d{1,5})?", re.I)


def match(a, b):
    return hmac.compare_digest(a.encode(), b.encode())


class Guard:
    def __init__(self, app, token):
        self.app = app
        self.token = token
        self.cookie_key = secrets.token_bytes(32)
        self.failures = defaultdict(deque)

    def _cookie(self, host):
        return hmac.digest(self.cookie_key, host.encode(), "sha256").hex()

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        req = Request(scope, receive)
        headers = Headers(scope=scope)
        host = headers.get("host", "")
        path, method = scope["path"], scope["method"]

        async def reject(code, message):
            return await JSONResponse(
                {"error": message}, status_code=code, headers={"Cache-Control": "no-store"}
            )(scope, receive, send)

        async def secured(message):
            if message["type"] == "http.response.start":
                message["headers"] = list(message.get("headers", [])) + [
                    (b"x-content-type-options", b"nosniff"),
                    (b"referrer-policy", b"same-origin"),
                    (b"x-frame-options", b"DENY"),
                    (
                        b"content-security-policy",
                        b"frame-ancestors 'none'; base-uri 'self'; form-action 'self'",
                    ),
                ]
                if not any(k.lower() == b"cache-control" for k, _ in message["headers"]):
                    message["headers"].append((b"cache-control", b"no-store"))
            await send(message)

        if not HOST.fullmatch(host) or len(headers.getlist("host")) != 1:
            return await reject(421, "Open on localhost or forward the port over SSH")
        if method not in ("GET", "HEAD", "POST"):
            return await reject(405, "Method not allowed")
        origin = headers.get("origin")
        if origin is not None and origin != f"{scope['scheme']}://{host}":
            return await reject(403, "Cross-origin requests are disabled")
        if headers.get("sec-fetch-site") == "cross-site" and path != "/":
            return await reject(403, "Cross-site requests are disabled")
        if method == "POST":
            size = headers.get("content-length", "")
            if not size.isdecimal() or len(size) > 10 or "transfer-encoding" in headers:
                return await reject(411, "Use a fixed Content-Length")
            cap = 2 * 1024**2
            if path == "/api/library/upload":
                cap = 300_000_000
            elif path.endswith("/cover"):
                cap = 8 * 1024**2
            elif path == "/login":
                cap = 4096
            if int(size) > cap:
                return await reject(413, "Request too large")

        # No tokens in URLs, HTML or browser storage. Cookies die on server restart.
        cookie = "ace_session_" + hashlib.sha256(host.encode()).hexdigest()[:10]
        if path == "/login" and method == "POST":
            key = req.client.host if req.client else "local"
            history = self.failures[key]
            now = time.monotonic()
            while history and history[0] < now - 60:
                history.popleft()
            if len(history) >= 10:
                return await reject(429, "Wait a minute before retrying")
            data = parse_qs((await req.body()).decode("utf-8", "replace"))
            supplied = data.get("token", [""])[0].strip()
            if self.token and not match(supplied, self.token):
                history.append(now)
                return await RedirectResponse("/login?failed=1", status_code=303)(
                    scope, receive, secured
                )
            history.clear()
            result = RedirectResponse("/", status_code=303)
            result.set_cookie(
                cookie,
                self._cookie(host),
                httponly=True,
                secure=scope["scheme"] == "https",
                samesite="strict",
            )
            return await result(scope, receive, secured)
        if path == "/logout" and method == "POST":
            result = RedirectResponse("/login", status_code=303)
            result.delete_cookie(cookie)
            return await result(scope, receive, secured)
        if self.token and path not in (
            "/health",
            "/login",
            "/license",
            "/_ace/app.css",
            "/favicon.ico",
        ):
            bearer = headers.get("authorization", "")
            cookie_ok = match(req.cookies.get(cookie, ""), self._cookie(host))
            if not (match(bearer, "Bearer " + self.token) or cookie_ok):
                if method == "GET" and path in ("/", "/docs", "/studio"):
                    return await RedirectResponse("/login", status_code=303)(scope, receive, secured)
                return await reject(401, "A Bearer token or active WebUI session is required")
        return await self.app(scope, receive, secured)
