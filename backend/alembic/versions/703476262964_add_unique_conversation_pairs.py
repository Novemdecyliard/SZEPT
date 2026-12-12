
"""add unique conversation pairs

Revision ID: 703476262964
Revises: e46634aef059
Create Date: 2026-11-29 16:43:24.907597

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '703476262964'
down_revision: Union[str, Sequence[str], None] = 'e46634aef059'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    with op.batch_alter_table("conversations", recreate="always") as batch_op:
        batch_op.create_unique_constraint(
            "uq_conversation_pair",
            ["user1_id", "user2_id"],
        )


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table("conversations", recreate="always") as batch_op:
        batch_op.drop_constraint(
            "uq_conversation_pair",
            type_="unique",
        )
