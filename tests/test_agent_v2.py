import sys
import unittest
from pathlib import Path
from types import SimpleNamespace


V2_ROOT = Path(__file__).resolve().parents[1]
if str(V2_ROOT) not in sys.path:
    sys.path.insert(0, str(V2_ROOT))

from app.agent.core import AgentContext, process_player_input
from app.services.intent import IntentClassification


class AgentWorld:
    async def get_current_location(self, session_id):
        return SimpleNamespace(
            id="town_square",
            name="Town Square",
            description="A bright square with routes outward.",
            connections=["library"],
        )

    async def get_location(self, session_id, location_id):
        if location_id == "library":
            return SimpleNamespace(
                id="library",
                name="Library",
                description="A quiet library.",
                connections=["town_square"],
            )
        return None


class AgentCharacters:
    def get_nearby_characters(self, location_id, session_id):
        return [SimpleNamespace(id="elder", name="Elder Orion")]


class AgentEntrypointTests(unittest.IsolatedAsyncioTestCase):
    async def test_process_player_input_uses_deterministic_action_path_without_live_agent(self):
        intent = IntentClassification(
            input_text="Look around",
            action_type="observe",
            intent="observation",
            confidence=95,
        )
        context = AgentContext(
            session_id="s1",
            player_id="p1",
            world_service=AgentWorld(),
            character_service=AgentCharacters(),
            memory_service=object(),
            director_service=None,
            intent=intent,
        )

        result = await process_player_input("Look around", context)

        self.assertIn("Town Square", result.response)
        self.assertIn("A bright square with routes outward.", result.response)
        self.assertIn("Library", result.response)
        self.assertIn("Elder Orion", result.response)
        self.assertEqual(result.thought, "Reasoning disabled")
        self.assertEqual(result.tools_used, ["game_action_observation"])
        self.assertEqual(result.tool_stats["success_rate"], 100)
        self.assertEqual(result.pipeline_events[1]["message"], "Director skipped for deterministic action")
        self.assertEqual(context.last_game_action_result["action"], "observation")
        self.assertEqual(context.current_action_plan["tool_call_sequence"][0]["tool_name"], "get_world_state")


if __name__ == "__main__":
    unittest.main()
