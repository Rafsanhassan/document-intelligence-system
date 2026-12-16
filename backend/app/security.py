"""API-key auth, security headers and a small in-memory rate limiter."""
from __future__ import annotations

import hmac
import threading
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request, status
from starlette.middleware.base import BaseHTTPMiddleware

from .config import get_settings


def require_api_key(request: Request) -> None:
    key = get_settings().api_key
    if not key:
        return
    supplied = request.headers.get("x-api-key", "")
    if not hmac.compare_digest(supplied.encode(), key.encode()):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or missing API key")


class SecurityHeaders(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        resp = await call_next(request)
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        resp.headers.setdefault("Referrer-Policy", "no-referrer")
        if not request.url.path.startswith(("/docs", "/redoc")):  # Swagger UI needs its own scripts
            resp.headers.setdefault("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
        return resp


def client_ip(request: Request) -> str:
    if get_settings().trust_proxy_headers and (real := request.headers.get("x-real-ip")):
        return real.strip()[:64]
    return request.client.host if request.client else "unknown"


class RateLimiter:
    """Sliding-window limiter per client IP for upload endpoints."""

    def __init__(self, limit: int = 60, window_s: int = 60):
        self.limit, self.window = limit, window_s
        self.hits: dict[str, deque] = defaultdict(deque)
        self.lock = threading.Lock()

    def __call__(self, request: Request) -> None:
        ip = client_ip(request)
        now = time.monotonic()
        with self.lock:
            if len(self.hits) > 10_000:  # drop idle clients so memory stays bounded
                for k in [k for k, v in self.hits.items() if not v or now - v[-1] > self.window]:
                    del self.hits[k]
            q = self.hits[ip]
            while q and now - q[0] > self.window:
                q.popleft()
            if len(q) >= self.limit:
                raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many uploads; try again shortly")
            q.append(now)


upload_rate_limit = RateLimiter()
