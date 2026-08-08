import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


V2_ROOT = Path(__file__).resolve().parents[1]
if str(V2_ROOT) not in sys.path:
    sys.path.insert(0, str(V2_ROOT))

from app.main import WorldEventPushPolicy, send_world_events_for_effects


class Manager:
    def __init__(self):
        self.sent_messages = []

    async def send_message(self, ws, message_type, payload):
        self.sent_messages.append((ws, message_type, payload))


class WorldEventPushPolicyTests(unittest.IsolatedAsyncioTestCase):
    async def test_policy_controls_world_event_push_contract(self):
        manager = Manager()
        policy = WorldEventPushPolicy(
            message_type="event",
            description_key="summary",
            payload_key="data",
            direct_effect_types=("direct_world_change",),
            advance_time_effect_type="clock_tick",
            recorded_event_key="event",
            recorded_events_key="events",
            effect_description_key="summary",
            effect_payload_key="data",
            time_event_payload_kind_key="event_kind",
            time_event_payload_kind="clock_event",
        )

        with patch("app.main.manager", manager):
            await send_world_events_for_effects(
                "ws-1",
                [
                    {
                        "type": "direct_world_change",
                        "event": {"description": "A gate opens."},
                        "data": {"source": "policy"},
                    },
                    {
                        "type": "clock_tick",
                        "events": [
                            SimpleNamespace(description="The bell rings."),
                        ],
                    },
                ],
                policy=policy,
            )

        self.assertEqual(manager.sent_messages, [
            ("ws-1", "event", {"summary": "A gate opens.", "data": {"source": "policy"}}),
            ("ws-1", "event", {"summary": "The bell rings.", "data": {"event_kind": "clock_event"}}),
        ])


if __name__ == "__main__":
    unittest.main()
