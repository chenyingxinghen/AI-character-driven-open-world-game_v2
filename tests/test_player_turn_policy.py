import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch


V2_ROOT = Path(__file__).resolve().parents[1]
if str(V2_ROOT) not in sys.path:
    sys.path.insert(0, str(V2_ROOT))

from app.core.request_context import RequestContextPolicy
from app.core.websocket_payloads import WebSocketPayloadPolicy
from app import main


class PlayerTurnPolicyTests(unittest.IsolatedAsyncioTestCase):
    async def test_policy_controls_intent_pipeline_messages(self):
        pipeline_updates = []

        async def send_pipeline_update(*args):
            pipeline_updates.append(args)

        class IntentService:
            async def classify(self, **kwargs):
                return SimpleNamespace(input_text=kwargs["input_text"], intent="observation", confidence=77)

            async def resolve_menu_selection(self, intent, **_kwargs):
                return intent

        class GameModeService:
            def plan_for(self, **_kwargs):
                return SimpleNamespace(mode="policy-mode")

        policy = main.PlayerTurnPolicy(
            intent_pipeline_stage="phase",
            pipeline_processing_status="busy",
            pipeline_completed_status="done",
            intent_analyzing_message="Policy analyzing",
            intent_classified_message_template="classified {intent}/{confidence}/{mode}",
        )

        with patch("app.main.send_pipeline_update", new=send_pipeline_update), patch(
            "app.main.get_intent_service",
            return_value=IntentService(),
        ), patch("app.main.get_game_mode_service", return_value=GameModeService()):
            intent, _mode_service, mode_plan = await main.classify_player_intent_and_mode(
                ws="ws-1",
                input_text="observe",
                session_id="s1",
                player_id="p1",
                game_session=SimpleNamespace(game_mode="guided", session_metadata={}),
                world_service=object(),
                character_service=object(),
                policy=policy,
            )

        self.assertEqual(intent.intent, "observation")
        self.assertEqual(mode_plan.mode, "policy-mode")
        self.assertEqual(pipeline_updates, [
            ("ws-1", "phase", "busy", "Policy analyzing"),
            ("ws-1", "phase", "done", "classified observation/77/policy-mode"),
        ])

    async def test_policy_controls_player_input_key_and_mode_update_effect_type(self):
        classify_calls = []
        agent_calls = []

        class DB:
            def get_game_session(self, session_id):
                return SimpleNamespace(game_mode="free", session_metadata={})

        class GameModeService:
            def __init__(self):
                self.apply_calls = []

            def apply_turn_result(self, **kwargs):
                self.apply_calls.append(kwargs)
                return "mode-update"

        class TurnPipeline:
            def __init__(self):
                self.run_kwargs = None

            async def run(self, **kwargs):
                self.run_kwargs = kwargs

        async def classify_player_intent_and_mode(*args, **kwargs):
            classify_calls.append((args, kwargs))
            return (
                SimpleNamespace(input_text="resolved look", intent="observation", confidence=90),
                game_mode_service,
                SimpleNamespace(mode="free"),
            )

        async def run_player_turn_agent(*args, **kwargs):
            agent_calls.append((args, kwargs))
            return "agent-context"

        game_mode_service = GameModeService()
        turn_pipeline = TurnPipeline()
        policy = main.PlayerTurnPolicy(
            request_context_policy=RequestContextPolicy(
                session_id_keys=("sid",),
                player_id_key="pid",
            ),
            input_payload_key="command",
            mode_update_effect_type="policy_mode_update",
            mode_update_effect_game_mode_service_key="mode_service",
            mode_update_effect_plan_key="mode_plan",
            mode_update_effect_intent_key="turn_intent",
            mode_update_effect_input_text_key="resolved_input",
            mode_update_effect_director_service_key="director",
            mode_update_effect_db_key="database",
        )

        with patch("app.main.classify_player_intent_and_mode", new=classify_player_intent_and_mode), patch(
            "app.main.run_player_turn_agent",
            new=run_player_turn_agent,
        ):
            completed = await main.handle_player_input_turn(
                ws="ws-1",
                payload={"sid": "s1", "pid": "hero", "command": "look"},
                db=DB(),
                world_service="world",
                character_service=SimpleNamespace(memory_service="memory"),
                game_action_service="actions",
                event_log_service="events",
                turn_pipeline=turn_pipeline,
                policy=policy,
            )

        self.assertTrue(completed)
        self.assertEqual(classify_calls[0][0][1], "look")
        self.assertEqual(classify_calls[0][0][2:4], ("s1", "hero"))
        self.assertIs(classify_calls[0][1]["policy"], policy)
        self.assertEqual(agent_calls[0][0][0], "resolved look")
        self.assertEqual(game_mode_service.apply_calls[0]["input_text"], "resolved look")
        self.assertEqual(turn_pipeline.run_kwargs["input_text"], "resolved look")
        mode_effect = turn_pipeline.run_kwargs["mode_update_effect"]
        self.assertEqual(mode_effect["type"], "policy_mode_update")
        self.assertIs(mode_effect["mode_service"], game_mode_service)
        self.assertEqual(mode_effect["mode_plan"].mode, "free")
        self.assertEqual(mode_effect["turn_intent"].input_text, "resolved look")
        self.assertEqual(mode_effect["resolved_input"], "resolved look")
        self.assertIs(mode_effect["director"], main._director_service)
        self.assertIsInstance(mode_effect["database"], DB)
        self.assertNotIn("game_mode_service", mode_effect)
        self.assertNotIn("input_text", mode_effect)

    async def test_policy_controls_missing_session_error_contract(self):
        sent_messages = []

        class Manager:
            async def send_message(self, ws, message_type, payload):
                sent_messages.append((ws, message_type, payload))

        class DB:
            def get_game_session(self, session_id):
                return None

        policy = main.PlayerTurnPolicy(
            request_context_policy=RequestContextPolicy(session_id_keys=("sid",)),
            websocket_payload_policy=WebSocketPayloadPolicy(session_id_key="sid"),
            session_not_found_message="Policy turn session missing",
        )

        with patch.object(main, "manager", Manager()):
            result = await main.resolve_player_turn_context(
                ws="ws-1",
                payload={"sid": "missing-session"},
                db=DB(),
                policy=policy,
            )

        self.assertIsNone(result)
        self.assertEqual(sent_messages, [(
            "ws-1",
            "error",
            {
                "message": "Policy turn session missing",
                "sid": "missing-session",
            },
        )])

    async def test_policy_controls_post_commit_pipeline_defaults_and_agent_payload(self):
        sent_messages = []
        pipeline_updates = []

        class Manager:
            async def send_message(self, ws, message_type, payload):
                sent_messages.append((ws, message_type, payload))

        async def send_pipeline_update(*args):
            pipeline_updates.append(args)

        turn_policy = main.PlayerTurnPolicy(
            default_result_pipeline_stage="policy_domain",
            default_result_pipeline_status="done",
            default_result_pipeline_message="no event message",
            character_response_message_type="agent_payload",
            websocket_payload_policy=WebSocketPayloadPolicy(
                agent_response_attr="text",
                agent_content_key="body",
                agent_response_type_key="kind",
                default_agent_response_type="policy_narration",
            ),
        )
        callbacks = main.build_post_commit_callbacks(
            ws="ws-1",
            session_id="s1",
            world_service=object(),
            turn_policy=turn_policy,
        )
        turn_result = SimpleNamespace(
            agent_result=SimpleNamespace(
                pipeline_events=[{}],
                text="Policy response",
                response="fallback response",
                game_action_result=None,
            ),
            committed_effects=[],
        )

        with patch.object(main, "manager", Manager()), patch(
            "app.main.send_pipeline_update",
            new=send_pipeline_update,
        ), patch("app.main.send_world_events_for_effects", new=AsyncMock()):
            await callbacks[2](turn_result)

        self.assertEqual(pipeline_updates, [
            ("ws-1", "policy_domain", "done", "no event message"),
        ])
        self.assertEqual(sent_messages[0][1], "agent_payload")
        self.assertEqual(sent_messages[0][2]["body"], "Policy response")
        self.assertEqual(sent_messages[0][2]["kind"], "policy_narration")


if __name__ == "__main__":
    unittest.main()
