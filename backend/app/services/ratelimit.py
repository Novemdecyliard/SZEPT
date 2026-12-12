"""Prosty limiter przesuwanego okna, w pamięci procesu.

Wystarcza dla pojedynczej instancji developerskiej. Przy wielu procesach
lub serwerach trzeba będzie przenieść stan do współdzielonego magazynu
(np. Redis) — interfejs `hit()` pozostanie ten sam.
"""
import time
from collections import defaultdict, deque

from fastapi import HTTPException, status

from app.core.config import settings


class SlidingWindowLimiter:
    def __init__(self, limit: int, window_seconds: float):
        self.limit = limit
        self.window = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def hit(self, key: str) -> bool:
        """Zapisuje próbę. Zwraca False, gdy limit został przekroczony."""
        now = time.monotonic()
        hits = self._hits[key]

        while hits and now - hits[0] > self.window:
            hits.popleft()

        if len(hits) >= self.limit:
            return False

        hits.append(now)
        return True

    def reset(self) -> None:
        self._hits.clear()


login_limiter = SlidingWindowLimiter(limit=8, window_seconds=60)
register_limiter = SlidingWindowLimiter(limit=5, window_seconds=600)


def enforce(limiter: SlidingWindowLimiter, key: str) -> None:
    if not settings.rate_limit_enabled:
        return

    if not limiter.hit(key):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Zbyt wiele prób. Spróbuj ponownie za chwilę.",
        )
