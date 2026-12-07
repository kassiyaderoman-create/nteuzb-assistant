"""In-process sliding-window rate limiter.

Per-process only: with several API instances each instance limits separately,
which is documented in docs/DEPLOYMENT.md. Keys are bounded so memory cannot grow
without limit.
"""

from __future__ import annotations

import time
from collections import OrderedDict, deque


class RateLimiter:
    def __init__(self, max_keys: int = 50_000) -> None:
        self._hits: OrderedDict[str, deque[float]] = OrderedDict()
        self._max_keys = max_keys

    def hit(self, key: str, limit: int, window_seconds: float, now: float | None = None) -> float | None:
        """Record a hit. Returns None if allowed, else seconds until the next allowed hit."""
        current = time.monotonic() if now is None else now
        bucket = self._hits.get(key)
        if bucket is None:
            bucket = deque()
            self._hits[key] = bucket
            if len(self._hits) > self._max_keys:
                self._hits.popitem(last=False)
        else:
            self._hits.move_to_end(key)
        while bucket and bucket[0] <= current - window_seconds:
            bucket.popleft()
        if len(bucket) >= limit:
            return max(0.0, bucket[0] + window_seconds - current)
        bucket.append(current)
        return None

    def reset(self, key: str) -> None:
        self._hits.pop(key, None)
