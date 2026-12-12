
import logging

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from sqlalchemy import delete

from app.database.connection import SessionLocal
from app.core.config import settings
from app.models import Message, User
from app.routers.auth import COOKIE_NAME
from app.services.sessions import get_session
from app.websockets.manager import manager


router = APIRouter(tags=["websocket"])
logger = logging.getLogger(__name__)


def _debug_log_message(app_env: str, nickname: str, content: str) -> None:
    if app_env.lower() == "development":
        logger.debug("[SZEPT DEBUG] nickname=%r, content=%r", nickname, content)


def _can_clear_test_history(app_env: str, is_admin: bool) -> bool:
    return app_env.lower() == "development" and is_admin


@router.websocket("/ws/channels/general")
async def general_channel(websocket: WebSocket):
    token = websocket.cookies.get(COOKIE_NAME)

    if not token:
        await websocket.close(code=1008)
        return

    db = SessionLocal()

    try:
        session = get_session(db, token)

        if session is None:
            await websocket.close(code=1008)
            return

        user = db.get(User, session.user_id)

        if user is None or not user.is_active:
            await websocket.close(code=1008)
            return

        user_id = user.id
        nickname = user.nickname
        is_admin = user.is_admin
        session_id = session.id
        display_name = user.display_name or user.nickname

    finally:
        db.close()

    await manager.connect(websocket, "general", session_id)

    try:
        while True:
            data = await websocket.receive_json()

            if not isinstance(data, dict):
                await websocket.send_json({
                    "type": "error",
                    "detail": "Nieprawidłowy format wiadomości.",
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

            # Treści wiadomości są logowane wyłącznie w środowisku developerskim.
            _debug_log_message(settings.app_env, nickname, content)

            # Tymczasowa funkcja developerska do testowania czyszczenia historii.
            if content == "/clean-test1user123":
                if settings.app_env.lower() != "development":
                    await websocket.send_json({
                        "type": "error",
                        "detail": "Ta funkcja developerska jest wyłączona.",
                    })
                    continue

                if not _can_clear_test_history(settings.app_env, is_admin):
                    await websocket.send_json({
                        "type": "error",
                        "detail": "Brak uprawnień administratora.",
                    })
                    continue

                db = SessionLocal()

                try:
                    db.execute(
                        delete(Message).where(
                            Message.channel == "general"
                        )
                    )
                    db.commit()

                finally:
                    db.close()

                await manager.broadcast("general", {
                    "type": "history_cleared",
                    "by": display_name,
                })

                continue

            if not content or len(content) > 4000:
                await websocket.send_json({
                    "type": "error",
                    "detail": "Wiadomość musi mieć od 1 do 4000 znaków.",
                })
                continue

            db = SessionLocal()

            try:
                message = Message(
                    channel="general",
                    sender_id=user_id,
                    content=content,
                )

                db.add(message)
                db.commit()
                db.refresh(message)

                payload = {
                    "type": "message",
                    "id": message.id,
                    "channel": message.channel,
                    "sender_id": user_id,
                    "sender_name": display_name,
                    "content": message.content,
                    "created_at": (
                        message.created_at.isoformat()
                        if message.created_at
                        else None
                    ),
                }

            finally:
                db.close()

            await manager.broadcast("general", payload)

    except WebSocketDisconnect:
        manager.disconnect(websocket, "general")
