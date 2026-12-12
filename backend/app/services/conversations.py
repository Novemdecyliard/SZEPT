"""Logika prywatnych rozmów 1:1.

Zasady (decyzje projektowe):

* Jedna rozmowa na parę użytkowników. Para jest zapisywana jako
  (mniejsze_id, większe_id), co razem z UNIQUE i CHECK w bazie gwarantuje
  brak duplikatów niezależnie od tego, kto napisał pierwszy.
* Rozmowa powstaje dopiero wraz z pierwszą wiadomością (w jednej
  transakcji), więc nie ma pustych rozmów.
* Dostęp do rozmowy (historia, lista) mają wyłącznie jej uczestnicy.
  Dla osoby postronnej rozmowa „nie istnieje” (404), żeby nie ujawniać,
  które rozmowy są prowadzone.
* Wysyłanie wiadomości — kontakty są jednostronne:
    - nadawca może pisać do osoby, którą ma w swoich kontaktach;
    - albo odpowiedzieć w już istniejącej rozmowie, jeżeli to druga strona
      ma jego w kontaktach (czyli to ona zaczęła lub go dodała).
  Gdy A usunie B z kontaktów, A nie może już pisać do B, a B nie może pisać
  do A (A nie ma B, a B nie ma A „od A”). Historia pozostaje czytelna dla
  obu stron.
* Treść wiadomości jest tekstem jawnym; granica serializacji jest jedna
  (`serialize_message`), więc dodanie E2E (szyfrogram + metadane kluczy)
  nie będzie wymagało przepisywania warstwy API.
"""
from dataclasses import dataclass

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.timeutil import as_utc
from app.models import Contact, Conversation, Message, User

PRIVATE_CHANNEL = "private"
MAX_CONTENT_LENGTH = 4000


