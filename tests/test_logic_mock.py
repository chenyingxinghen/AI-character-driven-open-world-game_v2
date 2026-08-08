import sys
import unittest
from pathlib import Path
from types import SimpleNamespace


V2_ROOT = Path(__file__).resolve().parents[1]
if str(V2_ROOT) not in sys.path:
    sys.path.insert(0, str(V2_ROOT))

from app.services.game_action import GameActionService
from app.services.intent import IntentClassification


class InMemoryWorld:
    def __init__(self):
        self.locations = {
            "town_square": SimpleNamespace(
                id="town_square",
                name="Town Square",
                description="A central plaza.",
                connections=["library"],
            ),
            "library": SimpleNamespace(
                id="library",
                name="Library",
                description="A quiet library.",
                connections=["town_square"],
            ),
        }

    async def get_current_location(self, session_id):
        return self.locations["town_square"]

    async def get_location(self, session_id, location_id):
        return self.locations.get(location_id)


class DeterministicLogicTests(unittest.IsolatedAsyncioTestCase):
    async def test_movement_logic_runs_without_mock_agent_or_live_model(self):
        service = GameActionService()
        intent = IntentClassification(
            input_text="Go to the library",
            action_type="move",
            intent="movement",
            confidence=95,
            target_location="library",
        )

        result = await service.execute(
            intent=intent,
            session_id="s1",
            player_id="p1",
            world_service=InMemoryWorld(),
            character_service=object(),
            memory_service=object(),
        )

        self.assertTrue(result.handled)
        self.assertEqual(result.action, "movement")
        self.assertEqual(result.metadata["target_location"], "library")
        self.assertTrue(result.metadata["success"])
        self.assertEqual(result.state_effects[0]["type"], "move_player")
        self.assertEqual(result.state_effects[0]["target_location_id"], "library")


if __name__ == "__main__":
    unittest.main()
