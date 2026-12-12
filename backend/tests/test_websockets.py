import json

import pytest
from starlette.websockets import WebSocketDisconnect

from app.websockets.manager import manager


def assert_rejected(factory):
    with pytest.raises(WebSocketDisconnect) as info:
        with factory() as ws:
            ws.receive_json()
    assert info.value.code == 1008


def drain_until(ws, wanted_type):
    for _ in range(10):
        frame = ws.receive_json()
        if frame["type"] == wanted_type:
            return frame
    raise AssertionError(f"brak ramki {wanted_type}")


def test_unauthenticated_and_foreign_origin_rejected(client, alice):
    assert_rejected(lambda: client.websocket_connect("/ws/conversations"))
    assert_rejected(lambda: client.websocket_connect(
        "/ws/conversations", headers={"cookie": "szept_session=nieprawidlowy"}))
    assert_rejected(lambda: alice.ws("/ws/conversations", headers={"origin": "https://evil.example"}))
    assert_rejected(lambda: client.websocket_connect("/ws/channels/general"))
    assert_rejected(lambda: alice.ws("/ws/channels/general", headers={"origin": "https://evil.example"}))


def test_live_delivery_ack_and_persistence(alice, bob, carol):
    alice.add_contact(bob)

    with alice.ws("/ws/conversations") as ws_a, bob.ws("/ws/conversations") as ws_b, \
            carol.ws("/ws/conversations") as ws_c:
        ws_a.send_json({"type": "send", "to_user_id": bob.id, "content": " hej ", "client_id": "c1"})

        for ws in (ws_a, ws_b):
            message = drain_until(ws, "message")
            assert message["content"] == "hej"
            assert message["sender_id"] == alice.id
            assert message["created_at"].endswith("+00:00")

        ack = drain_until(ws_a, "ack")
        assert ack["client_id"] == "c1" and ack["message_id"] == message["id"]

        # Odpowiedź Boba (nie ma Alice w kontaktach) też działa na żywo.
        ws_b.send_json({"type": "send", "to_user_id": alice.id, "content": "cześć"})
        assert drain_until(ws_a, "message")["sender_id"] == bob.id

        # Carol nic nie dostała; sprawdzamy odpowiedzią na ping, że nic nie czeka.
        ws_c.send_json({"type": "ping"})
        assert ws_c.receive_json() == {"type": "pong"}

    history = alice.get(f"/api/conversations/{message['conversation_id']}/messages").json()
    assert [m["content"] for m in history] == ["hej", "cześć"]


def test_ws_sender_cannot_be_spoofed(alice, bob):
    alice.add_contact(bob)

    with alice.ws("/ws/conversations") as ws:
        ws.send_json({"type": "send", "to_user_id": bob.id, "content": "x",
                      "sender_id": bob.id, "from_user_id": bob.id})
        assert drain_until(ws, "message")["sender_id"] == alice.id


def test_ws_without_contact_is_refused_and_nothing_stored(alice, bob, db):
    from tests.test_conversations_api import count

    with alice.ws("/ws/conversations") as ws:
        ws.send_json({"type": "send", "to_user_id": bob.id, "content": "x", "client_id": "k"})
        error = ws.receive_json()

    assert error["type"] == "error" and error["code"] == "not_in_contacts"
    assert error["client_id"] == "k"
    assert count(db, "messages") == 0 and count(db, "conversations") == 0


def test_rest_send_is_delivered_live(alice, bob):
    alice.add_contact(bob)

    with bob.ws("/ws/conversations") as ws_b:
        assert alice.send(bob, "przez REST").status_code == 201
        message = drain_until(ws_b, "message")

    assert message["content"] == "przez REST" and message["sender_id"] == alice.id


def test_typing_indicator_only_when_allowed(alice, bob, carol):
    alice.add_contact(bob)

    with alice.ws("/ws/conversations") as ws_a, bob.ws("/ws/conversations") as ws_b:
        ws_a.send_json({"type": "typing", "to_user_id": bob.id})
        assert ws_b.receive_json() == {"type": "typing", "from_user_id": alice.id}

        # Carol nie ma Alice w kontaktach — wskaźnik nie jest przekazywany.
        ws_a.send_json({"type": "typing", "to_user_id": carol.id})
        ws_a.send_json({"type": "ping"})
        assert ws_a.receive_json() == {"type": "pong"}


