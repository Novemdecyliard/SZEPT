"""Wspólne narzędzia dla endpointów WebSocket: uwierzytelnienie, kontrola
Origin, odczyt ramek i ograniczanie tempa wiadomości."""
import json
from dataclasses import dataclass
from datetime import datetime

from fastapi import WebSocket, WebSocketDisconnect
from starlette.concurrency import run_in_threadpool

from app.core.origin import is_origin_allowed
from app.database.connection import SessionLocal
from app.models import User
from app.routers.auth import COOKIE_NAME
from app.services.ratelimit import SlidingWindowLimiter
from app.services.security import hash_session_token
from app.services.sessions import get_session
from app.websockets.manager import CLOSE_POLICY, Connection

MAX_FRAME_BYTES = 16 * 1024


@dataclass
class WsIdentity:
    user_id: int
    nickname: str
    display_name: str
    is_admin: bool
    token: str
    token_hash: str
    expires_at: datetime


class FrameError(Exception):
    """Ramka niezgodna z protokołem (zły JSON, nie-tekst, zły typ)."""


class FrameTooLarge(Exception):
    pass


def _load_identity(token: str) -> WsIdentity | None:
    db = SessionLocal()

    try:
        session = get_session(db, token)

        if session is None:
            return None

        user = db.get(User, session.user_id)

        if user is None or not user.is_active:
            return None

        return WsIdentity(
            user_id=user.id,
            nickname=user.nickname,
            display_name=user.display_name or user.nickname,
            is_admin=user.is_admin,
            token=token,
            token_hash=hash_session_token(token),
            expires_at=session.expires_at,
        )
    finally:
        db.close()


async def authenticate(websocket: WebSocket) -> WsIdentity | None:
    """Zwraca tożsamość albo zamyka gniazdo (1008) przed jego zaakceptowaniem."""
    token = websocket.cookies.get(COOKIE_NAME)

    if not is_origin_allowed(websocket.headers) or not token:
        await websocket.close(code=CLOSE_POLICY)
        return None

    identity = await run_in_threadpool(_load_identity, token)

    if identity is None:
        await websocket.close(code=CLOSE_POLICY)
        return None

    return identity


async def revalidate(identity: WsIdentity) -> WsIdentity | None:
    """Ponownie sprawdza sesję i konto (wywoływane przy każdej wiadomości)."""
    return await run_in_threadpool(_load_identity, identity.token)


def make_connection(websocket: WebSocket, identity: WsIdentity) -> Connection:
    return Connection(
        websocket=websocket,
        user_id=identity.user_id,
        token_hash=identity.token_hash,
        expires_at=identity.expires_at,
    )


async def receive_frame(websocket: WebSocket) -> dict:
    message = await websocket.receive()

    if message["type"] == "websocket.disconnect":
        raise WebSocketDisconnect(message.get("code", 1000))

    raw = message.get("text")

    if raw is None:
        raise FrameError("Dozwolone są tylko ramki tekstowe (JSON).")

    if len(raw.encode("utf-8")) > MAX_FRAME_BYTES:
        raise FrameTooLarge()

    try:
        data = json.loads(raw)
    except ValueError:
        raise FrameError("Nieprawidłowy JSON.")

    if not isinstance(data, dict):
        raise FrameError("Nieprawidłowy format wiadomości.")

    return data


def new_message_limiter() -> SlidingWindowLimiter:
    """Limit ramek na jedno połączenie: 30 na 10 sekund."""
    return SlidingWindowLimiter(limit=30, window_seconds=10)
