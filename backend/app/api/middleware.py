"""Body-size guard, per-IP rate limit, and privacy headers."""
from __future__ import annotations

import time
from collections import defaultdict, deque

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from ..config import Settings
from .errors import body


class Guard(BaseHTTPMiddleware):
    def __init__(self, app, settings: Settings):
        super().__init__(app)
        self.s = settings
        self.hits: dict[str, deque[float]] = defaultdict(deque)

    def client_ip(self, request: Request) -> str:
        if self.s.trust_proxy and (xff := request.headers.get("x-forwarded-for")):
            return xff.split(",")[0].strip()
        return request.client.host if request.client else "unknown"

    async def dispatch(self, request: Request, call_next):
        if request.method == "POST" and request.url.path.startswith("/api"):
            # Two files plus form overhead. Refusing early keeps big bodies out of the multipart parser.
            limit = 2 * self.s.max_upload_bytes + 64 * 1024
            try:
                length = int(request.headers.get("content-length", "0"))
            except ValueError:
                length = 0
            if length > limit:
                return JSONResponse(body("too_large", f"Upload too large. Each file can be up to {self.s.max_upload_mb} MB."), 413)
            if self.s.rate_limit_per_min > 0:
                now, q = time.monotonic(), self.hits[self.client_ip(request)]
                while q and now - q[0] > 60:
                    q.popleft()
                if len(q) >= self.s.rate_limit_per_min:
                    return JSONResponse(body("rate_limited", "Too many requests. Wait a minute and try again."), 429,
                                        headers={"Retry-After": "60"})
                q.append(now)
                if len(self.hits) > 5000:  # forget idle clients
                    for k in [k for k, v in self.hits.items() if not v or now - v[-1] > 60]:
                        del self.hits[k]
        response = await call_next(request)
        if request.url.path.startswith("/api"):
            response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response
