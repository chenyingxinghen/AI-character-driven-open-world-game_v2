import sys
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace


V2_ROOT = Path(__file__).resolve().parents[1]
if str(V2_ROOT) not in sys.path:
    sys.path.insert(0, str(V2_ROOT))

from app.services.event_log import EventLogPolicy, EventLogService


class EventLogPolicyTests(unittest.TestCase):
    def test_event_log_policy_controls_player_and_npc_envelopes(self):
        class WriteDB:
            def __init__(self):
                self.rows = []

            def save_story_event(self, **kwargs):
                self.rows.append(kwargs)
                return kwargs

        db = WriteDB()
        policy = EventLogPolicy(
            schema_version="game_event.test",
            schema_payload_key="schema_id",
            kind_payload_key="event_kind",
            player_action_event_type="player_turn",
            player_action_kind="player_input",
            player_id_payload_key="actor",
            intent_payload_key="intent_data",
            game_mode_plan_payload_key="mode_plan",
            npc_action_event_type="gm_turn",
            npc_response_kind="gm_reply",
            npc_response_source="gm",
            npc_thought_payload_key="private_note",
            npc_mode_update_payload_key="mode_delta",
            npc_tool_stats_payload_key="tool_usage",
            npc_action_plan_payload_key="planned_action",
            npc_game_action_result_payload_key="action_result",
            event_source_payload_key="source_id",
            recorded_at_payload_key="saved_at",
        )
        service = EventLogService(db, policy=policy)

        service.record_player_action("s1", "hero", "look around", {"intent": "look"}, {"mode": "free"})
        service.record_npc_response(
            "s1",
            "The square is quiet.",
            "policy thought",
            mode_update={"mode": "guided"},
            tool_stats={"calls": 1},
            action_plan={"intent": "look"},
            game_action_result={"action": "observation"},
        )

        player_row = db.rows[0]
        npc_row = db.rows[1]
        self.assertEqual(player_row["event_type"], "player_turn")
        self.assertEqual(player_row["involved_character_ids"], ["hero"])
        self.assertEqual(player_row["story_data"]["schema_id"], "game_event.test")
        self.assertEqual(player_row["story_data"]["event_kind"], "player_input")
        self.assertEqual(player_row["story_data"]["actor"], "hero")
        self.assertEqual(player_row["story_data"]["intent_data"], {"intent": "look"})
        self.assertEqual(player_row["story_data"]["mode_plan"], {"mode": "free"})
        self.assertEqual(player_row["story_data"]["source_id"], "hero")
        self.assertIn("saved_at", player_row["story_data"])
        self.assertNotIn("schema", player_row["story_data"])
        self.assertNotIn("kind", player_row["story_data"])
        self.assertNotIn("player_id", player_row["story_data"])
        self.assertNotIn("intent", player_row["story_data"])
        self.assertEqual(npc_row["event_type"], "gm_turn")
        self.assertEqual(npc_row["involved_character_ids"], ["gm"])
        self.assertEqual(npc_row["story_data"]["event_kind"], "gm_reply")
        self.assertEqual(npc_row["story_data"]["private_note"], "policy thought")
        self.assertEqual(npc_row["story_data"]["mode_delta"], {"mode": "guided"})
        self.assertEqual(npc_row["story_data"]["tool_usage"], {"calls": 1})
        self.assertEqual(npc_row["story_data"]["planned_action"], {"intent": "look"})
        self.assertEqual(npc_row["story_data"]["action_result"], {"action": "observation"})
        self.assertEqual(npc_row["story_data"]["source_id"], "gm")
        self.assertNotIn("thought", npc_row["story_data"])
        self.assertNotIn("mode_update", npc_row["story_data"])
        self.assertNotIn("tool_stats", npc_row["story_data"])
        self.assertNotIn("action_plan", npc_row["story_data"])
        self.assertNotIn("game_action_result", npc_row["story_data"])

    def test_event_log_policy_controls_world_and_action_effect_defaults(self):
        class WriteDB:
            def __init__(self):
                self.rows = []

            def save_story_event(self, **kwargs):
                self.rows.append(kwargs)
                return kwargs

        db = WriteDB()
        policy = EventLogPolicy(
            schema_version="game_event.test",
            world_event_type="world_delta",
            world_change_kind="world_shift",
            default_world_source="ambient",
            movement_action="travel",
            game_action_source="action_engine",
            game_action_world_change_kind="action_delta",
            game_action_world_change_template="Action {action} changed state.",
        )
        service = EventLogService(db, policy=policy)

        service.record_world_change("s1", "Clouds gather.")
        service.record_action_world_effect("s1", {
            "action": "travel",
            "metadata": {"success": True},
        })

        world_row = db.rows[0]
        action_row = db.rows[1]
        self.assertEqual(world_row["event_type"], "world_delta")
        self.assertEqual(world_row["description"], "Clouds gather.")
        self.assertEqual(world_row["involved_character_ids"], ["ambient"])
        self.assertEqual(world_row["story_data"]["schema"], "game_event.test")
        self.assertEqual(world_row["story_data"]["kind"], "world_shift")
        self.assertEqual(world_row["story_data"]["event_source"], "ambient")
        self.assertEqual(action_row["event_type"], "world_delta")
        self.assertEqual(action_row["description"], "Action travel changed state.")
        self.assertEqual(action_row["involved_character_ids"], ["action_engine"])
        self.assertEqual(action_row["story_data"]["kind"], "action_delta")
        self.assertEqual(action_row["story_data"]["action"], "travel")

    def test_event_log_policy_controls_action_result_contract(self):
        class WriteDB:
            def __init__(self):
                self.rows = []

            def save_story_event(self, **kwargs):
                self.rows.append(kwargs)
                return kwargs

        db = WriteDB()
        policy = EventLogPolicy(
            kind_payload_key="event_kind",
            movement_action="travel",
            character_creation_action="spawn_character",
            game_action_world_change_kind="action_delta",
            game_action_result_action_key="verb",
            game_action_result_metadata_key="facts",
            game_action_result_response_key="message",
            movement_success_metadata_key="ok",
            creation_created_metadata_key="made",
            game_action_world_change_action_payload_key="verb",
            game_action_world_change_result_payload_key="result",
        )
        service = EventLogService(db, policy=policy)

        service.record_action_world_effect("s1", {
            "verb": "travel",
            "message": "You cross the bridge.",
            "facts": {"ok": True, "target": "bridge"},
        })
        service.record_action_world_effect("s1", {
            "verb": "travel",
            "message": "Ignored movement.",
            "facts": {"success": True},
        })
        service.record_action_world_effect("s1", {
            "verb": "spawn_character",
            "message": "A guide arrives.",
            "facts": {"made": True},
        })

        self.assertEqual(len(db.rows), 2)
        movement_row = db.rows[0]
        creation_row = db.rows[1]
        self.assertEqual(movement_row["description"], "You cross the bridge.")
        self.assertEqual(movement_row["story_data"]["event_kind"], "action_delta")
        self.assertEqual(movement_row["story_data"]["verb"], "travel")
        self.assertEqual(movement_row["story_data"]["result"]["facts"]["target"], "bridge")
        self.assertNotIn("kind", movement_row["story_data"])
        self.assertNotIn("action", movement_row["story_data"])
        self.assertNotIn("game_action_result", movement_row["story_data"])
        self.assertEqual(creation_row["story_data"]["verb"], "spawn_character")

    def test_event_log_policy_controls_default_query_limits(self):
        class LimitDB:
            def __init__(self):
                self.limits = []

            def get_session_events(self, session_id, limit=100):
                self.limits.append(limit)
                return []

        db = LimitDB()
        service = EventLogService(
            db,
            policy=EventLogPolicy(
                default_replay_timeline_limit=7,
                default_conversation_history_limit=8,
                default_replay_turn_limit=9,
            ),
        )

        service.get_replay_timeline("s1")
        service.get_conversation_history("s1")
        service.get_replay_turns("s1")
        service.get_replay_timeline("s1", limit=3)

        self.assertEqual(db.limits, [7, 8, 9, 3])

    def test_replay_timeline_reads_configured_event_source_key(self):
        class EventRow:
            id = "e1"
            session_id = "s1"
            event_type = "world_delta"
            description = "A policy event."
            location_id = None
            story_data = {"source_id": "ambient_policy", "kind": "world_shift"}
            involved_character_ids = ["fallback"]
            created_at = datetime(2026, 1, 1)

        class ReadDB:
            def get_session_events(self, session_id, limit=100):
                return [EventRow()]

        service = EventLogService(
            ReadDB(),
            policy=EventLogPolicy(
                world_event_type="world_delta",
                event_source_payload_key="source_id",
            ),
        )

        timeline = service.get_replay_timeline("s1")

        self.assertEqual(timeline[0].source, "ambient_policy")

    def test_replay_turns_read_configured_payload_keys(self):
        class ReadWriteDB:
            def __init__(self):
                self.rows = []

            def save_story_event(self, **kwargs):
                created_at = datetime(2026, 1, 1, 12, len(self.rows))
                row = SimpleNamespace(
                    id=f"e{len(self.rows) + 1}",
                    session_id=kwargs["session_id"],
                    event_type=kwargs["event_type"],
                    description=kwargs["description"],
                    location_id=None,
                    story_data=kwargs["story_data"],
                    involved_character_ids=kwargs["involved_character_ids"],
                    created_at=created_at,
                )
                self.rows.append(row)
                return row

            def get_session_events(self, session_id, limit=100):
                return list(reversed(self.rows[-limit:]))

        db = ReadWriteDB()
        service = EventLogService(
            db,
            policy=EventLogPolicy(
                player_action_event_type="player_turn",
                npc_action_event_type="gm_turn",
                intent_payload_key="intent_data",
                game_mode_plan_payload_key="mode_plan",
                npc_mode_update_payload_key="mode_delta",
                npc_action_plan_payload_key="planned_action",
                npc_game_action_result_payload_key="action_result",
            ),
        )

        service.record_player_action("s1", "hero", "look", {"intent": "observation"}, {"mode": "free"})
        service.record_npc_response(
            "s1",
            "You see the square.",
            "hidden",
            mode_update={"mode": "guided"},
            action_plan={"intent": "observation"},
            game_action_result={"action": "observation", "handled": True},
        )

        turns = service.get_replay_turns("s1")

        self.assertEqual(len(turns), 1)
        self.assertEqual(turns[0].intent, {"intent": "observation"})
        self.assertEqual(turns[0].game_mode_plan, {"mode": "free"})
        self.assertEqual(turns[0].mode_update, {"mode": "guided"})
        self.assertEqual(turns[0].action_plan, {"intent": "observation"})
        self.assertEqual(turns[0].game_action_result, {"action": "observation", "handled": True})


if __name__ == "__main__":
    unittest.main()
