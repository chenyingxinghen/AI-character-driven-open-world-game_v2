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
from app.core.websocket_payloads import WebSocketPayloadPolicy


def recap(title="Opening", summary="The tower bell rang."):
    return SimpleNamespace(
        id=f"recap-{title}",
        session_id="s1",
        title=title,
        summary=summary,
        key_events=[],
        character_developments=[],
        start_time=datetime(2026, 1, 1, 9, 0, 0),
        end_time=datetime(2026, 1, 1, 10, 0, 0),
        created_at=datetime(2026, 1, 1, 10, 5, 0),
    )


class Manager:
    def __init__(self):
        self.sent_messages = []

    async def send_message(self, ws, message_type, payload):
        self.sent_messages.append((ws, message_type, payload))


class EventLog:
    def __init__(self):
        self.world_changes = []

    def record_world_change(self, **kwargs):
        self.world_changes.append(kwargs)


class CharacterResponsePushPolicyTests(unittest.IsolatedAsyncioTestCase):
    async def test_policy_controls_initial_recap_character_response(self):
        manager = Manager()

        class RecapService:
            async def get_recent_recaps(self, session_id, limit):
                return []

            async def generate_session_summary(self, session_id):
                return None

            async def generate_recap(self, session_id, title, time_range_hours):
                return recap(summary="A silver signal appeared.")

        response_policy = main.CharacterResponsePushPolicy(
            message_type="response",
            response_type="system_note",
            system_character_id="system-x",
            system_character_name="System X",
            initial_recap_template="Previously: {summary}",
            websocket_payload_policy=WebSocketPayloadPolicy(
                agent_character_id_key="id",
                agent_character_name_key="name",
                agent_content_key="body",
                agent_response_type_key="kind",
            ),
        )

        with patch.object(main, "manager", manager), patch(
            "app.main.get_recap_service",
            return_value=RecapService(),
        ):
            await main.send_loaded_session_recaps_and_summary(
                "ws-1",
                "s1",
                character_response_policy=response_policy,
            )

        self.assertEqual(manager.sent_messages[-1][1], "response")
        self.assertEqual(manager.sent_messages[-1][2], {
            "id": "system-x",
            "name": "System X",
            "body": "Previously: A silver signal appeared.",
            "kind": "system_note",
        })

    async def test_policy_controls_generated_recap_character_response(self):
        manager = Manager()

        class RecapService:
            async def get_recent_recaps(self, session_id, limit):
                return [recap(title="Existing", summary="Earlier events.")]

            async def generate_session_summary(self, session_id):
                return None

            async def should_generate_recap(self, session_id, min_events, min_time_hours):
                return True

            async def auto_generate_contextual_recap(self, session_id):
                return recap(title="New Lead", summary="The lens opened.")

        response_policy = main.CharacterResponsePushPolicy(
            message_type="response",
            response_type="recap_note",
            generated_recap_template="New recap {title}: {summary}",
            websocket_payload_policy=WebSocketPayloadPolicy(
                agent_content_key="body",
                agent_response_type_key="kind",
            ),
        )

        with patch.object(main, "manager", manager), patch(
            "app.main.get_recap_service",
            return_value=RecapService(),
        ):
            await main.send_loaded_session_recaps_and_summary(
                "ws-1",
                "s1",
                character_response_policy=response_policy,
            )

        self.assertEqual(manager.sent_messages[-1][1], "response")
        self.assertEqual(manager.sent_messages[-1][2]["body"], "New recap New Lead: The lens opened.")
        self.assertEqual(manager.sent_messages[-1][2]["kind"], "recap_note")

    async def test_policy_controls_initial_narration_response_and_world_event(self):
        manager = Manager()
        event_log = EventLog()
        response_policy = main.CharacterResponsePushPolicy(
            message_type="response",
            response_type="scene_note",
            narrator_character_id="narrator-x",
            narrator_character_name="Narrator X",
            initial_scene_content_template="{narration} // {player_guidance}",
            initial_scene_event_payload_kind_key="event_kind",
            initial_scene_event_payload_kind="opening_scene",
            websocket_payload_policy=WebSocketPayloadPolicy(
                agent_character_id_key="id",
                agent_character_name_key="name",
                agent_content_key="body",
                agent_response_type_key="kind",
            ),
        )

        with patch.object(main, "manager", manager):
            await main.persist_and_send_initial_narration(
                "ws-1",
                "s1",
                event_log,
                SimpleNamespace(narration="The fog lifts.", player_guidance="Choose a path."),
                policy=response_policy,
            )

        self.assertEqual(event_log.world_changes, [{
            "session_id": "s1",
            "description": "The fog lifts. // Choose a path.",
            "source": "narrator-x",
            "payload": {"event_kind": "opening_scene"},
        }])
        self.assertEqual(manager.sent_messages, [(
            "ws-1",
            "response",
            {
                "id": "narrator-x",
                "name": "Narrator X",
                "body": "The fog lifts. // Choose a path.",
                "kind": "scene_note",
            },
        )])


if __name__ == "__main__":
    unittest.main()
