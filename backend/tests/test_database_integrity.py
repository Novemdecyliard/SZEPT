import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.database.connection import engine
from app.models import Conversation, Message


def test_foreign_keys_are_enforced():
    with engine.connect() as connection:
        assert connection.execute(text("PRAGMA foreign_keys")).scalar() == 1


def test_conversation_pair_must_be_ordered_and_distinct(db, alice, bob):
    low, high = sorted((alice.id, bob.id))

    db.add(Conversation(user1_id=high, user2_id=low))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()

    db.add(Conversation(user1_id=alice.id, user2_id=alice.id))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()

    db.add(Conversation(user1_id=low, user2_id=high))
    db.commit()

    db.add(Conversation(user1_id=low, user2_id=high))
    with pytest.raises(IntegrityError):
        db.commit()


def test_private_and_public_messages_cannot_be_mixed(db, alice, bob):
    low, high = sorted((alice.id, bob.id))
    conversation = Conversation(user1_id=low, user2_id=high)
    db.add(conversation)
    db.commit()

    # Prywatna wiadomość z domyślnym channel="general" → odrzucona.
    db.add(Message(channel="general", conversation_id=conversation.id,
                   sender_id=alice.id, content="x"))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()

    # Publiczna wiadomość z channel="private" → odrzucona.
    db.add(Message(channel="private", conversation_id=None,
                   sender_id=alice.id, content="x"))
    with pytest.raises(IntegrityError):
        db.commit()


def test_deleting_user_cascades(db, alice, bob):
    assert alice.send  # fixture sanity
    alice.add_contact(bob)
    assert alice.send(bob, "cześć").status_code == 201

    db.execute(text("DELETE FROM users WHERE id = :id"), {"id": alice.id})
    db.commit()

    assert db.execute(text("SELECT COUNT(*) FROM messages")).scalar() == 0
    assert db.execute(text("SELECT COUNT(*) FROM conversations")).scalar() == 0
    assert db.execute(text("SELECT COUNT(*) FROM contacts")).scalar() == 0
