import sys
import unittest
from pathlib import Path
from types import SimpleNamespace


V2_ROOT = Path(__file__).resolve().parents[1]
if str(V2_ROOT) not in sys.path:
    sys.path.insert(0, str(V2_ROOT))

from app.services.simulation import SimulationResult
from app.services.turn_pipeline import TurnPipeline, TurnPipelinePolicy
from app.services.world_turn import WorldTurnUpdate


class TurnPipelinePolicyTests(unittest.IsolatedAsyncioTestCase):
    async def test_turn_pipeline_policy_controls_simulation_trigger(self):
        class Simulation:
            effect_applier = None

            def __init__(self):
                self.calls = []

            async def advance_due_ticks(self, **kwargs):
                self.calls.append(kwargs)
                return SimulationResult(
                    session_id=kwargs["session_id"],
                    trigger=kwargs["trigger"],
                )

        simulation = Simulation()
        pipeline = TurnPipeline(
            simulation_pipeline=simulation,
            policy=TurnPipelinePolicy(simulation_trigger="manual_policy"),
        )

        result = await pipeline._advance_due_simulation(
            context=SimpleNamespace(session_id="s1"),
            world_service=SimpleNamespace(),
            character_service=SimpleNamespace(),
        )

        self.assertEqual(simulation.calls[0]["trigger"], "manual_policy")
        self.assertEqual(result.trigger, "manual_policy")

    async def test_turn_pipeline_policy_controls_simulation_error_fallback(self):
        class FailingSimulation:
            effect_applier = None

            async def advance_due_ticks(self, **kwargs):
                raise RuntimeError("simulation failed")

        suppressed = TurnPipeline(
            simulation_pipeline=FailingSimulation(),
            policy=TurnPipelinePolicy(simulation_trigger="policy_turn"),
        )

        result = await suppressed._advance_due_simulation(
            context=SimpleNamespace(session_id="s1"),
            world_service=SimpleNamespace(),
            character_service=SimpleNamespace(),
        )

        self.assertEqual(result.session_id, "s1")
        self.assertEqual(result.trigger, "policy_turn")
        self.assertEqual(result.committed_effects, [])

        strict = TurnPipeline(
            simulation_pipeline=FailingSimulation(),
            policy=TurnPipelinePolicy(suppress_simulation_errors=False),
        )

        with self.assertRaises(RuntimeError):
            await strict._advance_due_simulation(
                context=SimpleNamespace(session_id="s1"),
                world_service=SimpleNamespace(),
                character_service=SimpleNamespace(),
            )

    async def test_turn_pipeline_policy_controls_world_turn_error_fallback(self):
        class FailingWorldTurn:
            async def analyze_turn(self, **kwargs):
                raise RuntimeError("world turn failed")

        suppressed = TurnPipeline(
            world_turn_service=FailingWorldTurn(),
            policy=TurnPipelinePolicy(),
        )

        update = await suppressed._analyze_world_turn(
            input_text="look",
            context=SimpleNamespace(session_id="s1"),
            game_action_result=None,
            world_service=SimpleNamespace(),
            character_service=SimpleNamespace(),
        )

        self.assertIsInstance(update, WorldTurnUpdate)
        self.assertEqual(update.state_effects, [])

        strict = TurnPipeline(
            world_turn_service=FailingWorldTurn(),
            policy=TurnPipelinePolicy(suppress_world_turn_errors=False),
        )

        with self.assertRaises(RuntimeError):
            await strict._analyze_world_turn(
                input_text="look",
                context=SimpleNamespace(session_id="s1"),
                game_action_result=None,
                world_service=SimpleNamespace(),
                character_service=SimpleNamespace(),
            )

    async def test_turn_pipeline_policy_controls_committed_effect_contract(self):
        class Simulation:
            effect_applier = None

            async def advance_due_ticks(self, **kwargs):
                return SimulationResult(
                    session_id=kwargs["session_id"],
                    trigger=kwargs["trigger"],
                    committed_effects=[{"type": "simulation_effect"}],
                )

        class WorldTurn:
            async def analyze_turn(self, **kwargs):
                return WorldTurnUpdate(state_effects=[{"type": "world_turn_effect"}])

        class Renderer:
            def render(self, **kwargs):
                return SimpleNamespace(response="rendered response")

        class EffectApplier:
            def __init__(self):
                self.apply_calls = []

            async def apply(self, **kwargs):
                self.apply_calls.append(kwargs)
                return list(kwargs["effects"])

        async def process_func(input_text, context):
            return SimpleNamespace(
                response="draft response",
                thought="hidden thought",
                game_action_result=None,
                tool_stats={"calls": 1},
                action_plan={"intent": "inspect"},
                director_intervention={
                    "kind": "world_event",
                    "body": "A bell rings.",
                },
            )

        effect_applier = EffectApplier()
        pipeline = TurnPipeline(
            effect_applier=effect_applier,
            reaction_renderer=Renderer(),
            world_turn_service=WorldTurn(),
            simulation_pipeline=Simulation(),
            policy=TurnPipelinePolicy(
                record_player_action_effect_type="player_record",
                player_action_player_id_key="player",
                player_action_input_text_key="command",
                player_action_intent_key="intent_payload",
                player_action_game_mode_plan_key="mode_payload",
                record_npc_response_effect_type="npc_record",
                npc_response_response_key="body",
                npc_response_thought_key="private",
                npc_response_mode_update_key="mode",
                npc_response_tool_stats_key="stats",
                npc_response_action_plan_key="plan",
                npc_response_game_action_result_key="result",
                record_action_world_effect_type="action_world",
                action_world_game_action_result_key="action_result",
                director_intervention_type_key="kind",
                director_intervention_event_type="world_event",
                director_intervention_content_key="body",
                record_world_change_effect_type="world_change",
                world_change_description_key="summary",
                world_change_source_key="origin",
                world_change_source="policy_director",
                world_change_payload_key="data",
                world_change_payload_kind_key="event_kind",
                world_change_payload_kind="policy_director_event",
                world_change_payload_intervention_key="director_payload",
            ),
        )
        context = SimpleNamespace(
            session_id="s1",
            player_id="hero",
            intent="inspect",
            game_mode_plan="guided",
            pending_state_effects=[{"type": "pending_effect"}],
        )

        result = await pipeline.run(
            input_text="look",
            context=context,
            world_service="world",
            character_service="characters",
            event_log_service="events",
            mode_update="mode-update",
            mode_update_effect={"type": "mode_effect"},
            process_func=process_func,
        )

        effects = effect_applier.apply_calls[0]["effects"]
        self.assertEqual(effects[0], {
            "type": "player_record",
            "player": "hero",
            "command": "look",
            "intent_payload": "inspect",
            "mode_payload": "guided",
        })
        self.assertEqual(effects[1], {"type": "mode_effect"})
        self.assertEqual(effects[2], {"type": "pending_effect"})
        self.assertEqual(effects[3], {"type": "world_turn_effect"})
        self.assertEqual(effects[4], {
            "type": "npc_record",
            "body": "rendered response",
            "private": "hidden thought",
            "mode": "mode-update",
            "stats": {"calls": 1},
            "plan": {"intent": "inspect"},
            "result": None,
        })
        self.assertEqual(effects[5], {
            "type": "action_world",
            "action_result": None,
        })
        self.assertEqual(effects[6], {
            "type": "world_change",
            "summary": "A bell rings.",
            "origin": "policy_director",
            "data": {
                "event_kind": "policy_director_event",
                "director_payload": {
                    "kind": "world_event",
                    "body": "A bell rings.",
                },
            },
        })
        self.assertEqual(result.committed_effects[0], {"type": "simulation_effect"})
        self.assertEqual(result.committed_effects[1:], effects)


if __name__ == "__main__":
    unittest.main()
