import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


V2_ROOT = Path(__file__).resolve().parents[1]
if str(V2_ROOT) not in sys.path:
    sys.path.insert(0, str(V2_ROOT))

from app.core.websocket_payloads import WebSocketPayloadPolicy
from app.main import StatePushPolicy, send_game_state_update, send_scene_state


def _game_time():
    return SimpleNamespace(
        day=1,
        hour=9,
        minute=30,
        year=1,
        season=SimpleNamespace(value="spring"),
        format_time=lambda: "Day 1, 09:30",
    )


class Manager:
    def __init__(self):
        self.sent_messages = []

    async def send_message(self, ws, message_type, payload):
        self.sent_messages.append((ws, message_type, payload))


class World:
    def __init__(self, location):
        self.location = location

    async def get_current_location(self, session_id):
        return self.location

    def get_world_state_snapshot(self, session_id):
        return SimpleNamespace(
            current_location_id="fallback_location",
            weather=SimpleNamespace(value="clear"),
            atmosphere="still",
            game_time=_game_time(),
        )


class StatePushPolicyTests(unittest.IsolatedAsyncioTestCase):
    async def test_policy_controls_scene_state_message_and_payload(self):
        manager = Manager()
        location = SimpleNamespace(
            id="square",
            name="Town Square",
            description="A calm plaza.",
            region="town",
            connections=["market"],
            atmosphere="calm",
        )

        with patch("app.main.manager", manager):
            sent = await send_scene_state(
                "ws-1",
                "s1",
                World(location),
                policy=StatePushPolicy(
                    scene_update_message_type="scene",
                    websocket_payload_policy=WebSocketPayloadPolicy(
                        scene_id_key="scene_id",
                        scene_title_key="heading",
                        game_time_key="clock",
                        game_time_formatted_key="label",
                    ),
                ),
            )

        self.assertTrue(sent)
        self.assertEqual(manager.sent_messages[0][1], "scene")
        self.assertEqual(manager.sent_messages[0][2]["scene_id"], "square")
        self.assertEqual(manager.sent_messages[0][2]["heading"], "Town Square")
        self.assertEqual(manager.sent_messages[0][2]["clock"]["label"], "Day 1, 09:30")

    async def test_policy_controls_game_state_message_and_partial_payload(self):
        manager = Manager()

        with patch("app.main.manager", manager):
            sent = await send_game_state_update(
                "ws-1",
                "s1",
                World(location=None),
                policy=StatePushPolicy(
                    game_state_update_message_type="state",
                    websocket_payload_policy=WebSocketPayloadPolicy(
                        session_id_key="sid",
                        unknown_location_id="lost",
                        unknown_location_name="Lost Place",
                    ),
                ),
            )

        self.assertFalse(sent)
        self.assertEqual(manager.sent_messages[0][1], "state")
        self.assertEqual(manager.sent_messages[0][2]["sid"], "s1")
        self.assertEqual(manager.sent_messages[0][2]["location"]["id"], "fallback_location")


if __name__ == "__main__":
    unittest.main()
