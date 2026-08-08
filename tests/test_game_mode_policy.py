import sys
import unittest
from pathlib import Path
from types import SimpleNamespace


V2_ROOT = Path(__file__).resolve().parents[1]
if str(V2_ROOT) not in sys.path:
    sys.path.insert(0, str(V2_ROOT))

try:
    from app.services.game_mode import GameModePolicy, GameModeService
    from app.services.intent import IntentClassification
except ModuleNotFoundError as exc:
    raise unittest.SkipTest(f"optional game mode dependency missing: {exc.name}") from exc


class GameModePolicyTests(unittest.TestCase):
    def test_mode_policy_controls_plan_thresholds_and_guidance(self):
        policy = GameModePolicy(
            free_story_adherence=0.22,
            free_intervention_threshold=0.88,
            free_pacing="roaming",
            free_guidance_lines=("允许玩家主导场景目标。",),
            script_dynamic_creation_min_confidence=95,
            script_guidance_lines=("严格维护当前章节目标。",),
        )
        service = GameModeService(mode_policy=policy)
        free_intent = IntentClassification(
            input_text="观察",
            action_type="action",
            intent="observation",
            confidence=90,
        )
        creation_intent = IntentClassification(
            input_text="创建角色",
            action_type="creation",
            intent="character_creation",
            confidence=90,
        )

        free_plan = service.plan_for("free", free_intent, {"story_outline": {}})
        script_plan = service.plan_for("script", creation_intent, {"story_outline": {}})

        self.assertEqual(free_plan.story_adherence, 0.22)
        self.assertEqual(free_plan.intervention_threshold, 0.88)
        self.assertEqual(free_plan.pacing, "roaming")
        self.assertEqual(free_plan.guidance_lines, ["允许玩家主导场景目标。"])
        self.assertFalse(script_plan.allow_dynamic_creation)
        self.assertIn("严格维护当前章节目标。", script_plan.guidance_lines)

    def test_mode_policy_controls_missing_outline_recovery_text(self):
        policy = GameModePolicy(
            guided_missing_outline_suggestions=("检查潮湿账本", "询问码头向导"),
            guided_missing_director_suffix="\n\n[港口线索] 先从码头眼前的线索开始。",
            guided_guidance_request_missing_outline_suffix="\n\n[港口指引] 先确认船名和失踪货物。",
            script_missing_director_suffix="\n\n[主线装配] 港口案件尚未成形，先保留现场因果。",
        )
        service = GameModeService(mode_policy=policy)
        intent = IntentClassification(
            input_text="我该做什么",
            action_type="query",
            intent="guidance_request",
            confidence=90,
        )

        guided_plan = service.plan_for("guided", intent, {})
        guided_without_director = service.apply_turn_result(
            guided_plan,
            intent,
            intent.input_text,
            "s1",
            director_service=None,
            db=None,
        )
        guided_with_director = service.apply_turn_result(
            guided_plan,
            intent,
            intent.input_text,
            "s1",
            director_service=type("Director", (), {"get_current_beats": lambda self, session_id: []})(),
            db=None,
        )
        script_plan = service.plan_for("script", intent, {})
        script_update = service.apply_turn_result(
            script_plan,
            intent,
            intent.input_text,
            "s1",
            director_service=None,
            db=None,
        )

        self.assertEqual(guided_without_director.suggestions, ["检查潮湿账本", "询问码头向导"])
        self.assertEqual(guided_without_director.response_suffix, "\n\n[港口线索] 先从码头眼前的线索开始。")
        self.assertEqual(guided_with_director.response_suffix, "\n\n[港口指引] 先确认船名和失踪货物。")
        self.assertEqual(script_update.response_suffix, "\n\n[主线装配] 港口案件尚未成形，先保留现场因果。")

    def test_mode_policy_controls_history_event_schema_and_creativity_scoring(self):
        class DB:
            def __init__(self):
                self.event_calls = []
                self.saved_events = []

            def get_session_events(self, session_id, limit):
                self.event_calls.append((session_id, limit))
                return [
                    SimpleNamespace(
                        event_type="player_action",
                        story_data={"intent": {"intent": "movement"}},
                    )
                ]

            def save_story_event(self, **kwargs):
                self.saved_events.append(kwargs)

        policy = GameModePolicy(
            condition_event_history_limit=7,
            fallback_world_event_type="world_delta",
            fallback_event_schema="schema.test",
            fallback_world_change_kind="world_shift",
            fallback_event_source_key="source_id",
            creativity_base_score=10,
            creativity_new_intent_bonus=20,
            creativity_creation_bonus=30,
            creativity_compound_bonus=5,
            creativity_detail_bonus=4,
            creativity_detail_word_threshold=3,
            creativity_detail_char_threshold=80,
            creativity_target_bonus=6,
            creativity_low_repetition_threshold=1,
            creativity_low_repetition_penalty=2,
            score_max=90,
        )
        service = GameModeService(mode_policy=policy)
        db = DB()
        intent = IntentClassification(
            input_text="create detailed ally",
            action_type="creation",
            intent="character_creation",
            confidence=95,
            target_character="Ally",
            is_compound_action=True,
        )

        satisfied = service._condition_satisfied(
            "visit_1",
            intent=IntentClassification(
                input_text="go",
                action_type="action",
                intent="movement",
                confidence=90,
            ),
            input_text="go",
            db=db,
            session_id="s1",
        )
        service._record_world_change(
            db=db,
            event_log_service=None,
            session_id="s1",
            description="Policy event",
            source="mode",
            payload={"reason": "policy"},
        )
        creativity = service._calculate_creativity_score(
            intent,
            "create detailed ally",
            recent_intents=["character_creation"],
        )

        self.assertTrue(satisfied)
        self.assertEqual(db.event_calls, [("s1", 7)])
        self.assertEqual(db.saved_events[0]["event_type"], "world_delta")
        self.assertEqual(db.saved_events[0]["story_data"]["schema"], "schema.test")
        self.assertEqual(db.saved_events[0]["story_data"]["kind"], "world_shift")
        self.assertEqual(db.saved_events[0]["story_data"]["source_id"], "mode")
        self.assertEqual(creativity, 53)

    def test_mode_policy_controls_free_turn_history_suggestions_and_metadata(self):
        class DB:
            def __init__(self):
                self.event_calls = []
                self.metadata_updates = []

            def get_session_events(self, session_id, limit):
                self.event_calls.append((session_id, limit))
                return [
                    SimpleNamespace(event_type="player_action", story_data={"intent": {"intent": "dialogue"}}),
                    SimpleNamespace(event_type="player_action", story_data={"intent": {"intent": "observation"}}),
                ]

            def update_session_metadata(self, session_id, updates):
                self.metadata_updates.append((session_id, updates))

        policy = GameModePolicy(
            free_turn_event_history_limit=3,
            free_mode_event_interval=99,
            free_suggestion_preview_limit=1,
            free_dynamic_recommendation_preview_limit=1,
            free_recent_intents_metadata_limit=1,
            free_expansion_suggestion_limit=1,
            free_movement_suggestions=("检查脚印", "标记路线"),
        )
        service = GameModeService(mode_policy=policy)
        db = DB()
        intent = IntentClassification(
            input_text="前往旧码头",
            action_type="movement",
            intent="movement",
            confidence=90,
            target_location="old_dock",
            metadata={"available_locations": [], "nearby_characters": []},
        )
        plan = service.plan_for("free", intent, {})

        update = service.apply_turn_result(
            plan,
            intent,
            intent.input_text,
            "s1",
            director_service=None,
            db=db,
        )

        self.assertEqual(db.event_calls, [("s1", 3)])
        self.assertEqual(update.suggestions, ["检查脚印", "标记路线"])
        self.assertEqual(update.dynamic_content_recommendations, ["扩展当前位置的出口或相邻区域"])
        self.assertIn("检查脚印", update.response_suffix)
        self.assertNotIn("标记路线", update.response_suffix)
        self.assertIn("扩展当前位置的出口或相邻区域", update.response_suffix)
        free_state = db.metadata_updates[0][1]["free_mode_state"]
        self.assertEqual(free_state["recent_intents"], ["observation"])

    def test_mode_policy_controls_free_turn_event_cadence_source_and_trigger(self):
        class DB:
            def __init__(self):
                self.saved_events = []
                self.metadata_updates = []

            def get_session_events(self, session_id, limit):
                return [
                    SimpleNamespace(event_type="player_action", story_data={"intent": {"intent": "dialogue"}}),
                    SimpleNamespace(event_type="player_action", story_data={"intent": {"intent": "observation"}}),
                ]

            def save_story_event(self, **kwargs):
                self.saved_events.append(kwargs)

            def update_session_metadata(self, session_id, updates):
                self.metadata_updates.append((session_id, updates))

        policy = GameModePolicy(
            free_mode_event_interval=2,
            free_world_change_source="ambient",
            free_world_change_trigger="policy_tick",
        )
        service = GameModeService(mode_policy=policy)
        db = DB()
        intent = IntentClassification(
            input_text="观察码头",
            action_type="observation",
            intent="observation",
            confidence=90,
        )
        plan = service.plan_for("free", intent, {})

        update = service.apply_turn_result(
            plan,
            intent,
            intent.input_text,
            "s1",
            director_service=None,
            db=db,
        )

        self.assertTrue(update.generated_event_descriptions)
        self.assertEqual(db.saved_events[0]["involved_character_ids"], ["ambient"])
        self.assertEqual(db.saved_events[0]["story_data"]["event_source"], "ambient")
        self.assertEqual(db.saved_events[0]["story_data"]["trigger"], "policy_tick")


if __name__ == "__main__":
    unittest.main()
