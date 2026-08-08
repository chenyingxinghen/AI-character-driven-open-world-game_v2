import sys
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


V2_ROOT = Path(__file__).resolve().parents[1]
if str(V2_ROOT) not in sys.path:
    sys.path.insert(0, str(V2_ROOT))

from app import main


class Manager:
    def __init__(self):
        self.sent_messages = []

    async def send_message(self, ws, message_type, payload):
        self.sent_messages.append((ws, message_type, payload))


class Director:
    def __init__(self, outline):
        self.outline = outline

    def get_outline(self, session_id):
        return self.outline


class StoryOutlinePushPolicyTests(unittest.IsolatedAsyncioTestCase):
    async def test_default_policy_serializes_story_outline_timestamps(self):
        manager = Manager()
        outline = SimpleNamespace(
            id="outline-1",
            title="Clockwork Mystery",
            created_at=datetime(2026, 1, 1, 10, 0, 0),
            updated_at=datetime(2026, 1, 1, 11, 0, 0),
            story_beats=[
                SimpleNamespace(
                    id="beat-1",
                    title="Follow the signal",
                    triggered_at=datetime(2026, 1, 1, 10, 30, 0),
                )
            ],
        )

        with patch.object(main, "manager", manager), patch.object(
            main,
            "_director_service",
            Director(outline),
        ):
            await main.send_story_outline("ws-1", "s1")

        self.assertEqual(manager.sent_messages[0][0], "ws-1")
        self.assertEqual(manager.sent_messages[0][1], "story_outline_updated")
        payload = manager.sent_messages[0][2]["outline"]
        self.assertEqual(payload["created_at"], "2026-01-01T10:00:00")
        self.assertEqual(payload["updated_at"], "2026-01-01T11:00:00")
        self.assertEqual(
            payload["story_beats"][0]["triggered_at"],
            "2026-01-01T10:30:00",
        )

    async def test_policy_controls_message_payload_and_beats_contract(self):
        manager = Manager()
        created_at = datetime(2026, 1, 2, 9, 0, 0)
        completed_at = datetime(2026, 1, 2, 9, 45, 0)
        beat = {"id": "beat-1", "completed_at": completed_at}
        outline = {
            "id": "outline-1",
            "created_at": created_at,
            "plot_points": [beat],
        }

        with patch.object(main, "manager", manager), patch.object(
            main,
            "_director_service",
            Director(outline),
        ):
            await main.send_story_outline(
                "ws-1",
                "s1",
                policy=main.StoryOutlinePushPolicy(
                    message_type="outline_message",
                    payload_key="story",
                    source_beats_key="plot_points",
                    beats_key="beats",
                    timestamp_fields=("created_at",),
                    beat_timestamp_fields=("completed_at",),
                ),
            )

        self.assertEqual(manager.sent_messages[0][1], "outline_message")
        payload = manager.sent_messages[0][2]["story"]
        self.assertEqual(payload["created_at"], "2026-01-02T09:00:00")
        self.assertNotIn("plot_points", payload)
        self.assertEqual(payload["beats"][0]["completed_at"], "2026-01-02T09:45:00")
        self.assertIs(outline["created_at"], created_at)
        self.assertIs(beat["completed_at"], completed_at)

    async def test_no_outline_sends_no_message(self):
        manager = Manager()

        with patch.object(main, "manager", manager), patch.object(
            main,
            "_director_service",
            Director(None),
        ):
            await main.send_story_outline("ws-1", "s1")

        self.assertEqual(manager.sent_messages, [])


if __name__ == "__main__":
    unittest.main()
