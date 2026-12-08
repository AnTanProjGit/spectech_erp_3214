import math
import threading
import time
from collections import deque
from typing import Callable, Deque, Dict, Tuple

from fastapi import HTTPException, Request, status

from app.core.config import get_settings


class SlidingWindowRateLimiter:
    """Thread-safe, bounded in-memory sliding-window rate limiter (zero external deps)."""

    def __init__(self, max_keys: int = 5000) -> None:
        self._max_keys = max(100, max_keys)
        self._buckets: Dict[str, Deque[float]] = {}
        self._last_seen: Dict[str, float] = {}
        self._lock = threading.Lock()

    def _prune(self, now: float, window_sec: int) -> None:
        stale_cutoff = now - max(window_sec, 60)
        stale_keys = [k for k, ts in self._last_seen.items() if ts < stale_cutoff]
        for k in stale_keys:
            self._buckets.pop(k, None)
            self._last_seen.pop(k, None)

        if len(self._buckets) >= self._max_keys:
            # Evict oldest 10% of buckets to bound memory usage under IP spray
            evict_count = max(1, len(self._buckets) // 10)
            oldest = sorted(self._last_seen.items(), key=lambda item: item[1])[:evict_count]
            for k, _ in oldest:
                self._buckets.pop(k, None)
                self._last_seen.pop(k, None)

    def check(self, key: str, max_requests: int, window_sec: int, now: float | None = None) -> Tuple[bool, int]:
        """Returns (allowed, retry_after_seconds)."""
        current = time.monotonic() if now is None else now
        cutoff = current - window_sec
        with self._lock:
            if len(self._buckets) >= self._max_keys and key not in self._buckets:
                self._prune(current, window_sec)

            bucket = self._buckets.get(key)
            if bucket is None:
                bucket = deque()
                self._buckets[key] = bucket

            while bucket and bucket[0] <= cutoff:
                bucket.popleft()

            self._last_seen[key] = current

            if len(bucket) >= max_requests:
                retry_after = max(1, math.ceil(window_sec - (current - bucket[0])))
                return False, retry_after

            bucket.append(current)
            return True, 0

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()
            self._last_seen.clear()


_auth_limiter = SlidingWindowRateLimiter(max_keys=5000)


def get_client_ip(request: Request, trust_proxy: bool = False) -> str:
    if trust_proxy:
        xff = (request.headers.get("x-forwarded-for") or "").strip()
        if xff:
            first_hop = xff.split(",", 1)[0].strip()
            if first_hop:
                return first_hop[:64]
        x_real = (request.headers.get("x-real-ip") or "").strip()
        if x_real:
            return x_real[:64]
    if request.client and request.client.host:
        return str(request.client.host)[:64]
    return "unknown"


def rate_limit_dependency(
    bucket: str,
    max_requests_fn: Callable[[], int],
    window_sec_fn: Callable[[], int],
    detail: str = "Слишком много попыток. Повторите запрос чуть позже.",
):
    """FastAPI dependency that rejects abusive request bursts with HTTP 429 + Retry-After."""

    async def _enforce(request: Request) -> None:
        settings = get_settings()
        client_ip = get_client_ip(request, trust_proxy=settings.trust_proxy_headers)
        key = f"{bucket}:{client_ip}"
        allowed, retry_after = _auth_limiter.check(
            key=key,
            max_requests=max(1, int(max_requests_fn())),
            window_sec=max(1, int(window_sec_fn())),
        )
        if not allowed:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"{detail} Повторите через {retry_after} сек.",
                headers={"Retry-After": str(retry_after)},
            )

    return _enforce