def test_malformed_frames_do_not_kill_connection(alice):
    with alice.ws("/ws/conversations") as ws:
        ws.send_text("to nie jest json")
        assert ws.receive_json()["code"] == "bad_frame"
        ws.send_text("[1, 2]")
        assert ws.receive_json()["code"] == "bad_frame"
        ws.send_bytes(b"\x00\x01")
        assert ws.receive_json()["code"] == "bad_frame"
        ws.send_json({"type": "nieznany"})
        assert ws.receive_json()["code"] == "unknown_type"
        ws.send_json({"type": "send", "to_user_id": True, "content": "x"})
        assert ws.receive_json()["code"] == "invalid_recipient"
        ws.send_json({"type": "ping"})
        assert ws.receive_json() == {"type": "pong"}


def test_oversized_frame_closes_connection(alice):
    with pytest.raises(WebSocketDisconnect) as info:
        with alice.ws("/ws/conversations") as ws:
            ws.send_text(json.dumps({"type": "send", "content": "x" * 20000}))
            ws.receive_json()
    assert info.value.code == 1009


def test_frame_rate_limit(alice):
    with alice.ws("/ws/conversations") as ws:
        codes = []
        for _ in range(32):
            ws.send_json({"type": "ping"})
            frame = ws.receive_json()
            codes.append(frame.get("code", frame["type"]))

    assert codes[:30] == ["pong"] * 30 and codes[30:] == ["rate_limited"] * 2


def test_logout_closes_open_sockets_and_revokes_token(client, alice, bob):
    alice.add_contact(bob)

    with alice.ws("/ws/conversations") as ws:
        assert alice.post("/api/auth/logout").status_code == 204

        with pytest.raises(WebSocketDisconnect) as info:
            ws.receive_json()
        assert info.value.code == 1008

    assert alice.get("/api/auth/me").status_code == 401
    assert_rejected(lambda: alice.ws("/ws/conversations"))
    assert manager.groups == {}


def test_expired_session_is_dropped_on_next_message(alice, db):
    from sqlalchemy import text

    with alice.ws("/ws/conversations") as ws:
        db.execute(text("UPDATE user_sessions SET expires_at = '2000-01-01 00:00:00'"))
        db.commit()
        ws.send_json({"type": "ping"})

        with pytest.raises(WebSocketDisconnect) as info:
            ws.receive_json()
        assert info.value.code == 1008


def test_general_channel_still_works_and_admin_clear(client, make_user, capsys):
    user = make_user("plain")
    admin = make_user("boss", admin=True)

    with user.ws("/ws/channels/general") as ws_u, admin.ws("/ws/channels/general") as ws_a:
        ws_u.send_json({"content": "tajna treść 12345"})
        for ws in (ws_u, ws_a):
            message = ws.receive_json()
            assert message["type"] == "message" and message["content"] == "tajna treść 12345"

        # Zwykły użytkownik — także nickiem „test1” ze starego kodu — nie czyści kanału.
        ws_u.send_json({"content": "/clean-test1user123"})
        assert ws_u.receive_json()["type"] == "error"
        assert len(user.get("/api/messages").json()) == 1

        ws_a.send_json({"content": "/clear"})
        assert ws_u.receive_json()["type"] == "history_cleared"
        assert ws_a.receive_json()["type"] == "history_cleared"

    assert user.get("/api/messages").json() == []
    # Treść wiadomości nie trafia na stdout/stderr (stary debug print usunięty).
    captured = capsys.readouterr()
    assert "tajna treść" not in captured.out + captured.err


def test_general_ws_message_not_visible_in_private_history(alice, bob):
    alice.add_contact(bob)

    with alice.ws("/ws/channels/general") as ws:
        ws.send_json({"content": "publiczna"})
        ws.receive_json()

    alice.send(bob, "prywatna")
    listing = bob.get("/api/conversations").json()
    history = bob.get(f"/api/conversations/{listing[0]['id']}/messages").json()
    assert [m["content"] for m in history] == ["prywatna"]
