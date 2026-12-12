from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models import UserSession
from app.websockets.manager import manager
from app.services.security import (
    generate_session_token,
    hash_session_token,
)


def create_session(db: Session, user_id: int) -> tuple[str, UserSession]:
    token = generate_session_token()

    session = UserSession(
        user_id=user_id,
        token_hash=hash_session_token(token),
        expires_at=datetime.now(timezone.utc)
        + timedelta(hours=settings.session_expire_hours),
    )

    db.add(session)
    db.commit()
    db.refresh(session)

    return token, session


def get_session(db: Session, token: str) -> UserSession | None:
    token_hash = hash_session_token(token)

    session = db.scalar(
        select(UserSession).where(
            UserSession.token_hash == token_hash
        )
    )

    if session is None:
        return None

    expires_at = session.expires_at

    # SQLite może zwracać daty bez informacji o strefie czasowej.
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)

    if expires_at <= datetime.now(timezone.utc):
        session_id = session.id
        db.delete(session)
        db.commit()
        manager.invalidate_session(session_id)
        return None

    return session


def delete_session(db: Session, token: str) -> None:
    session = db.scalar(
        select(UserSession).where(
            UserSession.token_hash == hash_session_token(token)
        )
    )

    if session is not None:
        session_id = session.id
        db.delete(session)
        db.commit()
        manager.invalidate_session(session_id)
