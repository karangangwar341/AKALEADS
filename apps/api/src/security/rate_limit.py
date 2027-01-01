from __future__ import annotations

import threading
import time
from collections import defaultdict, deque


class SlidingWindowRateLimiter:
    """Thread-safe in-memory sliding-window rate limiter with stale-key eviction."""

    def __init__(self, max_requests: int = 120, window_seconds: int = 60, max_keys: int = 10_000):
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self.max_keys = max_keys
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def _evict_stale(self, now: float) -> None:
        cutoff = now - self.window_seconds
        stale = [k for k, q in self._hits.items() if not q or q[-1] <= cutoff]
        for k in stale:
            del self._hits[k]
        # Hard cap if still oversized under IP-spray attack
        if len(self._hits) > self.max_keys:
            overflow = len(self._hits) - self.max_keys
            for k in list(self._hits.keys())[:overflow]:
                del self._hits[k]

    def allow(self, key: str, max_requests: int | None = None, window_seconds: int | None = None) -> bool:
        limit = max_requests if max_requests is not None else self.max_requests
        window = window_seconds if window_seconds is not None else self.window_seconds
        now = time.monotonic()
        cutoff = now - window
        with self._lock:
            if len(self._hits) > self.max_keys:
                self._evict_stale(now)
            q = self._hits[key]
            while q and q[0] <= cutoff:
                q.popleft()
            if len(q) >= limit:
                return False
            q.append(now)
            return True

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()
