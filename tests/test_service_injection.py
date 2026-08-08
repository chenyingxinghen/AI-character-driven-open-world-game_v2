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
    from app.services.initial_scene import (
        CharacterProfile,
        EnhancedInitialSceneService,
        FallbackStarterLocation,
        InitialSceneFallbackPolicy,
        InitialSceneGenerationPolicy,
    )
    from app.services.director import DirectorContext, DirectorService
    from app.services.world import WorldService
except ModuleNotFoundError as exc:
    CharacterProfile = None
    EnhancedInitialSceneService = None
    FallbackStarterLocation = None
    InitialSceneFallbackPolicy = None
    InitialSceneGenerationPolicy = None
    DirectorContext = None
    DirectorService = None
    WorldService = None
    SERVICE_INJECTION_IMPORT_ERROR = exc


class FakeTextGenerator:
    def __init__(self, output="", error=None):
        self.output = output
        self.error = error
        self.calls = []

    async def generate(self, prompt, *, system_prompt, model_type):
        self.calls.append(
            {
                "prompt": prompt,
                "system_prompt": system_prompt,
                "model_type": model_type,
            }
        )
        if self.error:
            raise self.error
        return self.output


@unittest.skipIf(
    EnhancedInitialSceneService is None or DirectorService is None,
    f"optional service injection dependency missing: {SERVICE_INJECTION_IMPORT_ERROR}",
)
class ServiceInjectionTests(unittest.IsolatedAsyncioTestCase):
    def test_initial_scene_parser_uses_shared_json_extraction(self):
        service = object.__new__(EnhancedInitialSceneService)
        payload = service._parse_json_safe(
            '前置说明 ```json\n{"location_name":"Clock Square","narration":"钟声响起。"}\n``` 后续说明'
        )

        self.assertEqual(payload["location_name"], "Clock Square")
        self.assertEqual(payload["narration"], "钟声响起。")

    def test_initial_scene_generation_policy_controls_id_normalization(self):
        service = object.__new__(EnhancedInitialSceneService)
        service.generation_policy = InitialSceneGenerationPolicy(
            unknown_id="missing",
            id_space_replacement="-",
            id_dash_replacement="-",
            id_invalid_character_pattern=r"[^a-z0-9-]+",
            id_invalid_character_replacement="",
            starter_location_description_template="{missing_key}",
            starter_location_description_fallback_template="Fallback for {location_name}.",
        )

        self.assertEqual(service._slugify_id("North Gate!"), "north-gate")
        self.assertEqual(service._slugify_id(""), "missing")
        self.assertEqual(
            service.generation_policy.starter_location_description("North Gate"),
            "Fallback for North Gate.",
        )

    async def test_initial_scene_service_uses_injected_dependencies(self):
        class StubDB:
            def __init__(self):
                self.saved_locations = []
                self.updated_locations = []
                self.scoped_character_lookups = []
                self.global_character_lookups = []

            def save_location(self, **kwargs):
                self.saved_locations.append(kwargs)
                return type("Location", (), kwargs)()

            def update_session_location(self, session_id, location_id):
                self.updated_locations.append((session_id, location_id))

            def get_character_by_id_for_session(self, char_id, session_id):
                self.scoped_character_lookups.append((char_id, session_id))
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

            def get_character_by_id(self, char_id):
                self.global_character_lookups.append(char_id)
                return None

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
        text_generator = FakeTextGenerator(
            (
                '{"location_name":"Moon Plaza","location_description":"Silver stones.",'
                '"characters":[{"name":"Guide","role":"guide","background":"Knows the plaza.",'
                '"appearance":"Tall and quiet.","traits":{"calm":0.8}}],'
                '"narration":"The moon hangs low.","guidance":"Speak to the guide."}'
            )
        )
        service = EnhancedInitialSceneService(
            db=stub_db,
            world_service=stub_world,
            char_service=stub_characters,
            text_generator=text_generator,
        )

        scene = await service.generate_initial_scene("s1", "Moon Test")

        self.assertEqual(scene.location_id, "moon_plaza")
        self.assertEqual(text_generator.calls[0]["model_type"], "main")
        self.assertEqual(stub_world.generated, [("s1", "moon_plaza")])
        self.assertEqual(stub_db.updated_locations, [("s1", "moon_plaza")])
        self.assertEqual(stub_characters.created[0]["session_id"], "s1")
        self.assertEqual(stub_db.scoped_character_lookups, [("guide", "s1")])
        self.assertEqual(stub_db.global_character_lookups, [])

    async def test_initial_scene_generation_policy_controls_sparse_generated_defaults(self):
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

            def get_character_by_id_for_session(self, char_id, session_id):
                return type(
                    "CharacterRow",
                    (),
                    {
                        "id": char_id,
                        "name": "Unknown Ally",
                        "description": "",
                        "background": "",
                        "archetype_id": "ally",
                    },
                )()

            def save_character(self, **kwargs):
                self.saved_characters.append(kwargs)
                return type("CharacterRow", (), kwargs)()

            def update_session_metadata(self, session_id, updates):
                self.metadata_updates.append((session_id, updates))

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
                return type("Character", (), {"id": "unknown_ally"})()

        db = StubDB()
        world = StubWorldService()
        characters = StubCharacterService()
        service = EnhancedInitialSceneService(
            db=db,
            world_service=world,
            char_service=characters,
            text_generator=FakeTextGenerator(
                '{"starter_locations":[{"name":"North Gate"},{"name":"South Gate"},{"name":"Third Gate"}],'
                '"characters":[{}]}'
            ),
            generation_policy=InitialSceneGenerationPolicy(
                location_id_fallback_name="Harbor Start",
                location_name_default="Unnamed Gate",
                location_description_default="No details yet.",
                package_location_name_default="Policy Location",
                default_character_name="Unknown Ally",
                default_character_role="ally",
                default_character_description="Unclear silhouette.",
                default_character_background="No known past.",
                starter_location_limit=2,
                starter_location_description_template="Explore {location_name}.",
                default_narration="Policy narration",
                default_player_guidance="Policy guidance",
            ),
        )

        scene = await service.generate_initial_scene("s1", "Sparse Test")

        self.assertEqual(scene.location_id, "harbor_start")
        self.assertEqual(scene.location_name, "Policy Location")
        self.assertEqual(scene.narration, "Policy narration")
        self.assertEqual(scene.player_guidance, "Policy guidance")
        self.assertEqual(world.generated, [("s1", "harbor_start")])
        self.assertEqual([location["location_id"] for location in db.saved_locations], [
            "harbor_start",
            "north_gate",
            "south_gate",
        ])
        self.assertEqual(db.saved_locations[0]["name"], "Unnamed Gate")
        self.assertEqual(db.saved_locations[0]["description"], "No details yet.")
        self.assertEqual(db.saved_locations[1]["description"], "Explore North Gate.")
        self.assertEqual(db.saved_locations[2]["description"], "Explore South Gate.")
        self.assertEqual(characters.created[0]["name"], "Unknown Ally")
        self.assertEqual(characters.created[0]["archetype_id"], "ally")
        self.assertEqual(db.saved_characters[0]["description"], "Unclear silhouette.")
        self.assertEqual(db.saved_characters[0]["background"], "No known past.")

    async def test_initial_scene_generation_policy_controls_response_keys_model_and_metadata(self):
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

            def get_character_by_id_for_session(self, char_id, session_id):
                return type(
                    "CharacterRow",
                    (),
                    {
                        "id": char_id,
                        "name": "Archivist",
                        "description": "",
                        "background": "",
                        "archetype_id": "keeper",
                    },
                )()

            def save_character(self, **kwargs):
                self.saved_characters.append(kwargs)
                return type("CharacterRow", (), kwargs)()

            def update_session_metadata(self, session_id, updates):
                self.metadata_updates.append((session_id, updates))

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
                return type("Character", (), {"id": "archivist"})()

        db = StubDB()
        world = StubWorldService()
        characters = StubCharacterService()
        text_generator = FakeTextGenerator(
            (
                '{"place_name":"Signal Hall","place_text":"Brass walls.",'
                '"exits":[{"label":"Lower Vault","text":"A vault below.","links":["Signal Hall"]}],'
                '"cast":[{"display":"Archivist","job":"keeper","bio":"Knows signals.",'
                '"look":"Ink stained.","stats":{"focus":0.9}}],'
                '"opening":"Static hums in the rafters.","next":"Inspect the vault."}'
            )
        )
        service = EnhancedInitialSceneService(
            db=db,
            world_service=world,
            char_service=characters,
            text_generator=text_generator,
            generation_policy=InitialSceneGenerationPolicy(
                generation_model_type="sub",
                location_name_key="place_name",
                location_description_key="place_text",
                starter_locations_key="exits",
                starter_location_name_key="label",
                starter_location_description_key="text",
                starter_location_connections_key="links",
                characters_key="cast",
                character_name_key="display",
                character_role_key="job",
                character_background_key="bio",
                character_appearance_key="look",
                character_traits_key="stats",
                narration_key="opening",
                player_guidance_key="next",
                starting_location_metadata_key="start_flag",
                starter_location_metadata_key="exit_flag",
                starter_npc_metadata_key="npc_flag",
                role_metadata_key="job_meta",
                spawn_location_metadata_key="spawn_meta",
                session_starter_locations_key="exit_list",
                session_starter_characters_key="cast_names",
            ),
        )

        scene = await service.generate_initial_scene("s1", "Signal Test")

        self.assertEqual(text_generator.calls[0]["model_type"], "sub")
        self.assertEqual(scene.location_id, "signal_hall")
        self.assertEqual(scene.location_name, "Signal Hall")
        self.assertEqual(scene.location_description, "Brass walls.")
        self.assertEqual(scene.starter_locations[0]["id"], "lower_vault")
        self.assertEqual(scene.characters[0].personality_traits, {"focus": 0.9})
        self.assertEqual(scene.narration, "Static hums in the rafters.")
        self.assertEqual(scene.player_guidance, "Inspect the vault.")
        self.assertEqual(db.saved_locations[0]["metadata"], {"start_flag": True})
        self.assertEqual(db.saved_locations[1]["metadata"], {"exit_flag": True})
        self.assertEqual(db.saved_locations[0]["connections"], ["lower_vault"])
        self.assertEqual(db.saved_locations[1]["connections"], ["signal_hall"])
        self.assertEqual(characters.created[0]["name"], "Archivist")
        self.assertEqual(characters.created[0]["archetype_id"], "keeper")
        self.assertEqual(db.saved_characters[0]["description"], "Ink stained.")
        self.assertEqual(db.saved_characters[0]["background"], "Knows signals.")
        self.assertEqual(
            db.saved_characters[0]["metadata"],
            {"job_meta": "keeper", "npc_flag": True, "spawn_meta": "signal_hall"},
        )
        self.assertEqual(db.metadata_updates[0][1]["cast_names"], ["Archivist"])
        self.assertIn("exit_list", db.metadata_updates[0][1])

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
            text_generator=FakeTextGenerator(error=RuntimeError("llm unavailable")),
        )

        scene = await service.generate_initial_scene("s1", "Fallback Test")

        self.assertEqual(scene.location_id, "town_square")
        self.assertEqual(stub_db.updated_locations, [("s1", "town_square")])
        self.assertEqual([location["location_id"] for location in stub_db.saved_locations], ["town_square", "market", "library"])
        self.assertEqual(stub_db.saved_locations[0]["connections"], ["market", "library"])
        self.assertEqual(stub_characters.created[0]["name"], "Elder Theron")
        self.assertEqual(stub_db.saved_characters[0]["character_id"], "elder_theron")
        self.assertEqual(stub_db.metadata_updates[0][1]["initial_scene_source"], "fallback")

    async def test_initial_scene_fallback_policy_can_replace_default_entrypoint(self):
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
            def create_character(self, **kwargs):
                return type("Character", (), {"id": "mira"})()

        policy = InitialSceneFallbackPolicy(
            location_id="harbor_gate",
            location_name="Harbor Gate",
            location_description="A lantern-lit gate opening toward the blackwater docks.",
            starter_locations=(
                FallbackStarterLocation(
                    id="moon_pier",
                    name="Moon Pier",
                    description="A wet wooden pier where boats arrive without bells.",
                    connections=("warehouse",),
                ),
            ),
            character=CharacterProfile(
                name="Mira",
                role="harbor_guide",
                background="Knows which ships ignore the harbor master's ledger.",
                appearance="A sharp-eyed dock runner in a salt-stained coat.",
                personality_traits={"caution": 0.8},
                goals=["Point the player toward the missing cargo"],
            ),
            narration="The harbor lamps flicker as you arrive.",
            player_guidance="Observe the gate, talk to Mira, or head to Moon Pier.",
        )
        db = StubDB()
        service = EnhancedInitialSceneService(
            db=db,
            world_service=StubWorldService(),
            char_service=StubCharacterService(),
            fallback_policy=policy,
            text_generator=FakeTextGenerator(error=RuntimeError("llm unavailable")),
        )

        scene = await service.generate_initial_scene("s1", "Harbor Test")

        self.assertEqual(scene.location_id, "harbor_gate")
        self.assertEqual(scene.location_name, "Harbor Gate")
        self.assertEqual(scene.location_description, "A lantern-lit gate opening toward the blackwater docks.")
        self.assertEqual(scene.starter_locations[0]["id"], "moon_pier")
        self.assertEqual(scene.starter_locations[0]["connections"], ["harbor_gate", "warehouse"])
        self.assertEqual(scene.characters[0].name, "Mira")
        self.assertEqual(scene.narration, "The harbor lamps flicker as you arrive.")
        self.assertEqual(scene.player_guidance, "Observe the gate, talk to Mira, or head to Moon Pier.")
        self.assertEqual([location["location_id"] for location in db.saved_locations], ["harbor_gate", "moon_pier"])
        self.assertEqual(db.saved_locations[0]["name"], "Harbor Gate")
        self.assertEqual(db.saved_locations[0]["connections"], ["moon_pier"])
        self.assertEqual(db.saved_locations[1]["connections"], ["harbor_gate", "warehouse"])
        self.assertEqual(db.updated_locations, [("s1", "harbor_gate")])
        self.assertEqual(db.saved_characters[0]["character_id"], "mira")
        self.assertEqual(db.saved_characters[0]["archetype_id"], "harbor_guide")
        self.assertEqual(db.metadata_updates[0][1]["starter_characters"], ["Mira"])
        self.assertEqual(db.metadata_updates[0][1]["initial_scene_source"], "fallback")

    async def test_initial_scene_generation_policy_controls_fallback_metadata_contracts(self):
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
            def create_character(self, **kwargs):
                return type("Character", (), {"id": "elder_theron"})()

        db = StubDB()
        service = EnhancedInitialSceneService(
            db=db,
            world_service=StubWorldService(),
            char_service=StubCharacterService(),
            text_generator=FakeTextGenerator(error=RuntimeError("llm unavailable")),
            generation_policy=InitialSceneGenerationPolicy(
                starting_location_metadata_key="start_flag",
                starter_location_metadata_key="exit_flag",
                starter_npc_metadata_key="npc_flag",
                role_metadata_key="job_meta",
                spawn_location_metadata_key="spawn_meta",
                session_starter_locations_key="exit_list",
                session_starter_characters_key="cast_names",
                fallback_scene_metadata_key="fallback_flag",
                session_initial_scene_source_key="scene_source",
                fallback_scene_source_value="policy_fallback",
            ),
        )

        await service.generate_initial_scene("s1", "Policy Fallback")

        self.assertEqual(
            db.saved_locations[0]["metadata"],
            {"start_flag": True, "fallback_flag": True},
        )
        self.assertEqual(
            db.saved_locations[1]["metadata"],
            {"exit_flag": True, "fallback_flag": True},
        )
        self.assertEqual(
            db.saved_characters[0]["metadata"],
            {
                "job_meta": "guide",
                "npc_flag": True,
                "spawn_meta": "town_square",
                "fallback_flag": True,
            },
        )
        self.assertIn("exit_list", db.metadata_updates[0][1])
        self.assertEqual(db.metadata_updates[0][1]["cast_names"], ["Elder Theron"])
        self.assertEqual(db.metadata_updates[0][1]["scene_source"], "policy_fallback")
        self.assertNotIn("fallback_scene", db.saved_locations[0]["metadata"])
        self.assertNotIn("starter_location", db.saved_locations[1]["metadata"])
        self.assertNotIn("starter_npc", db.saved_characters[0]["metadata"])
        self.assertNotIn("spawn_location_id", db.saved_characters[0]["metadata"])
        self.assertNotIn("initial_scene_source", db.metadata_updates[0][1])

    async def test_world_location_generation_fallback_persists_playable_connection(self):
        class StubDB:
            def __init__(self):
                self.saved_locations = []
                self.locations = {
                    "town_square": type(
                        "Location",
                        (),
                        {
                            "id": "town_square",
                            "name": "Town Square",
                            "description": "A central plaza.",
                            "region": "center",
                            "atmosphere": "calm",
                            "connections": ["market"],
                        },
                    )()
                }

            def get_game_session(self, session_id):
                return type(
                    "Session",
                    (),
                    {
                        "current_location_id": "town_square",
                        "session_metadata": {},
                    },
                )()

            def save_location(self, **kwargs):
                self.saved_locations.append(kwargs)
                location = type("Location", (), {
                    "id": kwargs["location_id"],
                    "name": kwargs["name"],
                    "description": kwargs["description"],
                    "region": kwargs.get("region", "unknown"),
                    "atmosphere": kwargs.get("atmosphere"),
                    "connections": kwargs.get("connections", []),
                    "location_metadata": kwargs.get("metadata", {}),
                })()
                self.locations[location.id] = location
                return location

            def get_location(self, location_id):
                return self.locations.get(location_id)

        service = object.__new__(WorldService)
        service.db = StubDB()
        service.text_generator = FakeTextGenerator(error=RuntimeError("llm unavailable"))

        location = await service.generate_location("s1", "Hidden Garden")

        self.assertEqual(location.id, "hidden_garden")
        self.assertEqual(location.connections, ["town_square"])
        self.assertEqual(service.db.locations["hidden_garden"].connections, ["town_square"])
        self.assertIn("hidden_garden", service.db.locations["town_square"].connections)
        self.assertEqual(service.db.saved_locations[0]["metadata"]["generation_source"], "fallback")

    async def test_world_location_generation_uses_structured_model_output(self):
        class StubDB:
            def __init__(self):
                self.saved_locations = []
                self.locations = {
                    "town_square": type(
                        "Location",
                        (),
                        {
                            "id": "town_square",
                            "name": "Town Square",
                            "description": "A central plaza.",
                            "region": "old_town",
                            "atmosphere": "calm",
                            "connections": [],
                        },
                    )()
                }

            def get_game_session(self, session_id):
                return type(
                    "Session",
                    (),
                    {
                        "current_location_id": "town_square",
                        "session_metadata": {"weather": "foggy"},
                    },
                )()

            def save_location(self, **kwargs):
                self.saved_locations.append(kwargs)
                location = type("Location", (), {
                    "id": kwargs["location_id"],
                    "name": kwargs["name"],
                    "description": kwargs["description"],
                    "region": kwargs.get("region", "unknown"),
                    "atmosphere": kwargs.get("atmosphere"),
                    "connections": kwargs.get("connections", []),
                    "location_metadata": kwargs.get("metadata", {}),
                })()
                self.locations[location.id] = location
                return location

            def get_location(self, location_id):
                return self.locations.get(location_id)

        service = object.__new__(WorldService)
        service.db = StubDB()
        model_output = (
            '{"name":"Hidden Garden","description":"雾气沿着玻璃花架流动，'
            '旧喷泉映出钟楼倒影。","region":"greenhouse_quarter",'
            '"atmosphere":"静谧而不安","lighting":"冷色月光"}'
        )
        service.text_generator = FakeTextGenerator(output=model_output)

        location = await service.generate_location("s1", "Hidden Garden")

        self.assertEqual(location.id, "hidden_garden")
        self.assertEqual(location.name, "Hidden Garden")
        self.assertEqual(location.region, "greenhouse_quarter")
        self.assertEqual(location.atmosphere, "静谧而不安")
        self.assertEqual(location.lighting, "冷色月光")
        self.assertEqual(location.connections, ["town_square"])
        self.assertEqual(service.db.locations["hidden_garden"].region, "greenhouse_quarter")
        self.assertEqual(service.db.locations["hidden_garden"].atmosphere, "静谧而不安")
        self.assertIn("hidden_garden", service.db.locations["town_square"].connections)
        self.assertEqual(service.db.saved_locations[0]["metadata"]["generation_source"], "llm")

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
