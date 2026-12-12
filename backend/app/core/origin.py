"""Sprawdzanie nagłówka Origin dla żądań zmieniających dane i WebSocketów.

Cookie sesji ma SameSite=Lax, ale dodatkowa kontrola Origin chroni przed
CSRF oraz Cross-Site WebSocket Hijacking także w sytuacjach, gdy
przeglądarka wyśle cookie między podobnymi domenami (np. subdomenami).
"""
from urllib.parse import urlsplit

from starlette.datastructures import Headers
from starlette.responses import JSONResponse

from app.core.config import settings

UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def is_origin_allowed(headers: Headers) -> bool:
    """Brak nagłówka Origin oznacza klienta niebędącego przeglądarką
    (curl, klient TUI) — takie połączenia i tak wymagają ważnej sesji."""
    origin = headers.get("origin")

    if origin is None:
        return True

    origin = origin.strip().rstrip("/").lower()

    if origin in settings.extra_origins:
        return True

    host = headers.get("host", "").lower()
    parts = urlsplit(origin)

    return bool(host) and parts.netloc == host


class OriginCheckMiddleware:
    """Czysty middleware ASGI (nie buforuje body, nie psuje WebSocketów)."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["method"] in UNSAFE_METHODS:
            headers = Headers(scope=scope)

            if not is_origin_allowed(headers):
                response = JSONResponse(
                    {"detail": "Niedozwolone źródło żądania."},
                    status_code=403,
                )
                await response(scope, receive, send)
                return

        await self.app(scope, receive, send)
