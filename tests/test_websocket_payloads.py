import sys
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace


V2_ROOT = Path(__file__).resolve().parents[1]
if str(V2_ROOT) not in sys.path:
    sys.path.insert(0, str(V2_ROOT))

from app.core.websocket_payloads import (
    serialize_agent_response,
    serialize_game_state,
    serialize_partial_game_state,
    serialize_recap_list,
    serialize_scene_characters,
    serialize_scene_state,
    serialize_session_recap,
    serialize_session_load_warning,
    serialize_session_summary,
    WebSocketPayloadPolicy,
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

    def test_serialize_scene_state_uses_payload_policy_keys(self):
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

        payload = serialize_scene_state(
            location,
            state,
            policy=WebSocketPayloadPolicy(
                scene_id_key="scene_id",
                scene_title_key="heading",
                scene_description_key="body",
                scene_region_key="area",
                scene_connections_key="exits",
                scene_weather_key="sky",
                scene_atmosphere_key="mood",
                game_time_key="clock",
                game_time_formatted_key="label",
            ),
        )

        self.assertEqual(payload["scene_id"], "square")
        self.assertEqual(payload["heading"], "Town Square")
        self.assertEqual(payload["body"], "A calm plaza.")
        self.assertEqual(payload["area"], "town")
        self.assertEqual(payload["exits"], ["market"])
        self.assertEqual(payload["sky"], "clear")
        self.assertEqual(payload["mood"], "calm")
        self.assertEqual(payload["clock"]["label"], "Day 1, 09:30")
        self.assertEqual(payload["characters"], [])

    def test_serialize_scene_characters_includes_emotion_and_last_action(self):
        characters = [
            SimpleNamespace(id="c1", name="Mira", description="A quiet herbalist."),
            SimpleNamespace(id="c2", name="Talon", description="A restless guard."),
        ]
        states = {
            "c1": SimpleNamespace(
                emotional_state=SimpleNamespace(get_dominant_emotion=lambda: "sadness"),
                last_action="整理草药架",
            ),
            # c2 intentionally has no state to prove the roster degrades gracefully.
        }

        roster = serialize_scene_characters(characters, states)

        self.assertEqual(len(roster), 2)
        self.assertEqual(roster[0]["id"], "c1")
        self.assertEqual(roster[0]["name"], "Mira")
        self.assertEqual(roster[0]["dominant_emotion"], "sadness")
        self.assertEqual(roster[0]["last_action"], "整理草药架")
        self.assertEqual(roster[1]["name"], "Talon")
        self.assertIsNone(roster[1]["dominant_emotion"])
        self.assertIsNone(roster[1]["last_action"])

    def test_serialize_scene_characters_respects_policy_keys(self):
        characters = [SimpleNamespace(id="c1", name="Mira", description="A quiet herbalist.")]
        states = {
            "c1": SimpleNamespace(
                emotional_state=SimpleNamespace(get_dominant_emotion=lambda: "anger"),
                last_action="摔门而去",
            )
        }

        roster = serialize_scene_characters(
            characters,
            states,
            policy=WebSocketPayloadPolicy(
                scene_character_id_key="cid",
                scene_character_name_key="label",
                scene_character_description_key="bio",
                scene_character_emotion_key="mood",
                scene_character_last_action_key="doing",
            ),
        )

        self.assertEqual(roster[0]["cid"], "c1")
        self.assertEqual(roster[0]["label"], "Mira")
        self.assertEqual(roster[0]["bio"], "A quiet herbalist.")
        self.assertEqual(roster[0]["mood"], "anger")
        self.assertEqual(roster[0]["doing"], "摔门而去")

    def test_serialize_scene_state_embeds_supplied_roster(self):
        location = SimpleNamespace(
            id="square",
            name="Town Square",
            description="A calm plaza.",
            region="town",
            connections=["market"],
            atmosphere="calm",
        )
        state = SimpleNamespace(
            weather=SimpleNamespace(value="clear"),
            atmosphere="still",
            game_time=SimpleNamespace(
                day=1, hour=9, minute=30, year=1,
                season=SimpleNamespace(value="spring"),
                format_time=lambda: "Day 1, 09:30",
            ),
        )

        payload = serialize_scene_state(
            location,
            state,
            characters=[{"id": "c1", "name": "Mira"}],
        )

        self.assertEqual(payload["characters"], [{"id": "c1", "name": "Mira"}])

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

    def test_serialize_partial_game_state_uses_payload_policy_defaults(self):
        game_time = SimpleNamespace(
            day=2,
            hour=6,
            minute=15,
            year=1,
            season=SimpleNamespace(value="spring"),
            format_time=lambda: "Day 2, 06:15",
        )
        state = SimpleNamespace(
            weather=SimpleNamespace(value="fog"),
            game_time=game_time,
        )

        payload = serialize_partial_game_state(
            session_id="s1",
            state=state,
            policy=WebSocketPayloadPolicy(
                session_id_key="sid",
                unknown_location_id="lost",
                unknown_location_name="Lost Place",
                partial_state_reason="Policy reason",
                partial_state_description="Policy description",
                partial_state_region="policy-region",
                partial_state_connections=("fallback_exit",),
                partial_state_atmosphere="policy-atmosphere",
            ),
        )

        self.assertEqual(payload["sid"], "s1")
        self.assertEqual(payload["reason"], "Policy reason")
        self.assertEqual(payload["location"]["id"], "lost")
        self.assertEqual(payload["location"]["name"], "Lost Place")
        self.assertEqual(payload["location"]["description"], "Policy description")
        self.assertEqual(payload["location"]["region"], "policy-region")
        self.assertEqual(payload["location"]["connections"], ["fallback_exit"])
        self.assertEqual(payload["atmosphere"], "policy-atmosphere")

    def test_serialize_partial_game_state_uses_policy_location_separator(self):
        game_time = SimpleNamespace(
            day=2,
            hour=6,
            minute=15,
            year=1,
            season=SimpleNamespace(value="spring"),
            format_time=lambda: "Day 2, 06:15",
        )
        state = SimpleNamespace(
            current_location_id="north-gate",
            weather=SimpleNamespace(value="fog"),
            atmosphere="unstable",
            game_time=game_time,
        )

        payload = serialize_partial_game_state(
            session_id="s1",
            state=state,
            policy=WebSocketPayloadPolicy(location_id_separator="-"),
        )

        self.assertEqual(payload["location"]["name"], "North Gate")

    def test_serialize_agent_response_includes_structured_gameplay_metadata(self):
        result = SimpleNamespace(
            response="你观察四周。",
            game_action_result={
                "action": "observation",
                "followup_actions": [
                    {"type": "suggest_movement", "target_location_id": "market"},
                ],
            },
            action_plan={"intent": "observation"},
            tool_stats={"total_executions": 1},
            director_intervention={"content": "钟声响起。"},
        )

        payload = serialize_agent_response(result)

        self.assertEqual(payload["content"], "你观察四周。")
        self.assertEqual(payload["game_action_result"]["action"], "observation")
        self.assertEqual(payload["followup_actions"][0]["target_location_id"], "market")
        self.assertEqual(payload["action_plan"]["intent"], "observation")
        self.assertEqual(payload["tool_stats"]["total_executions"], 1)
        self.assertEqual(payload["director_intervention"]["content"], "钟声响起。")

    def test_serialize_agent_response_uses_payload_policy_keys_and_attrs(self):
        result = SimpleNamespace(
            text="Policy response",
            action_result={
                "action": "observe",
                "nextActions": [
                    {"type": "inspect"},
                ],
            },
            plan={"intent": "policy"},
            stats={"calls": 2},
            intervention={"content": "policy beat"},
        )

        payload = serialize_agent_response(
            result,
            character_id="gm",
            character_name="Guide",
            policy=WebSocketPayloadPolicy(
                agent_response_attr="text",
                agent_game_action_result_attr="action_result",
                agent_action_plan_attr="plan",
                agent_tool_stats_attr="stats",
                agent_director_intervention_attr="intervention",
                agent_character_id_key="character_id",
                agent_character_name_key="character_name",
                agent_content_key="body",
                agent_response_type_key="response_type",
                agent_game_action_result_key="result",
                agent_followup_actions_key="nextActions",
                agent_action_plan_key="plan_payload",
                agent_tool_stats_key="stats_payload",
                agent_director_intervention_key="director_payload",
                default_agent_response_type="policy_narration",
            ),
        )

        self.assertEqual(payload["character_id"], "gm")
        self.assertEqual(payload["character_name"], "Guide")
        self.assertEqual(payload["body"], "Policy response")
        self.assertEqual(payload["response_type"], "policy_narration")
        self.assertEqual(payload["result"]["action"], "observe")
        self.assertEqual(payload["nextActions"], [{"type": "inspect"}])
        self.assertEqual(payload["plan_payload"], {"intent": "policy"})
        self.assertEqual(payload["stats_payload"], {"calls": 2})
        self.assertEqual(payload["director_payload"], {"content": "policy beat"})

    def test_serialize_session_load_warning(self):
        payload = serialize_session_load_warning(
            session_id="s1",
            stage="summary",
            message="Failed to generate session summary; world state will still load.",
        )

        self.assertEqual(payload["sessionId"], "s1")
        self.assertEqual(payload["stage"], "summary")
        self.assertIn("world state", payload["message"])

    def test_serialize_session_load_warning_uses_payload_policy_keys(self):
        payload = serialize_session_load_warning(
            session_id="s1",
            stage="summary",
            message="warning",
            policy=WebSocketPayloadPolicy(
                session_id_key="session_id",
                warning_stage_key="phase",
                warning_message_key="detail",
            ),
        )

        self.assertEqual(payload, {
            "session_id": "s1",
            "phase": "summary",
            "detail": "warning",
        })


if __name__ == "__main__":
    unittest.main()
