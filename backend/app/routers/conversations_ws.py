"""WebSocket prywatnych rozmów: jedno połączenie na użytkownika/kartę.

Protokół (JSON, tekstowe ramki, max 16 KB):

Klient → serwer
  {"type": "send",   "to_user_id": 5, "content": "tekst", "client_id": "x"}
  {"type": "typing", "to_user_id": 5}
  {"type": "ping"}

Serwer → klient
  {"type": "message", "id", "conversation_id", "sender_id", "sender_name",
   "content", "created_at"}              — nowa wiadomość (także własna)
  {"type": "ack", "client_id", "message_id", "conversation_id"}
  {"type": "typing", "from_user_id": 3}
  {"type": "pong"}
  {"type": "error", "code", "detail", "client_id"?}
"""
import logging

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from starlette.concurrency import run_in_threadpool

from app.database.connection import SessionLocal
from app.models import User
from app.services import conversations as service
from app.services.conversations import ConversationError
from app.services.ws_auth import (
    FrameError,
    FrameTooLarge,
    authenticate,
    make_connection,
    new_message_limiter,
    receive_frame,
    revalidate,
)
from app.websockets.manager import (
    CLOSE_POLICY,
    CLOSE_TOO_BIG,
    manager,
    user_key,
)

router = APIRouter(tags=["websocket"])
logger = logging.getLogger("szept.ws")


def _send_message(sender_id: int, to_user_id: int, content: object) -> dict:
    db = SessionLocal()

    try:
        sender = db.get(User, sender_id)
        message, conversation = service.send_private_message(
            db, sender, to_user_id, content
        )
        payload = service.serialize_message(message, sender)
        payload["created_at"] = payload["created_at"].isoformat()
        return payload
    finally:
        db.close()


def _typing_allowed(sender_id: int, to_user_id: int) -> bool:
    db = SessionLocal()

    try:
        service.check_can_send(db, sender_id, to_user_id)
        return True
    except ConversationError:
        return False
    finally:
        db.close()


def _error(code: str, detail: str, client_id: object = None) -> dict:
    frame = {"type": "error", "code": code, "detail": detail}

    if isinstance(client_id, str):
        frame["client_id"] = client_id[:64]

    return frame


def _int_or_none(value: object) -> int | None:
    # bool jest podklasą int — odrzucamy, żeby `true` nie oznaczało id 1.
    if isinstance(value, int) and not isinstance(value, bool) and value > 0:
        return value

    return None


@router.websocket("/ws/conversations")
async def conversations_socket(websocket: WebSocket):
    identity = await authenticate(websocket)

    if identity is None:
        return

    connection = make_connection(websocket, identity)
    await manager.connect(connection, user_key(identity.user_id))
    limiter = new_message_limiter()

    try:
        while True:
            try:
                data = await receive_frame(websocket)
            except FrameTooLarge:
                await websocket.close(code=CLOSE_TOO_BIG)
                return
            except FrameError as error:
                await websocket.send_json(_error("bad_frame", str(error)))
                continue

            # Sesja/konto mogły wygasnąć lub zostać wyłączone.
            if await revalidate(identity) is None:
                await websocket.close(code=CLOSE_POLICY)
                return

            client_id = data.get("client_id")

            if not limiter.hit("conversations"):
                await websocket.send_json(
                    _error("rate_limited", "Zbyt wiele wiadomości. Zwolnij.", client_id)
                )
                continue

            frame_type = data.get("type")

            if frame_type == "ping":
                await websocket.send_json({"type": "pong"})
                continue

            to_user_id = _int_or_none(data.get("to_user_id"))

            if frame_type not in ("send", "typing"):
                await websocket.send_json(
                    _error("unknown_type", "Nieznany typ ramki.", client_id)
                )
                continue

            if to_user_id is None:
                await websocket.send_json(
                    _error("invalid_recipient", "Nieprawidłowy odbiorca.", client_id)
                )
                continue

            if frame_type == "typing":
                if await run_in_threadpool(
                    _typing_allowed, identity.user_id, to_user_id
                ):
                    await manager.send_to(
                        user_key(to_user_id),
                        {"type": "typing", "from_user_id": identity.user_id},
                    )
                continue

            try:
                payload = await run_in_threadpool(
                    _send_message, identity.user_id, to_user_id, data.get("content")
                )
            except ConversationError as error:
                await websocket.send_json(
                    _error(error.code, error.detail, client_id)
                )
                continue

            await manager.send_to_users(
                [identity.user_id, to_user_id],
                {"type": "message", **payload},
            )

            ack = {
                "type": "ack",
                "message_id": payload["id"],
                "conversation_id": payload["conversation_id"],
            }

            if isinstance(client_id, str):
                ack["client_id"] = client_id[:64]

            await websocket.send_json(ack)

    except WebSocketDisconnect:
        pass
    except Exception:
        # Bez treści wiadomości w logach.
        logger.exception("Błąd połączenia WebSocket (conversations)")
    finally:
        manager.disconnect(connection)
