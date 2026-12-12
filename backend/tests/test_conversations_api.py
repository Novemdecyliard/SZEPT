import threading

from sqlalchemy import text

from app.database.connection import SessionLocal
from app.models import User
from app.services import conversations as service


def count(db, table):
    return db.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar()


def test_no_empty_conversations(alice, bob, db):
    alice.add_contact(bob)

    status = alice.get(f"/api/conversations/with/{bob.id}").json()
    assert status["conversation_id"] is None and status["can_send"] is True
    assert alice.get("/api/conversations").json() == []
    assert count(db, "conversations") == 0


def test_cannot_message_without_contact(alice, bob, db):
    response = alice.send(bob, "cześć")

    assert response.status_code == 403
    assert count(db, "conversations") == 0 and count(db, "messages") == 0


def test_first_message_creates_single_conversation_in_both_directions(alice, bob, db):
    alice.add_contact(bob)
    first = alice.send(bob, "  cześć Bob  ")
    assert first.status_code == 201
    body = first.json()
    assert body["content"] == "cześć Bob" and body["sender_id"] == alice.id
    assert body["created_at"].endswith("Z") or "+00:00" in body["created_at"]

    # Bob nie ma Alice w kontaktach, ale może odpowiedzieć w istniejącej rozmowie.
    reply = bob.send(alice, "hej")
    assert reply.status_code == 201
    assert reply.json()["conversation_id"] == body["conversation_id"]

    alice.send(bob, "trzecia")
    assert count(db, "conversations") == 1
    row = db.execute(text("SELECT user1_id, user2_id FROM conversations")).one()
    assert row == tuple(sorted((alice.id, bob.id)))

    for actor, other in ((alice, bob), (bob, alice)):
        listing = actor.get("/api/conversations").json()
        assert len(listing) == 1
        assert listing[0]["user"]["id"] == other.id
        assert listing[0]["last_message"]["content"] == "trzecia"
        history = actor.get(f"/api/conversations/{body['conversation_id']}/messages").json()
        assert [m["content"] for m in history] == ["cześć Bob", "hej", "trzecia"]


def test_sender_cannot_be_spoofed(alice, bob):
    alice.add_contact(bob)
    response = alice.post(
        f"/api/conversations/with/{bob.id}/messages",
        json={"content": "x", "sender_id": bob.id, "conversation_id": 999},
    )
    assert response.status_code == 201
    assert response.json()["sender_id"] == alice.id


def test_stranger_cannot_read_or_use_conversation(alice, bob, carol):
    alice.add_contact(bob)
    conversation_id = alice.send(bob, "tajne").json()["conversation_id"]

    assert carol.get(f"/api/conversations/{conversation_id}/messages").status_code == 404
    assert carol.get("/api/conversations").json() == []
    assert alice.get("/api/conversations/99999/messages").status_code == 404
    # Carol nie dostanie rozmowy A-B przez "with" — to jej własna, nowa para.
    assert carol.get(f"/api/conversations/with/{alice.id}").json()["conversation_id"] is None


def test_removing_contact_keeps_history_but_blocks_sending(alice, bob):
    alice.add_contact(bob)
    conversation_id = alice.send(bob, "przed usunięciem").json()["conversation_id"]

    assert alice.delete(f"/api/contacts/{bob.id}").status_code == 204

    assert alice.send(bob, "po usunięciu").status_code == 403
    assert bob.send(alice, "odpowiedź").status_code == 403
    for actor in (alice, bob):
        history = actor.get(f"/api/conversations/{conversation_id}/messages").json()
        assert [m["content"] for m in history] == ["przed usunięciem"]
        assert actor.get("/api/conversations").json()[0]["can_send"] is False


def test_validation_errors(alice, bob, db, make_user):
    alice.add_contact(bob)

    assert alice.send(alice, "ja").status_code == 400
    assert alice.post("/api/conversations/with/99999/messages", json={"content": "x"}).status_code == 404
    assert alice.send(bob, "   ").status_code == 400
    assert alice.send(bob, "x" * 4001).status_code == 422
    assert alice.post(f"/api/conversations/with/{bob.id}/messages", json={}).status_code == 422
    assert count(db, "messages") == 0

    db.execute(text("UPDATE users SET is_active = 0 WHERE id = :id"), {"id": bob.id})
    db.commit()
    assert alice.send(bob, "x").status_code == 404


def test_history_pagination(alice, bob):
    alice.add_contact(bob)
    for index in range(7):
        conversation_id = alice.send(bob, f"m{index}").json()["conversation_id"]

    url = f"/api/conversations/{conversation_id}/messages"
    page = alice.get(url, params={"limit": 3}).json()
    assert [m["content"] for m in page] == ["m4", "m5", "m6"]

    older = alice.get(url, params={"limit": 3, "before_id": page[0]["id"]}).json()
    assert [m["content"] for m in older] == ["m1", "m2", "m3"]
    assert alice.get(url, params={"limit": 0}).status_code == 422
    assert alice.get(url, params={"limit": 101}).status_code == 422


def test_private_messages_are_separate_from_general(alice, bob):
    alice.add_contact(bob)
    alice.send(bob, "prywatna")
    assert alice.post("/api/messages", json={"content": "publiczna"}).status_code == 201

    general = bob.get("/api/messages").json()
    assert [m["content"] for m in general] == ["publiczna"]
    assert all(m["channel"] == "general" for m in general)


def test_simultaneous_first_messages_create_one_conversation(alice, bob, db):
    alice.add_contact(bob)
    bob.add_contact(alice)
    barrier = threading.Barrier(2)
    results = []

    def worker(sender_id, recipient_id):
        session = SessionLocal()
        try:
            sender = session.get(User, sender_id)
            barrier.wait()
            _, conversation = service.send_private_message(session, sender, recipient_id, "hej")
            results.append(conversation.id)
        finally:
            session.close()

    threads = [
        threading.Thread(target=worker, args=(alice.id, bob.id)),
        threading.Thread(target=worker, args=(bob.id, alice.id)),
    ]
    [t.start() for t in threads]
    [t.join() for t in threads]

    assert len(results) == 2 and results[0] == results[1]
    assert count(db, "conversations") == 1 and count(db, "messages") == 2
