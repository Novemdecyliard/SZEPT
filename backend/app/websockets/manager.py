import asyncio
import threading

from fastapi import WebSocket


class ConnectionManager:
    def __init__(self):
        self.connections: dict[str, set[WebSocket]] = {
            "general": set(),
        }
        self._session_connections: dict[int, set[WebSocket]] = {}
        self._connection_sessions: dict[WebSocket, int] = {}
        self._connection_loops: dict[WebSocket, asyncio.AbstractEventLoop] = {}
        self._lock = threading.RLock()

    async def connect(self, websocket: WebSocket, channel: str, session_id: int):
        await websocket.accept()
        with self._lock:
            self.connections.setdefault(channel, set()).add(websocket)
            self._session_connections.setdefault(session_id, set()).add(websocket)
            self._connection_sessions[websocket] = session_id
            self._connection_loops[websocket] = asyncio.get_running_loop()

    def disconnect(self, websocket: WebSocket, channel: str):
        with self._lock:
            connections = self.connections.get(channel)

            if connections is not None:
                connections.discard(websocket)

            session_id = self._connection_sessions.pop(websocket, None)
            self._connection_loops.pop(websocket, None)
            if session_id is not None:
                session_connections = self._session_connections.get(session_id)
                if session_connections is not None:
                    session_connections.discard(websocket)
                    if not session_connections:
                        self._session_connections.pop(session_id, None)

    def invalidate_session(self, session_id: int) -> None:
        """Close every socket authenticated by a revoked session."""
        with self._lock:
            websockets = tuple(self._session_connections.get(session_id, ()))
            loops = {
                websocket: self._connection_loops.get(websocket)
                for websocket in websockets
            }

        for websocket, loop in loops.items():
            if loop is not None and not loop.is_closed():
                try:
                    loop.call_soon_threadsafe(
                        lambda socket=websocket: asyncio.create_task(
                            self._close_revoked(socket)
                        )
                    )
                except RuntimeError:
                    # The event loop may have stopped while revocation ran.
                    self.disconnect(websocket, "general")

    @staticmethod
    async def _close_revoked(websocket: WebSocket) -> None:
        try:
            await websocket.close(code=1008, reason="Session revoked")
        except Exception:
            pass

    async def broadcast(self, channel: str, message: dict):
        with self._lock:
            connections = self.connections.get(channel, set()).copy()

        for websocket in connections:
            try:
                await websocket.send_json(message)
            except Exception:
                self.disconnect(websocket, channel)


manager = ConnectionManager()
