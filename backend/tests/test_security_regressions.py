import asyncio
import logging
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from app.routers.websocket import (
    _can_clear_test_history,
    _debug_log_message,
    logger,
)
from app.services.sessions import delete_session
from app.websockets.manager import ConnectionManager


class FakeWebSocket:
    def __init__(self):
        self.accepted = False
        self.close_calls = []
        self.closed = asyncio.Event()

    async def accept(self):
        self.accepted = True

    async def close(self, code, reason):
        self.close_calls.append((code, reason))
        self.closed.set()


class SecurityRegressionTests(unittest.IsolatedAsyncioTestCase):
    async def test_session_invalidation_closes_its_active_websocket(self):
        manager = ConnectionManager()
        websocket = FakeWebSocket()

        await manager.connect(websocket, "general", session_id=42)
        manager.invalidate_session(42)
        await asyncio.wait_for(websocket.closed.wait(), timeout=1)

        self.assertEqual(websocket.close_calls, [(1008, "Session revoked")])

    async def test_invalidation_is_scoped_to_the_matching_session(self):
        manager = ConnectionManager()
        matching = FakeWebSocket()
        other = FakeWebSocket()

        await manager.connect(matching, "general", session_id=42)
        await manager.connect(other, "general", session_id=43)
        manager.invalidate_session(42)
        await asyncio.wait_for(matching.closed.wait(), timeout=1)

        self.assertEqual(matching.close_calls, [(1008, "Session revoked")])
        self.assertEqual(other.close_calls, [])

    def test_deleting_a_session_notifies_manager_with_its_id(self):
        session = SimpleNamespace(id=42)

        class FakeDB:
            def scalar(self, query):
                return session

            def delete(self, value):
                self.deleted = value

            def commit(self):
                self.committed = True

        db = FakeDB()
        with patch("app.services.sessions.manager.invalidate_session") as invalidate:
            delete_session(db, "session-token")

        self.assertIs(db.deleted, session)
        self.assertTrue(db.committed)
        invalidate.assert_called_once_with(42)

    def test_test_history_clear_requires_admin_and_nonproduction(self):
        self.assertTrue(_can_clear_test_history("development", True))
        self.assertFalse(_can_clear_test_history("development", False))
        self.assertFalse(_can_clear_test_history("production", True))
        self.assertFalse(_can_clear_test_history("PRODUCTION", True))
        self.assertFalse(_can_clear_test_history("staging", True))

    def test_private_message_content_is_not_logged_in_production(self):
        records = []

        class CaptureHandler(logging.Handler):
            def emit(self, record):
                records.append(record.getMessage())

        handler = CaptureHandler()
        logger.addHandler(handler)
        old_level = logger.level
        logger.setLevel(logging.DEBUG)
        try:
            _debug_log_message("production", "private-nickname", "private-content")
            _debug_log_message("staging", "private-nickname", "private-content")
            self.assertEqual(records, [])

            _debug_log_message("development", "test-user", "debug-content")
            self.assertEqual(len(records), 1)
            self.assertIn("debug-content", records[0])
        finally:
            logger.removeHandler(handler)
            logger.setLevel(old_level)


if __name__ == "__main__":
    unittest.main()
