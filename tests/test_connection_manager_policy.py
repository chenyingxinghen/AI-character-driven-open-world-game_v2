import json
import sys
import unittest
from datetime import datetime
from pathlib import Path


V2_ROOT = Path(__file__).resolve().parents[1]
if str(V2_ROOT) not in sys.path:
    sys.path.insert(0, str(V2_ROOT))

from app.main import ConnectionManager, ConnectionManagerPolicy


class FakeWebSocket:
    def __init__(self):
        self.accepted = False
        self.sent_texts = []

    async def accept(self):
        self.accepted = True

    async def send_text(self, text):
        self.sent_texts.append(text)


class ConnectionManagerPolicyTests(unittest.IsolatedAsyncioTestCase):
    async def test_policy_controls_connection_status_and_message_envelope(self):
        manager = ConnectionManager(
            policy=ConnectionManagerPolicy(
                connection_status_message_type="status",
                connection_status_key="is_connected",
                message_type_key="kind",
                payload_key="body",
                timestamp_key="sent_at",
                timestamp_factory=lambda: datetime(2026, 1, 1, 1, 2, 3),
            )
        )
        ws = FakeWebSocket()

        await manager.connect(ws, "client-1")
        await manager.send_message(ws, "custom", {"value": 1})

        self.assertTrue(ws.accepted)
        self.assertIn("client-1", manager.active_connections)
        self.assertEqual(
            json.loads(ws.sent_texts[0]),
            {
                "kind": "status",
                "body": {"is_connected": True},
                "sent_at": "2026-01-01T01:02:03",
            },
        )
        self.assertEqual(
            json.loads(ws.sent_texts[1]),
            {
                "kind": "custom",
                "body": {"value": 1},
                "sent_at": "2026-01-01T01:02:03",
            },
        )


if __name__ == "__main__":
    unittest.main()
