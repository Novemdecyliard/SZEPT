from app.core.config import settings
from app.services import ratelimit
from tests.conftest import COOKIE, PASSWORD


def test_register_login_me_logout(client, alice):
    response = client.post(
        "/api/auth/login",
        json={"identifier": "alice", "password": PASSWORD},
    )
    assert response.status_code == 200
    assert response.json()["nickname"] == "alice"
    assert "password" not in response.text and "password_hash" not in response.text
    assert client.get("/api/auth/me").json()["id"] == alice.id

    assert client.post("/api/auth/logout").status_code == 204
    assert client.get("/api/auth/me").status_code == 401


def test_login_wrong_password_and_unknown_user_look_identical(client, alice):
    wrong = client.post("/api/auth/login", json={"identifier": "alice", "password": "zle-haslo-123"})
    unknown = client.post("/api/auth/login", json={"identifier": "nikt", "password": "zle-haslo-123"})

    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()


def test_login_rate_limit(client, alice, monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_enabled", True)
    ratelimit.login_limiter.reset()

    codes = [
        client.post("/api/auth/login", json={"identifier": "alice", "password": "zle-haslo-123"}).status_code
        for _ in range(10)
    ]

    assert codes[:8] == [401] * 8
    assert codes[8:] == [429, 429]


def test_session_cookie_flags(client):
    response = client.post(
        "/api/auth/register",
        json={"email": "cookie@example.org", "nickname": "cookie", "password": PASSWORD,
              "confirm_password": PASSWORD, "accept_terms": True},
    )
    header = response.headers["set-cookie"].lower()
    assert COOKIE in header and "httponly" in header and "samesite=lax" in header


def test_expired_sessions_are_purged_on_login(client, alice, db):
    from sqlalchemy import text

    db.execute(text("UPDATE user_sessions SET expires_at = '2000-01-01 00:00:00'"))
    db.commit()

    client.post("/api/auth/login", json={"identifier": "alice", "password": PASSWORD})
    client.cookies.clear()

    assert db.execute(text("SELECT COUNT(*) FROM user_sessions")).scalar() == 1


def test_cross_origin_post_is_rejected(client, alice):
    evil = alice.post("/api/contacts/999", headers={"origin": "https://evil.example"})
    assert evil.status_code == 403

    same = alice.post("/api/contacts/999", headers={"origin": "http://testserver"})
    assert same.status_code == 404  # przeszło kontrolę Origin, brak użytkownika


def test_admin_assets_not_publicly_served(client, make_user):
    assert client.get("/static/test-profiles.html").status_code == 404
    assert client.get("/static/test-chat.html").status_code == 404
    assert client.get("/static/css/test-chat.css").status_code == 200
    assert client.get("/static/../backend/app/core/config.py").status_code == 404

    user = make_user("plain")
    admin = make_user("boss", admin=True)

    assert client.get("/debug").status_code == 401
    assert user.get("/debug").status_code == 403
    assert admin.get("/debug").status_code == 200
    assert admin.get("/test-profiles").status_code == 200


def test_endpoints_require_authentication(client):
    for method, url in [
        ("GET", "/api/conversations"),
        ("GET", "/api/conversations/1/messages"),
        ("POST", "/api/conversations/with/1/messages"),
        ("GET", "/api/contacts"),
        ("GET", "/api/messages"),
        ("GET", "/api/users/1"),
    ]:
        kwargs = {"json": {"content": "x"}} if method == "POST" else {}
        assert client.request(method, url, **kwargs).status_code == 401, url
