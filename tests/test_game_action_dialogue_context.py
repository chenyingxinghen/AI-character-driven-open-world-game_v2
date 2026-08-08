import unittest
from types import SimpleNamespace

from app.services.game_action import GameActionService
from app.services.intent import IntentClassification


class StubWorldService:
    async def get_current_location(self, session_id):
        return SimpleNamespace(id="square", name="Square")


class StubCharacterService:
    def __init__(self):
        self.captured_context = None
        self.persist_effects = None

    def get_character(self, character_id, session_id=None):
        if character_id == "watcher":
            return SimpleNamespace(id="watcher", name="Watcher")
        return None

    def get_nearby_characters(self, location_id, session_id):
        return [SimpleNamespace(id="watcher", name="Watcher")]

    async def generate_character_response(self, character_id, player_input, session_id, context=None, persist_effects=True):
        self.captured_context = context
        self.persist_effects = persist_effects
        return "我记得你刚才问过钟楼。"


class StubContextBuilder:
    def build_dialogue_context(self, session_id, character_id, player_input):
        return {
            "recent_dialogue": ["- 玩家：钟楼有什么问题？", "- 对方：今晚别靠近那里。"],
            "session_summary": "你正在调查钟楼异动。",
            "latest_recap": "广场初遇: 守望者明显有所保留。",
            "dialogue_context_text": "压缩上下文",
        }


class GameActionDialogueContextTests(unittest.IsolatedAsyncioTestCase):
    async def test_dialogue_action_passes_enriched_context_to_character_service(self):
        service = GameActionService()
        character_service = StubCharacterService()
        world_service = StubWorldService()
        intent = IntentClassification(
            input_text="告诉我钟楼的事",
            action_type="dialogue",
            intent="dialogue",
            confidence=100,
            target_character="watcher",
            metadata={
                "message": "告诉我钟楼的事",
                "current_location_id": "square",
                "available_locations": [
                    {"id": "square", "name": "广场"},
                    {"id": "clocktower", "name": "旧钟楼"},
                ],
                "nearby_characters": [{"id": "watcher", "name": "Watcher"}],
            },
        )

        from unittest.mock import patch

        with patch("app.services.game_action.get_context_builder_service", return_value=StubContextBuilder()):
            result = await service.execute(
                intent=intent,
                session_id="session-1",
                player_id="tester",
                world_service=world_service,
                character_service=character_service,
                memory_service=object(),
                director_service=None,
            )

        self.assertTrue(result.handled)
        self.assertIn("Watcher", result.response)
        self.assertEqual(result.response_fragment, result.response)
        self.assertEqual(result.observations[0]["type"], "character_response")
        self.assertEqual(result.observations[0]["character_id"], "watcher")
        self.assertFalse(character_service.persist_effects)
        self.assertEqual([effect["type"] for effect in result.state_effects], ["store_memory", "save_character_state"])
        self.assertEqual(result.state_effects[0]["character_id"], "watcher")
        self.assertEqual(result.state_effects[1]["last_spoken"], "我记得你刚才问过钟楼。")
        self.assertEqual(character_service.captured_context["session_summary"], "你正在调查钟楼异动。")
        self.assertEqual(len(character_service.captured_context["recent_dialogue"]), 2)
        self.assertEqual(len(character_service.captured_context["available_locations"]), 1)
        self.assertEqual(character_service.captured_context["available_locations"][0]["id"], "clocktower")
        self.assertEqual(character_service.captured_context["nearby_characters"][0]["id"], "watcher")


if __name__ == "__main__":
    unittest.main()
