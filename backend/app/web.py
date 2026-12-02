"""Single-container deployment helpers (M9a, docs/deploy.md): the built frontend at `/` with SPA fallback,
and a request guard (body size limit, optional access gate, cross-site request refusal).

The frontend and the access gate are off in local development by default: `STATIC_DIR` is unset (Vite serves
the frontend and proxies `/api`) and `ACCESS_TOKEN` is unset. The cross-site check (M9, D72) is always on: it
only refuses state-changing requests that a browser marks as cross-site or that use a form content type.
The API routes, their schemas and the OpenAPI document are unchanged: the frontend route is registered last
and excluded from the schema.
"""

from __future__ import annotations

import base64
import binascii
import secrets
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.types import ASGIApp, Receive, Scope, Send

HEALTH_PATH = "/api/health"  # always open: platform health checks carry no credentials
UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
SAME_ORIGIN_FETCH_SITES = frozenset({b"same-origin", b"none"})  # `none`: typed URL / bookmark, never a page
# The only content types a cross-site HTML form (or a no-cors fetch) can send without a CORS preflight. The
# API reads JSON only, so a legitimate client never sends them on a state-changing request.
FORM_CONTENT_TYPES = frozenset({b"application/x-www-form-urlencoded", b"multipart/form-data", b"text/plain"})
ASSET_CACHE = "public, max-age=31536000, immutable"  # Vite's hashed files under assets/ never change


def mount_frontend(app: FastAPI, static_dir: Path) -> None:
    """Serve `static_dir` (a Vite build) at `/`. Existing files are returned as they are; any other path
    without a file extension returns index.html so client-side routes survive a reload. Unknown `/api/...`
    paths and missing files with an extension (e.g. an old asset) stay 404, never HTML."""
    root = static_dir.resolve()
    index = root / "index.html"
    if not index.is_file():
        raise RuntimeError(f"STATIC_DIR has no index.html (build the frontend first): {root}")

    async def frontend(request: Request) -> Response:
        path: str = request.path_params["path"]
        if path == "api" or path.startswith("api/"):
            return JSONResponse({"detail": "Not Found"}, status_code=404)
        if path:
            try:
                candidate = (root / path).resolve()
            except (OSError, ValueError):
                return JSONResponse({"detail": "Not Found"}, status_code=404)
            if candidate.is_relative_to(root) and candidate.is_file():
                cache = ASSET_CACHE if candidate.parent.name == "assets" else "no-cache"
                return FileResponse(candidate, headers={"Cache-Control": cache})
            if "." in path.rsplit("/", 1)[-1]:
                return JSONResponse({"detail": "Not Found"}, status_code=404)
        return FileResponse(index, headers={"Cache-Control": "no-cache"})

    app.router.add_route("/{path:path}", frontend, methods=["GET", "HEAD"], include_in_schema=False)


class RequestGuard:
    """Pure ASGI middleware (responses pass through unbuffered):

    - request bodies larger than `max_request_bytes` get 413; bodies without a declared length
      (chunked transfer) get 411. Browsers and the frontend always send Content-Length.
    - when `access_token` is set, every path except /api/health needs `Authorization: Basic` with the token
      as the password (any user name; browsers prompt once and resend it for same-origin requests, including
      the frontend's fetch calls) or `Authorization: Bearer <token>` (scripts). Otherwise 401.
    - [M9, D72] fail-closed: when `require_token` is set but no token is configured, every path except
      /api/health gets 503 (health reports `access: token_not_configured`).
    - [M9, D72] cross-site requests: browsers resend Basic credentials on cross-site form posts, so the token
      alone does not stop CSRF. A state-changing request (POST/PUT/PATCH/DELETE) gets 403 when the browser
      marks it cross-site (`Sec-Fetch-Site` other than same-origin/none, or, from browsers that do not send
      that header, an `Origin` whose host differs from `Host`), and 415 when it uses a form content type.
      Non-browser clients (scripts, tests) send neither header and are unaffected.
    """

    def __init__(
        self,
        app: ASGIApp,
        *,
        max_request_bytes: int,
        access_token: str | None = None,
        require_token: bool = False,
    ) -> None:
        self.app = app
        self.max_request_bytes = max_request_bytes
        self.token = access_token.encode() if access_token else None
        self.unconfigured = require_token and self.token is None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = dict(scope["headers"])
        rejection = self._check(scope["method"], scope["path"], headers)
        if rejection is not None:
            await rejection(scope, receive, send)
            return
        await self.app(scope, receive, send)

    def _check(self, method: str, path: str, headers: dict[bytes, bytes]) -> Response | None:
        if self.unconfigured and path != HEALTH_PATH:
            return JSONResponse({"detail": "Access token not configured"}, status_code=503)
        if (
            self.token is not None
            and path != HEALTH_PATH
            and not self._authorized(headers.get(b"authorization"))
        ):
            return JSONResponse(
                {"detail": "Access token required"},
                status_code=401,
                headers={"WWW-Authenticate": 'Basic realm="AI Weather Risk Analyst", charset="UTF-8"'},
            )
        if method in UNSAFE_METHODS:
            if _cross_site(headers):
                return JSONResponse({"detail": "Cross-site request refused"}, status_code=403)
            media_type = headers.get(b"content-type", b"").split(b";", 1)[0].strip().lower()
            if media_type in FORM_CONTENT_TYPES:
                return JSONResponse({"detail": "Use Content-Type: application/json"}, status_code=415)
        if b"transfer-encoding" in headers:
            return JSONResponse({"detail": "Content-Length required"}, status_code=411)
        length = headers.get(b"content-length")
        if length is not None:
            try:
                size = int(length)
            except ValueError:
                return JSONResponse({"detail": "Invalid Content-Length"}, status_code=400)
            if size > self.max_request_bytes:
                return JSONResponse({"detail": "Request body too large"}, status_code=413)
        return None

    def _authorized(self, header: bytes | None) -> bool:
        assert self.token is not None
        if not header:
            return False
        scheme, _, value = header.partition(b" ")
        scheme = scheme.lower()
        if scheme == b"bearer":
            supplied = value.strip()
        elif scheme == b"basic":
            try:
                decoded = base64.b64decode(value.strip(), validate=True)
            except (binascii.Error, ValueError):
                return False
            supplied = decoded.partition(b":")[2]
        else:
            return False
        return secrets.compare_digest(supplied, self.token)


def _cross_site(headers: dict[bytes, bytes]) -> bool:
    """Whether a browser marked the request as coming from another site (D72). No header: not a browser."""
    fetch_site = headers.get(b"sec-fetch-site")
    if fetch_site is not None:
        return fetch_site.strip().lower() not in SAME_ORIGIN_FETCH_SITES
    origin = headers.get(b"origin")
    if origin is None:
        return False
    host = headers.get(b"host", b"").decode("latin-1").strip().lower()
    try:
        origin_host = urlsplit(origin.decode("latin-1").strip()).netloc.lower()
    except ValueError:
        return True
    return not origin_host or origin_host != host  # "Origin: null" (sandboxed or opaque) has no host
