import sys
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace


V2_ROOT = Path(__file__).resolve().parents[1]
if str(V2_ROOT) not in sys.path:
    sys.path.insert(0, str(V2_ROOT))

from app.core.websocket_payloads import (
    serialize_game_state,
    serialize_partial_game_state,
    serialize_recap_list,
    serialize_session_recap,
    serialize_session_load_warning,
    serialize_session_summary,
)


class WebSocketPayloadTests(unittest.TestCase):
    def test_serialize_session_recap(self):
        recap = SimpleNamespace(
            id="r1",
            session_id="s1",
            title="近期进展",
            summary="故事推进了。",
            key_events=["事件1"],
            character_developments=[{"name": "Guide"}],
            start_time=datetime(2026, 1, 1, 10, 0, 0),
            end_time=datetime(2026, 1, 1, 11, 0, 0),
            created_at=datetime(2026, 1, 1, 11, 5, 0),
        )

        payload = serialize_session_recap(recap)

        self.assertEqual(payload["id"], "r1")
        self.assertEqual(payload["session_id"], "s1")
        self.assertEqual(payload["title"], "近期进展")
        self.assertEqual(payload["start_time"], "2026-01-01T10:00:00")

    def test_serialize_recap_list(self):
        recap = SimpleNamespace(
            id="r1",
            session_id="s1",
            title="近期进展",
            summary="故事推进了。",
            key_events=[],
            character_developments=[],
            start_time=datetime(2026, 1, 1, 10, 0, 0),
            end_time=datetime(2026, 1, 1, 11, 0, 0),
            created_at=datetime(2026, 1, 1, 11, 5, 0),
        )

        payload = serialize_recap_list([recap])

        self.assertEqual(len(payload), 1)
        self.assertEqual(payload[0]["id"], "r1")

    def test_serialize_session_summary(self):
        summary = SimpleNamespace(
            id="sum1",
            session_id="s1",
            total_events=4,
            total_interactions=2,
            unique_characters_involved=["guide"],
            locations_visited=["square"],
            narrative_summary="你抵达了广场。",
            emotional_arc="平静开端",
            key_themes=["探索"],
            first_event_time=datetime(2026, 1, 1, 10, 0, 0),
            last_event_time=datetime(2026, 1, 1, 11, 0, 0),
            created_at=datetime(2026, 1, 1, 11, 5, 0),
            updated_at=datetime(2026, 1, 1, 11, 10, 0),
        )

        payload = serialize_session_summary(summary)

        self.assertEqual(payload["id"], "sum1")
        self.assertEqual(payload["total_events"], 4)
        self.assertEqual(payload["updated_at"], "2026-01-01T11:10:00")

    def test_serialize_game_state(self):
        location = SimpleNamespace(
            id="square",
            name="Town Square",
            description="A calm plaza.",
            region="town",
            connections=["market"],
            atmosphere="calm",
        )
        game_time = SimpleNamespace(
            day=1,
            hour=9,
            minute=30,
            year=1,
            season=SimpleNamespace(value="spring"),
            format_time=lambda: "Day 1, 09:30",
        )
        state = SimpleNamespace(
            weather=SimpleNamespace(value="clear"),
            atmosphere="still",
            game_time=game_time,
        )

        payload = serialize_game_state(location, state)

        self.assertTrue(payload["initialized"])
        self.assertEqual(payload["location"]["id"], "square")
        self.assertEqual(payload["game_time"]["formatted"], "Day 1, 09:30")
        self.assertEqual(payload["weather"], "clear")
        self.assertEqual(payload["atmosphere"], "calm")

    def test_serialize_partial_game_state(self):
        game_time = SimpleNamespace(
            day=2,
            hour=6,
            minute=15,
            year=1,
            season=SimpleNamespace(value="spring"),
            format_time=lambda: "Day 2, 06:15",
        )
        state = SimpleNamespace(
            current_location_id="lost_tower",
            weather=SimpleNamespace(value="fog"),
            atmosphere="unstable",
            game_time=game_time,
        )

        payload = serialize_partial_game_state(
            session_id="s1",
            state=state,
            current_location_id="lost_tower",
            reason="World state is not fully restored yet",
        )

        self.assertFalse(payload["initialized"])
        self.assertEqual(payload["sessionId"], "s1")
        self.assertEqual(payload["reason"], "World state is not fully restored yet")
        self.assertEqual(payload["location"]["id"], "lost_tower")
        self.assertEqual(payload["location"]["name"], "Lost Tower")
        self.assertEqual(payload["weather"], "fog")

    def test_serialize_session_load_warning(self):
        payload = serialize_session_load_warning(
            session_id="s1",
            stage="summary",
            message="Failed to generate session summary; world state will still load.",
        )

        self.assertEqual(payload["sessionId"], "s1")
        self.assertEqual(payload["stage"], "summary")
        self.assertIn("world state", payload["message"])


if __name__ == "__main__":
    unittest.main()
