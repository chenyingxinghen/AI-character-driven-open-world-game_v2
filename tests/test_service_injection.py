import sys
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import AsyncMock, patch


V2_ROOT = Path(__file__).resolve().parents[1]
if str(V2_ROOT) not in sys.path:
    sys.path.insert(0, str(V2_ROOT))

SERVICE_INJECTION_IMPORT_ERROR = None

try:
    from app.services.initial_scene import EnhancedInitialSceneService
    from app.services.director import DirectorContext, DirectorService
except ModuleNotFoundError as exc:
    EnhancedInitialSceneService = None
    DirectorContext = None
    DirectorService = None
    SERVICE_INJECTION_IMPORT_ERROR = exc


@unittest.skipIf(
    EnhancedInitialSceneService is None or DirectorService is None,
    f"optional service injection dependency missing: {SERVICE_INJECTION_IMPORT_ERROR}",
)
class ServiceInjectionTests(unittest.IsolatedAsyncioTestCase):
    async def test_initial_scene_service_uses_injected_dependencies(self):
        class StubDB:
            def __init__(self):
                self.saved_locations = []
                self.updated_locations = []

            def save_location(self, **kwargs):
                self.saved_locations.append(kwargs)
                return type("Location", (), kwargs)()

            def update_session_location(self, session_id, location_id):
                self.updated_locations.append((session_id, location_id))

            def get_character_by_id(self, char_id):
                return type(
                    "CharacterRow",
                    (),
                    {
                        "id": char_id,
                        "name": "Guide",
                        "description": "",
                        "background": "",
                        "archetype_id": "guide",
                    },
                )()

            def save_character(self, **kwargs):
                return type("CharacterRow", (), kwargs)()

        class StubWorldService:
            def __init__(self):
                self.generated = []

            async def generate_location(self, session_id, location_name_or_id):
                self.generated.append((session_id, location_name_or_id))
                return type("Location", (), {"id": location_name_or_id})()

        class StubCharacterService:
            def __init__(self):
                self.created = []

            def create_character(self, **kwargs):
                self.created.append(kwargs)
                return type("Character", (), {"id": "guide"})()

        stub_db = StubDB()
        stub_world = StubWorldService()
        stub_characters = StubCharacterService()
        service = EnhancedInitialSceneService(
            db=stub_db,
            world_service=stub_world,
            char_service=stub_characters,
        )

        async def fake_run(prompt):
            return type(
                "Result",
                (),
                {
                    "output": (
                        '{"location_name":"Moon Plaza","location_description":"Silver stones.",'
                        '"characters":[{"name":"Guide","role":"guide","background":"Knows the plaza.",'
                        '"appearance":"Tall and quiet.","traits":{"calm":0.8}}],'
                        '"narration":"The moon hangs low.","guidance":"Speak to the guide."}'
                    )
                },
            )()

        with patch("app.services.initial_scene.LLMService.get_model", return_value=object()), patch(
            "app.services.initial_scene.Agent",
            return_value=type("AgentStub", (), {"run": AsyncMock(side_effect=fake_run)})(),
        ):
            scene = await service.generate_initial_scene("s1", "Moon Test")

        self.assertEqual(scene.location_id, "moon_plaza")
        self.assertEqual(stub_world.generated, [("s1", "moon_plaza")])
        self.assertEqual(stub_db.updated_locations, [("s1", "moon_plaza")])
        self.assertEqual(stub_characters.created[0]["session_id"], "s1")

    async def test_initial_scene_fallback_persists_playable_entrypoint(self):
        class StubDB:
            def __init__(self):
                self.saved_locations = []
                self.saved_characters = []
                self.updated_locations = []
                self.metadata_updates = []

            def save_location(self, **kwargs):
                self.saved_locations.append(kwargs)
                return type("Location", (), kwargs)()

            def update_session_location(self, session_id, location_id):
                self.updated_locations.append((session_id, location_id))

            def save_character(self, **kwargs):
                self.saved_characters.append(kwargs)
                return type("CharacterRow", (), kwargs)()

            def update_session_metadata(self, session_id, updates):
                self.metadata_updates.append((session_id, updates))

        class StubWorldService:
            async def generate_location(self, session_id, location_name_or_id):
                raise AssertionError("fallback should not require world generation")

        class StubCharacterService:
            def __init__(self):
                self.created = []

            def create_character(self, **kwargs):
                self.created.append(kwargs)
                return type("Character", (), {"id": "elder_theron"})()

        stub_db = StubDB()
        stub_characters = StubCharacterService()
        service = EnhancedInitialSceneService(
            db=stub_db,
            world_service=StubWorldService(),
            char_service=stub_characters,
        )

        with patch("app.services.initial_scene.LLMService.get_model", side_effect=RuntimeError("llm unavailable")):
            scene = await service.generate_initial_scene("s1", "Fallback Test")

        self.assertEqual(scene.location_id, "town_square")
        self.assertEqual(stub_db.updated_locations, [("s1", "town_square")])
        self.assertEqual([location["location_id"] for location in stub_db.saved_locations], ["town_square", "market", "library"])
        self.assertEqual(stub_db.saved_locations[0]["connections"], ["market", "library"])
        self.assertEqual(stub_characters.created[0]["name"], "Elder Theron")
        self.assertEqual(stub_db.saved_characters[0]["character_id"], "elder_theron")
        self.assertEqual(stub_db.metadata_updates[0][1]["initial_scene_source"], "fallback")

    async def test_director_service_degrades_when_optional_dependencies_are_missing(self):
        class StubDB:
            def save_intervention(self, **kwargs):
                return type(
                    "InterventionRow",
                    (),
                    {
                        "id": "i1",
                        "session_id": kwargs["session_id"],
                        "intervention_type": kwargs["intervention_type"],
                        "content": kwargs["content"],
                        "effectiveness": kwargs["effectiveness"],
                        "created_at": datetime.now(),
                    },
                )()

        service = DirectorService(db=StubDB(), dialogue_service=None, event_service=None)
        context = DirectorContext(
            session_id="s1",
            player_id="p1",
            current_location="square",
        )

        with patch.object(
            service,
            "_generate_intervention_decision",
            AsyncMock(return_value=type(
                "Decision",
                (),
                {
                    "should_intervene": True,
                    "intervention_type": "dialogue_guide",
                    "content": "Guide the player gently",
                    "urgency": 0.5,
                    "reason": "test",
                },
            )()),
        ):
            intervention = await service.evaluate_and_intervene(context)

        self.assertIsNone(intervention)


if __name__ == "__main__":
    unittest.main()
