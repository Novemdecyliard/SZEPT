
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.dependencies import get_db
from app.models import Message, User
from app.core.timeutil import as_utc
from app.routers.auth import get_current_user
from app.schemas import MessageCreate, MessageResponse


router = APIRouter(prefix="/api/messages", tags=["messages"])


def format_message(message: Message, user: User) -> dict:
    return {
        "id": message.id,
        "channel": message.channel,
        "sender_id": message.sender_id,
        "sender_name": user.display_name or user.nickname,
        "content": message.content,
        "created_at": as_utc(message.created_at),
    }


@router.get("", response_model=list[MessageResponse])
def get_messages(
    limit: int = Query(default=50, ge=1, le=100),
    before_id: int | None = Query(default=None, ge=1),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    query = (
        select(Message, User)
        .join(User, User.id == Message.sender_id)
        .where(
            Message.channel == "general",
            Message.conversation_id.is_(None),
        )
    )

    if before_id is not None:
        query = query.where(Message.id < before_id)

    results = db.execute(
        query.order_by(Message.id.desc()).limit(limit)
    ).all()

    return [
        format_message(message, user)
        for message, user in reversed(results)
    ]


@router.post(
    "",
    response_model=MessageResponse,
    status_code=status.HTTP_201_CREATED,
)
def send_message(
    data: MessageCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    content = data.content.strip()

    if not content:
        raise HTTPException(
            status_code=400,
            detail="Wiadomość nie może być pusta.",
        )

    message = Message(
        channel="general",
        conversation_id=None,
        sender_id=current_user.id,
        content=content,
    )

    db.add(message)
    db.commit()
    db.refresh(message)

    return format_message(message, current_user)
