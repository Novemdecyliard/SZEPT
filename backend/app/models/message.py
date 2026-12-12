
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database.connection import Base


class Message(Base):
    __tablename__ = "messages"

    # Wiadomość prywatna ma conversation_id i channel == "private";
    # wiadomość kanału publicznego ma conversation_id NULL i nazwę kanału.
    # Constraint uniemożliwia „wyciek” prywatnej wiadomości na kanał.
    __table_args__ = (
        CheckConstraint(
            "(conversation_id IS NULL AND channel <> 'private') "
            "OR (conversation_id IS NOT NULL AND channel = 'private')",
            name="ck_message_channel_scope",
        ),
        Index("ix_messages_conversation_id_id", "conversation_id", "id"),
    )

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
    )

    channel: Mapped[str] = mapped_column(
        String(32),
        default="general",
        nullable=False,
        index=True,
    )

    conversation_id: Mapped[int | None] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )

    sender_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    content: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
