"""Testy używają wyłącznie tymczasowej bazy SQLite tworzonej od zera
migracjami Alembic — nigdy prawdziwych danych użytkowników."""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
ROOT_DIR = BACKEND_DIR.parent

_tmp_dir = tempfile.mkdtemp(prefix="szept-tests-")
DB_PATH = Path(_tmp_dir) / "test.db"

os.environ["DATABASE_URL"] = f"sqlite:///{DB_PATH}"
os.environ["APP_ENV"] = "development"
os.environ["RATE_LIMIT_ENABLED"] = "false"
os.environ["ALLOWED_ORIGINS"] = ""

sys.path.insert(0, str(BACKEND_DIR))


def run_alembic(db_path: Path, *args: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "DATABASE_URL": f"sqlite:///{db_path}"}
    return subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=ROOT_DIR,  # celowo bez PYTHONPATH: sprawdza poprawność env.py
        env=env,
        capture_output=True,
        text=True,
    )


@pytest.fixture(scope="session", autouse=True)
def _migrated_database():
    result = run_alembic(DB_PATH, "upgrade", "head")
    assert result.returncode == 0, result.stderr


from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.database.connection import SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.services import ratelimit  # noqa: E402
from app.websockets.manager import manager  # noqa: E402

COOKIE = "szept_session"
PASSWORD = "Mocne-haslo-123"


class Actor:
    """Użytkownik testowy. Wszystkie żądania idą przez jednego TestClienta
    (jedna pętla zdarzeń), a cookie sesji jest podawane jawnie."""

    def __init__(self, client: TestClient, user: dict, token: str):
        self.client = client
        self.id = user["id"]
        self.nickname = user["nickname"]
        self.token = token

    @property
    def headers(self) -> dict:
        return {"cookie": f"{COOKIE}={self.token}"}

    def request(self, method: str, url: str, **kwargs):
        headers = {**self.headers, **kwargs.pop("headers", {})}
        return self.client.request(method, url, headers=headers, **kwargs)

    def get(self, url, **kw):
        return self.request("GET", url, **kw)

    def post(self, url, **kw):
        return self.request("POST", url, **kw)

    def delete(self, url, **kw):
        return self.request("DELETE", url, **kw)

    def ws(self, path: str, **kwargs):
        headers = {**self.headers, **kwargs.pop("headers", {})}
        return self.client.websocket_connect(path, headers=headers, **kwargs)

    def add_contact(self, other: "Actor"):
        response = self.post(f"/api/contacts/{other.id}")
        assert response.status_code == 201, response.text

    def send(self, other: "Actor", content: str):
        return self.post(
            f"/api/conversations/with/{other.id}/messages",
            json={"content": content},
        )


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture(autouse=True)
def _clean_state(client):
    ratelimit.login_limiter.reset()
    ratelimit.register_limiter.reset()
    manager.groups.clear()
    client.cookies.clear()

    with engine.begin() as connection:
        for table in (
            "messages",
            "conversations",
            "contacts",
            "user_sessions",
            "users",
        ):
            connection.execute(text(f"DELETE FROM {table}"))

    yield


@pytest.fixture
def make_user(client):
    counter = {"n": 0}

    def factory(nickname: str | None = None, admin: bool = False) -> Actor:
        counter["n"] += 1
        nickname = nickname or f"user{counter['n']}"
        response = client.post(
            "/api/auth/register",
            json={
                "email": f"{nickname}@example.org",
                "nickname": nickname,
                "password": PASSWORD,
                "confirm_password": PASSWORD,
                "accept_terms": True,
            },
        )
        assert response.status_code == 201, response.text
        token = response.cookies.get(COOKIE)
        client.cookies.clear()

        if admin:
            with engine.begin() as connection:
                connection.execute(
                    text("UPDATE users SET is_admin = 1 WHERE id = :id"),
                    {"id": response.json()["id"]},
                )

        return Actor(client, response.json(), token)

    return factory


@pytest.fixture
def alice(make_user):
    return make_user("alice")


@pytest.fixture
def bob(make_user):
    return make_user("bob")


@pytest.fixture
def carol(make_user):
    return make_user("carol")


@pytest.fixture
def db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
