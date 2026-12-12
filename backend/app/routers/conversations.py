from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    HTTPException,
    Query,
    status,
)
from sqlalchemy.orm import Session

from app.database.dependencies import get_db
from app.models import User
from app.routers.auth import get_current_user
from app.schemas.conversation import (
    ConversationStatusResponse,
    ConversationSummary,
    PrivateMessageCreate,
    PrivateMessageResponse,
)
from app.services import conversations as service
from app.services.conversations import ConversationError
from app.websockets.manager import manager

router = APIRouter(prefix="/api/conversations", tags=["conversations"])


def _http_error(error: ConversationError) -> HTTPException:
    return HTTPException(status_code=error.status_code, detail=error.detail)


@router.get("", response_model=list[ConversationSummary])
def list_conversations(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return service.list_conversations(db, current_user.id)


@router.get("/with/{user_id}", response_model=ConversationStatusResponse)
def get_conversation_status(
    user_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Czy rozmowa z użytkownikiem już istnieje i czy można do niego pisać.

    Nie tworzy rozmowy — ta powstaje dopiero przy pierwszej wiadomości.
    """
    try:
        info = service.get_status(db, current_user.id, user_id)
    except ConversationError as error:
        raise _http_error(error)

    return {
        "user": service.serialize_user(info.user),
        "conversation_id": info.conversation.id if info.conversation else None,
        "can_send": info.can_send,
    }


@router.post(
    "/with/{user_id}/messages",
    response_model=PrivateMessageResponse,
    status_code=status.HTTP_201_CREATED,
)
def send_message(
    user_id: int,
    data: PrivateMessageCreate,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        message, conversation = service.send_private_message(
            db, current_user, user_id, data.content
        )
    except ConversationError as error:
        raise _http_error(error)

    payload = service.serialize_message(message, current_user)

    background_tasks.add_task(
        manager.send_to_users,
        [current_user.id, user_id],
        {"type": "message", **_jsonable(payload)},
    )

    return payload


@router.get(
    "/{conversation_id}/messages",
    response_model=list[PrivateMessageResponse],
)
def get_messages(
    conversation_id: int,
    limit: int = Query(default=50, ge=1, le=100),
    before_id: int | None = Query(default=None, ge=1),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    conversation = service.get_conversation_for_user(
        db, conversation_id, current_user.id
    )

    if conversation is None:
        # 404 zamiast 403: nie ujawniamy istnienia cudzych rozmów.
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Nie znaleziono rozmowy.",
        )

    return service.list_messages(db, conversation, limit, before_id)


def _jsonable(payload: dict) -> dict:
    created_at = payload["created_at"]

    return {**payload, "created_at": created_at.isoformat()}