class ConversationError(Exception):
    def __init__(self, status_code: int, code: str, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.code = code
        self.detail = detail


def ordered_pair(user_a: int, user_b: int) -> tuple[int, int]:
    return (user_a, user_b) if user_a < user_b else (user_b, user_a)


def get_conversation_between(
    db: Session, user_a: int, user_b: int
) -> Conversation | None:
    low, high = ordered_pair(user_a, user_b)

    return db.scalar(
        select(Conversation).where(
            Conversation.user1_id == low,
            Conversation.user2_id == high,
        )
    )


def get_conversation_for_user(
    db: Session, conversation_id: int, user_id: int
) -> Conversation | None:
    """Zwraca rozmowę tylko wtedy, gdy użytkownik jest jej uczestnikiem."""
    return db.scalar(
        select(Conversation).where(
            Conversation.id == conversation_id,
            or_(
                Conversation.user1_id == user_id,
                Conversation.user2_id == user_id,
            ),
        )
    )


def other_user_id(conversation: Conversation, user_id: int) -> int:
    return (
        conversation.user2_id
        if conversation.user1_id == user_id
        else conversation.user1_id
    )


def has_contact(db: Session, owner_id: int, other_id: int) -> bool:
    return (
        db.scalar(
            select(Contact.id).where(
                Contact.user_id == owner_id,
                Contact.contact_id == other_id,
            )
        )
        is not None
    )


def can_send(
    db: Session,
    sender_id: int,
    recipient_id: int,
    conversation_exists: bool,
) -> bool:
    if sender_id == recipient_id:
        return False

    if has_contact(db, sender_id, recipient_id):
        return True

    return conversation_exists and has_contact(db, recipient_id, sender_id)


def normalize_content(content: object) -> str:
    if not isinstance(content, str):
        raise ConversationError(400, "invalid_content", "Brak treści wiadomości.")

    content = content.strip()

    if not content or len(content) > MAX_CONTENT_LENGTH:
        raise ConversationError(
            400,
            "invalid_content",
            f"Wiadomość musi mieć od 1 do {MAX_CONTENT_LENGTH} znaków.",
        )

    return content


def _get_active_user(db: Session, user_id: int) -> User:
    user = db.get(User, user_id)

    if user is None or not user.is_active:
        raise ConversationError(404, "user_not_found", "Nie znaleziono użytkownika.")

    return user


def check_can_send(db: Session, sender_id: int, recipient_id: int) -> None:
    """Rzuca ConversationError, gdy `sender` nie może pisać do `recipient`."""
    if sender_id == recipient_id:
        raise ConversationError(
            400, "self_conversation", "Nie możesz pisać do samego siebie."
        )

    _get_active_user(db, recipient_id)

    exists = get_conversation_between(db, sender_id, recipient_id) is not None

    if not can_send(db, sender_id, recipient_id, exists):
        raise ConversationError(
            403,
            "not_in_contacts",
            "Aby wysłać wiadomość, dodaj tego użytkownika do kontaktów.",
        )


def send_private_message(
    db: Session, sender: User, recipient_id: int, content: object
) -> tuple[Message, Conversation]:
    """Zapisuje wiadomość, tworząc rozmowę przy pierwszej wiadomości."""
    content = normalize_content(content)
    check_can_send(db, sender.id, recipient_id)

    conversation = get_conversation_between(db, sender.id, recipient_id)

    if conversation is None:
        low, high = ordered_pair(sender.id, recipient_id)
        conversation = Conversation(user1_id=low, user2_id=high)
        db.add(conversation)

        try:
            db.flush()
        except IntegrityError:
            # Równoległe pierwsze wiadomości obu stron: wygrywa pierwsza
            # rozmowa, druga wiadomość trafia do niej.
            db.rollback()
            conversation = get_conversation_between(db, sender.id, recipient_id)

            if conversation is None:
                raise

    message = Message(
        channel=PRIVATE_CHANNEL,
        conversation_id=conversation.id,
        sender_id=sender.id,
        content=content,
    )
    db.add(message)
    db.commit()
    db.refresh(message)
    db.refresh(conversation)

    return message, conversation


def serialize_message(message: Message, sender: User) -> dict:
    return {
        "id": message.id,
        "conversation_id": message.conversation_id,
        "sender_id": message.sender_id,
        "sender_name": sender.display_name or sender.nickname,
        "content": message.content,
        "created_at": as_utc(message.created_at),
    }


def serialize_user(user: User) -> dict:
    return {
        "id": user.id,
        "nickname": user.nickname,
        "display_name": user.display_name,
        "avatar_path": user.avatar_path,
    }


def list_messages(
    db: Session,
    conversation: Conversation,
    limit: int,
    before_id: int | None,
) -> list[dict]:
    query = (
        select(Message, User)
        .join(User, User.id == Message.sender_id)
        .where(Message.conversation_id == conversation.id)
    )

    if before_id is not None:
        query = query.where(Message.id < before_id)

    rows = db.execute(query.order_by(Message.id.desc()).limit(limit)).all()

    return [serialize_message(message, user) for message, user in reversed(rows)]


def list_conversations(db: Session, user_id: int) -> list[dict]:
    last_ids = (
        select(
            Message.conversation_id.label("conversation_id"),
            func.max(Message.id).label("last_id"),
        )
        .where(Message.conversation_id.is_not(None))
        .group_by(Message.conversation_id)
        .subquery()
    )

    rows = db.execute(
        select(Conversation, Message)
        .join(last_ids, last_ids.c.conversation_id == Conversation.id)
        .join(Message, Message.id == last_ids.c.last_id)
        .where(
            or_(
                Conversation.user1_id == user_id,
                Conversation.user2_id == user_id,
            )
        )
        .order_by(Message.id.desc())
    ).all()

    result = []

    for conversation, last in rows:
        other = db.get(User, other_user_id(conversation, user_id))
        sender = db.get(User, last.sender_id)

        if other is None or sender is None:
            continue

        result.append({
            "id": conversation.id,
            "user": serialize_user(other),
            "user_active": other.is_active,
            "can_send": other.is_active
            and can_send(db, user_id, other.id, True),
            "created_at": as_utc(conversation.created_at),
            "last_message": serialize_message(last, sender),
        })

    return result


@dataclass
class ConversationStatus:
    user: User
    conversation: Conversation | None
    can_send: bool


def get_status(db: Session, current_user_id: int, other_id: int) -> ConversationStatus:
    if other_id == current_user_id:
        raise ConversationError(
            400, "self_conversation", "Nie możesz pisać do samego siebie."
        )

    other = _get_active_user(db, other_id)
    conversation = get_conversation_between(db, current_user_id, other_id)

    return ConversationStatus(
        user=other,
        conversation=conversation,
        can_send=can_send(db, current_user_id, other_id, conversation is not None),
    )
