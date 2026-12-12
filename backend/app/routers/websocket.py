import logging

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from sqlalchemy import delete
from starlette.concurrency import run_in_threadpool

from app.core.timeutil import utc_iso
from app.database.connection import SessionLocal
from app.models import Message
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
    GENERAL_KEY,
    manager,
)

router = APIRouter(tags=["websocket"])
logger = logging.getLogger("szept.ws")

# Komendy administratora na kanale general. Stara nazwa zostaje jako alias
# dla zgodności, ale wymaga teraz uprawnień is_admin (a nie konkretnego nicku).
CLEAR_COMMANDS = {"/clear", "/clean-test1user123"}


def _save_general_message(user_id: int, content: str) -> Message:
    db = SessionLocal()

    try:
        message = Message(
            channel="general",
            conversation_id=None,
            sender_id=user_id,
            content=content,
        )
        db.add(message)
        db.commit()
        db.refresh(message)
        return message
    finally:
        db.close()


def _clear_general() -> None:
    db = SessionLocal()

    try:
        db.execute(
            delete(Message).where(
                Message.channel == "general",
                Message.conversation_id.is_(None),
            )
        )
        db.commit()
    finally:
        db.close()


@router.websocket("/ws/channels/general")
async def general_channel(websocket: WebSocket):
    identity = await authenticate(websocket)

    if identity is None:
        return

    connection = make_connection(websocket, identity)
    await manager.connect(connection, GENERAL_KEY)
    limiter = new_message_limiter()
    limiter_key = "general"

    try:
        while True:
            try:
                data = await receive_frame(websocket)
            except FrameTooLarge:
                await websocket.close(code=CLOSE_TOO_BIG)
                return
            except FrameError as error:
                await websocket.send_json(
                    {"type": "error", "detail": str(error)}
                )
                continue

            # Sesja i konto mogły się zmienić od chwili połączenia.
            current = await revalidate(identity)

            if current is None:
                await websocket.close(code=CLOSE_POLICY)
                return

            if not limiter.hit(limiter_key):
                await websocket.send_json({
                    "type": "error",
                    "detail": "Zbyt wiele wiadomości. Zwolnij.",
                })
                continue

            content = data.get("content")

            if not isinstance(content, str):
                await websocket.send_json({
                    "type": "error",
                    "detail": "Brak treści wiadomości.",
                })
                continue

            content = content.strip()

            if content in CLEAR_COMMANDS:
                if not current.is_admin:
                    await websocket.send_json({
                        "type": "error",
                        "detail": "Brak uprawnień administratora.",
                    })
                    continue

                await run_in_threadpool(_clear_general)
                await manager.broadcast(GENERAL_KEY, {
                    "type": "history_cleared",
                    "by": current.display_name,
                })
                continue

            if not content or len(content) > 4000:
                await websocket.send_json({
                    "type": "error",
                    "detail": "Wiadomość musi mieć od 1 do 4000 znaków.",
                })
                continue

            message = await run_in_threadpool(
                _save_general_message, current.user_id, content
            )

            await manager.broadcast(GENERAL_KEY, {
                "type": "message",
                "id": message.id,
                "channel": message.channel,
                "sender_id": current.user_id,
                "sender_name": current.display_name,
                "content": message.content,
                "created_at": utc_iso(message.created_at),
            })

    except WebSocketDisconnect:
        pass
    except Exception:
        # Treść wiadomości nie trafia do logów — tylko informacja o błędzie.
        logger.exception("Błąd połączenia WebSocket (general)")
    finally:
        manager.disconnect(connection)
