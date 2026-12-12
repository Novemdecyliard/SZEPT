"""private conversation integrity

Revision ID: c3a91f7d2b54
Revises: a547d0299b4b
Create Date: 2026-12-12

- konwersacje: wymuszona kolejność pary (user1_id < user2_id),
- wiadomości: constraint rozdzielający kanały publiczne od prywatnych,
- indeks (conversation_id, id) pod historię rozmowy.

Przed dodaniem ograniczeń istniejące dane są normalizowane bez utraty
wiadomości: odwrócone pary są zamieniane, a zduplikowane rozmowy łączone
(wiadomości trafiają do rozmowy o najmniejszym id). Rozmowa użytkownika
z samym sobą jest błędem danych — migracja przerywa się z komunikatem.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c3a91f7d2b54"
down_revision: Union[str, Sequence[str], None] = "a547d0299b4b"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _normalize_conversations(bind) -> None:
    rows = bind.execute(
        sa.text("SELECT id, user1_id, user2_id FROM conversations ORDER BY id")
    ).all()

    if any(user1 == user2 for _, user1, user2 in rows):
        raise RuntimeError(
            "W tabeli conversations istnieje rozmowa użytkownika z samym "
            "sobą. Usuń lub napraw ten rekord ręcznie (po wykonaniu kopii "
            "zapasowej) i uruchom migrację ponownie."
        )

    keeper_for_pair: dict[tuple[int, int], int] = {}

    for conversation_id, user1, user2 in rows:
        pair = (min(user1, user2), max(user1, user2))
        keeper = keeper_for_pair.setdefault(pair, conversation_id)

        if keeper != conversation_id:
            bind.execute(
                sa.text(
                    "UPDATE messages SET conversation_id = :keeper "
                    "WHERE conversation_id = :duplicate"
                ),
                {"keeper": keeper, "duplicate": conversation_id},
            )
            bind.execute(
                sa.text("DELETE FROM conversations WHERE id = :id"),
                {"id": conversation_id},
            )

    for (low, high), conversation_id in keeper_for_pair.items():
        bind.execute(
            sa.text(
                "UPDATE conversations SET user1_id = :low, user2_id = :high "
                "WHERE id = :id"
            ),
            {"low": low, "high": high, "id": conversation_id},
        )


def upgrade() -> None:
    bind = op.get_bind()

    _normalize_conversations(bind)

    # Wiadomości z conversation_id muszą mieć channel = 'private'.
    bind.execute(
        sa.text(
            "UPDATE messages SET channel = 'private' "
            "WHERE conversation_id IS NOT NULL"
        )
    )

    with op.batch_alter_table("conversations", recreate="always") as batch_op:
        batch_op.create_check_constraint(
            "ck_conversation_pair_order",
            "user1_id < user2_id",
        )

    with op.batch_alter_table("messages", recreate="always") as batch_op:
        batch_op.create_check_constraint(
            "ck_message_channel_scope",
            "(conversation_id IS NULL AND channel <> 'private') "
            "OR (conversation_id IS NOT NULL AND channel = 'private')",
        )
        batch_op.create_index(
            "ix_messages_conversation_id_id",
            ["conversation_id", "id"],
        )


def downgrade() -> None:
    with op.batch_alter_table("messages", recreate="always") as batch_op:
        batch_op.drop_index("ix_messages_conversation_id_id")
        batch_op.drop_constraint("ck_message_channel_scope", type_="check")

    with op.batch_alter_table("conversations", recreate="always") as batch_op:
        batch_op.drop_constraint("ck_conversation_pair_order", type_="check")
