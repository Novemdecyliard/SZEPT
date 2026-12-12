"""Rejestr połączeń WebSocket.

Połączenia są grupowane pod kluczami tekstowymi:
- ``channel:general`` — kanał testowy,
- ``user:<id>`` — wszystkie połączenia danego użytkownika (prywatne rozmowy).

Każde połączenie pamięta hash tokenu sesji i czas jej wygaśnięcia, dzięki
czemu wylogowanie i wygaśnięcie sesji faktycznie zamykają gniazdo.
"""
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone

from fastapi import WebSocket

from app.core.timeutil import as_utc

logger = logging.getLogger("szept.ws")

CLOSE_POLICY = 1008
CLOSE_TOO_BIG = 1009

GENERAL_KEY = "channel:general"


def user_key(user_id: int) -> str:
    return f"user:{user_id}"


@dataclass(eq=False)
class Connection:
    websocket: WebSocket
    user_id: int
    token_hash: str
    expires_at: datetime
    keys: set[str] = field(default_factory=set)

    def is_expired(self) -> bool:
        return as_utc(self.expires_at) <= datetime.now(timezone.utc)


class ConnectionManager:
    def __init__(self):
        self.groups: dict[str, set[Connection]] = {}

    async def connect(self, connection: Connection, *keys: str) -> None:
        await connection.websocket.accept()

        for key in keys:
            self.groups.setdefault(key, set()).add(connection)
            connection.keys.add(key)

    def disconnect(self, connection: Connection) -> None:
        for key in list(connection.keys):
            members = self.groups.get(key)

            if members is not None:
                members.discard(connection)

                if not members:
                    del self.groups[key]

        connection.keys.clear()

    async def _close(self, connection: Connection, code: int) -> None:
        self.disconnect(connection)

        try:
            await connection.websocket.close(code=code)
        except Exception:  # gniazdo mogło już zostać zamknięte
            pass

    async def send_to(self, key: str, message: dict) -> None:
        for connection in list(self.groups.get(key, ())):
            if connection.is_expired():
                await self._close(connection, CLOSE_POLICY)
                continue

            try:
                await connection.websocket.send_json(message)
            except Exception:
                self.disconnect(connection)

    async def send_to_users(self, user_ids, message: dict) -> None:
        for user_id in set(user_ids):
            await self.send_to(user_key(user_id), message)

    async def broadcast(self, key: str, message: dict) -> None:
        await self.send_to(key, message)

    async def close_session(self, token_hash: str) -> None:
        """Zamyka wszystkie połączenia należące do danej sesji."""
        seen: set[Connection] = set()

        for members in list(self.groups.values()):
            for connection in list(members):
                if connection.token_hash == token_hash and connection not in seen:
                    seen.add(connection)

        for connection in seen:
            await self._close(connection, CLOSE_POLICY)

    def online_user_ids(self) -> set[int]:
        return {
            int(key.split(":", 1)[1])
            for key in self.groups
            if key.startswith("user:")
        }


manager = ConnectionManager()
