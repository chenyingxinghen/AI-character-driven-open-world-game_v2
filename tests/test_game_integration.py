import sys
import unittest
from pathlib import Path
from types import SimpleNamespace


V2_ROOT = Path(__file__).resolve().parents[1]
if str(V2_ROOT) not in sys.path:
    sys.path.insert(0, str(V2_ROOT))

from app.services.game_action import GameActionService
from app.services.intent import IntentClassification


class SceneWorld:
    def __init__(self):
        self.locations = {
            "town_square": SimpleNamespace(
                id="town_square",
                name="Town Square",
                description="A lively square.",
                connections=["market", "library"],
            ),
            "market": SimpleNamespace(
                id="market",
                name="Market",
                description="Crowded stalls line the road.",
                connections=["town_square"],
            ),
            "library": SimpleNamespace(
                id="library",
                name="Library",
                description="Shelves climb toward a painted ceiling.",
                connections=["town_square"],
            ),
        }

    async def get_current_location(self, session_id):
        return self.locations["town_square"]

    async def get_location(self, session_id, location_id):
        return self.locations.get(location_id)


class SceneCharacters:
    def get_nearby_characters(self, location_id, session_id):
        return [
            SimpleNamespace(id="elder", name="Elder Orion"),
            SimpleNamespace(id="merchant", name="Merchant"),
        ]


class DeterministicGameIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_observation_and_movement_share_current_scene_contracts(self):
        service = GameActionService()
        world = SceneWorld()
        characters = SceneCharacters()

        observation = await service.execute(
            intent=IntentClassification(
                input_text="Look around",
                action_type="observe",
                intent="observation",
                confidence=95,
            ),
            session_id="s1",
            player_id="p1",
            world_service=world,
            character_service=characters,
            memory_service=object(),
        )
        movement = await service.execute(
            intent=IntentClassification(
                input_text="Go to the market",
                action_type="move",
                intent="movement",
                confidence=95,
                target_location="market",
            ),
            session_id="s1",
            player_id="p1",
            world_service=world,
            character_service=characters,
            memory_service=object(),
        )

        self.assertTrue(observation.handled)
        self.assertEqual(observation.action, "observation")
        self.assertEqual(observation.followup_actions[0]["type"], "suggest_dialogue")
        self.assertEqual(observation.followup_actions[0]["target_character_id"], "elder")
        self.assertEqual(observation.followup_actions[2]["type"], "suggest_movement")
        self.assertEqual(observation.followup_actions[2]["target_location_id"], "market")

        self.assertTrue(movement.handled)
        self.assertEqual(movement.action, "movement")
        self.assertEqual(movement.metadata["target_location"], "market")
        self.assertTrue(movement.metadata["success"])
        self.assertEqual(movement.state_effects[0]["target_location_id"], "market")
        self.assertEqual(movement.followup_actions[0]["type"], "suggest_observation")


if __name__ == "__main__":
    unittest.main()
