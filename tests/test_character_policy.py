import sys
import unittest
from pathlib import Path


V2_ROOT = Path(__file__).resolve().parents[1]
if str(V2_ROOT) not in sys.path:
    sys.path.insert(0, str(V2_ROOT))

from app.models.character import CharacterArchetype
from app.services.character import (
    CharacterArchetypePolicy,
    CharacterGenerationPolicy,
    CharacterInteractionPolicy,
    CharacterService,
)


class FakeTextGenerator:
    def __init__(self, output):
        self.output = output
        self.calls = []

    async def generate(self, prompt, *, system_prompt, model_type):
        self.calls.append({
            "prompt": prompt,
            "system_prompt": system_prompt,
            "model_type": model_type,
        })
        return self.output


class CharacterArchetypePolicyTests(unittest.TestCase):
    class StubDB:
        def __init__(self):
            self.saved_character = None
            self.saved_state = None

        def save_character(self, **kwargs):
            self.saved_character = kwargs
            return type(
                "CharacterRow",
                (),
                {
                    "id": kwargs["character_id"],
                    "name": kwargs["name"],
                    "description": kwargs["description"],
                    "background": kwargs["background"],
                    "current_location_id": kwargs["current_location_id"],
                    "char_metadata": kwargs["metadata"],
                },
            )()

        def save_character_state(self, **kwargs):
            self.saved_state = kwargs

    def test_default_archetype_policy_preserves_existing_ids(self):
        archetypes = CharacterArchetypePolicy().build_archetypes()

        self.assertEqual(
            list(archetypes.keys()),
            ["wise_elder", "brave_warrior", "mysterious_stranger"],
        )
        self.assertEqual(archetypes["wise_elder"].motivations[:2], ["preserve_knowledge", "guide_others"])

    def test_service_uses_injected_archetype_policy_for_fallback_creation(self):
        scout = CharacterArchetype(
            id="road_scout",
            name="Road Scout",
            description="Knows the dangerous roads between settlements",
            common_traits=["alert", "practical"],
            occupations=["scout"],
            motivations=["map_paths", "avoid_risks"],
            speech_patterns={"formality": [20, 40], "common_phrases": ["keep moving"]},
        )
        db = self.StubDB()
        service = CharacterService(
            db=db,
            memory_service=object(),
            dialogue_guidance_service=object(),
            archetype_policy=CharacterArchetypePolicy(
                default_archetype_id="road_scout",
                archetypes=(scout,),
            ),
        )

        character = service.create_character("Iris", archetype_id="unknown", session_id="s1")

        self.assertEqual(list(service.archetypes.keys()), ["road_scout"])
        self.assertEqual(character.description, "Knows the dangerous roads between settlements")
        self.assertEqual(
            db.saved_character["background"],
            "Based on Road Scout archetype.",
        )
        self.assertEqual(db.saved_state["current_goals"], ["map_paths", "avoid_risks"])

    def test_generation_policy_controls_create_character_defaults_and_slug(self):
        scout = CharacterArchetype(
            id="road_scout",
            name="Road Scout",
            description="Knows the dangerous roads between settlements",
            common_traits=["alert", "practical"],
            occupations=["scout"],
            motivations=["map_paths", "avoid_risks"],
            speech_patterns={"formality": [20, 40], "common_phrases": ["keep moving"]},
        )
        db = self.StubDB()
        service = CharacterService(
            db=db,
            memory_service=object(),
            dialogue_guidance_service=object(),
            generation_policy=CharacterGenerationPolicy(
                default_session_id="policy-session",
                default_create_archetype_id="road_scout",
                id_space_replacement="-",
                id_dash_replacement="-",
            ),
            archetype_policy=CharacterArchetypePolicy(
                default_archetype_id="road_scout",
                archetypes=(scout,),
            ),
        )

        character = service.create_character("Road Guard")

        self.assertEqual(character.id, "road-guard")
        self.assertEqual(db.saved_character["session_id"], "policy-session")
        self.assertEqual(db.saved_character["archetype_id"], "road_scout")
        self.assertEqual(db.saved_state["session_id"], "policy-session")
        self.assertEqual(db.saved_state["current_goals"], ["map_paths", "avoid_risks"])


class CharacterGenerationPolicyTests(unittest.IsolatedAsyncioTestCase):
    class StubDB:
        def __init__(self):
            self.relationships = []
            self.saved_character = None
            self.saved_state = None

        def get_session_characters(self, session_id):
            return []

        def save_character(self, **kwargs):
            self.saved_character = kwargs
            return type(
                "CharacterRow",
                (),
                {
                    "id": kwargs["character_id"],
                    "name": kwargs["name"],
                    "description": kwargs["description"],
                    "background": kwargs["background"],
                    "current_location_id": kwargs["current_location_id"],
                    "char_metadata": kwargs["metadata"],
                },
            )()

        def save_relationship(self, **kwargs):
            self.relationships.append(kwargs)

        def save_character_state(self, **kwargs):
            self.saved_state = kwargs

    async def test_generation_policy_controls_initial_relationship_defaults(self):
        db = self.StubDB()
        service = CharacterService(
            db=db,
            memory_service=object(),
            dialogue_guidance_service=object(),
            text_generator=FakeTextGenerator(
                '{"appearance":"披着灰斗篷","background":"档案缺失",'
                '"core_traits":["警觉"],'
                '"player_relationship":{"description":"在城门处短暂合作。"}}'
            ),
            generation_policy=CharacterGenerationPolicy(
                default_relationship_trust=0.42,
                default_relationship_affection=0.36,
                default_relationship_familiarity=0.27,
                default_relationship_respect=0.68,
                default_relationship_type="ally",
                default_relationship_interaction_count=3,
                reverse_relationship_description_template="{name} remembers: {description}",
            ),
        )

        character = await service.generate_character(
            "灰斗篷",
            archetype="wanderer",
            session_id="s1",
            player_id="hero",
            location_id="gate",
        )

        self.assertEqual(character.id, "灰斗篷")
        self.assertEqual(len(db.relationships), 2)
        self.assertEqual(db.relationships[0]["trust"], 0.42)
        self.assertEqual(db.relationships[0]["familiarity"], 0.27)
        self.assertEqual(db.relationships[0]["respect"], 0.68)
        self.assertEqual(db.relationships[0]["relationship_type"], "ally")
        self.assertEqual(db.relationships[0]["interaction_count"], 3)
        self.assertEqual(db.relationships[1]["shared_experiences"], ["灰斗篷 remembers: 在城门处短暂合作。"])
        self.assertEqual(db.saved_state["emotional_state"]["trust"], 0.42)
        self.assertEqual(db.saved_state["emotional_state"]["happiness"], 0.36)

    async def test_generation_policy_controls_dynamic_generation_defaults(self):
        db = self.StubDB()
        text_generator = FakeTextGenerator(
            '{"appearance":"A practical cloak.","background":"Knows the road.",'
            '"core_traits":["alert"],'
            '"player_relationship":{"identity":"scout","description":"Met near the gate."}}'
        )
        service = CharacterService(
            db=db,
            memory_service=object(),
            dialogue_guidance_service=object(),
            text_generator=text_generator,
            generation_policy=CharacterGenerationPolicy(
                default_session_id="policy-session",
                default_dynamic_archetype="scout",
                default_generation_context="policy context",
                default_establish_relationships=False,
                dynamic_generation_model_type="character-draft",
                id_space_replacement="-",
                id_dash_replacement="-",
                default_last_spoken="Policy greeting.",
            ),
        )

        character = await service.generate_character("Night Watcher", location_id="gate")

        self.assertEqual(character.id, "night-watcher")
        self.assertEqual(db.saved_character["session_id"], "policy-session")
        self.assertEqual(db.saved_character["character_id"], "night-watcher")
        self.assertEqual(db.saved_character["archetype_id"], "scout")
        self.assertEqual(db.saved_state["session_id"], "policy-session")
        self.assertEqual(db.saved_state["last_spoken"], "Policy greeting.")
        self.assertEqual(db.relationships, [])
        self.assertEqual(text_generator.calls[0]["model_type"], "character-draft")
        self.assertIn("scout", text_generator.calls[0]["prompt"])
        self.assertIn("policy context", text_generator.calls[0]["prompt"])

    def test_generation_policy_controls_parser_keys_and_relationship_alias(self):
        service = object.__new__(CharacterService)
        service.generation_policy = CharacterGenerationPolicy(
            appearance_key="look",
            background_key="history",
            current_situation_key="situation",
            relationships_key="links",
            potential_relationships_key="possible_links",
            default_core_traits=("reserved",),
        )

        json_data = service._parse_character_response('{"links":{"hero":{"trust":0.4}}}')

        self.assertEqual(json_data["possible_links"]["hero"]["trust"], 0.4)

        text_data = service._parse_character_response("look: silver mask\nhistory: keeps the gate")

        self.assertEqual(text_data["look"], "silver mask")
        self.assertEqual(text_data["history"], "keeps the gate")
        self.assertEqual(text_data["core_traits"], ["reserved"])

    async def test_generation_policy_controls_generated_character_keys_and_metadata(self):
        db = self.StubDB()
        text_generator = FakeTextGenerator(
            '{"look":"a silver mask","history":"keeps the old gate",'
            '"traits":["watchful","quiet"],"social":"measured",'
            '"hero_link":{"role":"gate informant","confidence":0.61,'
            '"warmth":0.52,"summary":"Shared a warning at the gate."}}'
        )
        service = CharacterService(
            db=db,
            memory_service=object(),
            dialogue_guidance_service=object(),
            text_generator=text_generator,
            generation_policy=CharacterGenerationPolicy(
                appearance_key="look",
                background_key="history",
                core_traits_key="traits",
                social_tendency_key="social",
                player_relationship_key="hero_link",
                relationship_identity_key="role",
                relationship_trust_key="confidence",
                relationship_affection_key="warmth",
                relationship_description_key="summary",
                metadata_social_tendency_key="meta_social",
                metadata_core_traits_key="meta_traits",
                metadata_appearance_key="meta_look",
                metadata_identity_key="meta_identity",
                generated_at_metadata_key="generated_on",
                generated_state_goal_limit=1,
                description_trait_limit=1,
            ),
        )

        character = await service.generate_character(
            "Silver Mask",
            archetype="informant",
            session_id="s1",
            player_id="hero",
            location_id="gate",
        )

        self.assertEqual(character.background, "keeps the old gate")
        self.assertIn("身份：gate informant", db.saved_character["description"])
        self.assertIn("a silver mask", db.saved_character["description"])
        self.assertIn("核心性格：watchful。", db.saved_character["description"])
        self.assertNotIn("quiet", db.saved_character["description"])
        self.assertEqual(db.saved_character["metadata"]["meta_social"], "measured")
        self.assertEqual(db.saved_character["metadata"]["meta_traits"], ["watchful", "quiet"])
        self.assertEqual(db.saved_character["metadata"]["meta_look"], "a silver mask")
        self.assertEqual(db.saved_character["metadata"]["meta_identity"], "gate informant")
        self.assertIn("generated_on", db.saved_character["metadata"])
        self.assertEqual(db.relationships[0]["trust"], 0.61)
        self.assertEqual(db.relationships[0]["affection"], 0.52)
        self.assertEqual(db.relationships[0]["shared_experiences"], ["Shared a warning at the gate."])
        self.assertEqual(db.saved_state["current_goals"], ["watchful"])
        self.assertEqual(db.saved_state["emotional_state"]["trust"], 0.61)
        self.assertEqual(db.saved_state["emotional_state"]["happiness"], 0.52)

    async def test_generation_policy_controls_character_response_runtime_defaults(self):
        class ResponseDB:
            def __init__(self):
                self.saved_states = []

            def get_character_by_id_for_session(self, character_id, session_id):
                return type(
                    "CharacterRow",
                    (),
                    {
                        "id": character_id,
                        "name": "Gate Warden",
                        "description": "Keeps the gate.",
                        "background": "Raised by the watch.",
                        "current_location_id": "gate",
                        "char_metadata": {
                            "meta_social": "measured",
                            "meta_identity": "gate informant",
                        },
                    },
                )()

            def get_character_state(self, character_id, session_id):
                return None

            def save_character_state(self, **kwargs):
                self.saved_states.append(kwargs)

        class ResponseMemory:
            def __init__(self):
                self.stored = []

            def build_memory_context(self, character_id, session_id, current_input, limit=5):
                return "No relevant memories."

            def format_relationships_for_prompt(self, character_id, session_id):
                return "No known relationships."

            def store_memory(self, **kwargs):
                self.stored.append(kwargs)

        db = ResponseDB()
        memory = ResponseMemory()
        text_generator = FakeTextGenerator("Stay near the gate.")
        service = CharacterService(
            db=db,
            memory_service=memory,
            dialogue_guidance_service=object(),
            text_generator=text_generator,
            generation_policy=CharacterGenerationPolicy(
                response_generation_model_type="character-response",
                metadata_social_tendency_key="meta_social",
                metadata_identity_key="meta_identity",
                default_response_state_goals=("hold_gate",),
                dialogue_memory_content_template="{character_id}|{player_input}|{response}",
                dialogue_memory_type="policy_memory",
                dialogue_memory_importance=0.73,
                dialogue_memory_tags=("npc", "policy"),
            ),
        )

        response = await service.generate_character_response("warden", "Open up.", "s1")

        self.assertEqual(response, "Stay near the gate.")
        self.assertEqual(text_generator.calls[0]["model_type"], "character-response")
        self.assertIn("社交倾向：measured", text_generator.calls[0]["prompt"])
        self.assertIn("当前身份：gate informant", text_generator.calls[0]["prompt"])
        self.assertEqual(len(db.saved_states), 2)
        self.assertEqual(db.saved_states[0]["current_goals"], ["hold_gate"])
        self.assertEqual(db.saved_states[1]["current_goals"], ["hold_gate"])
        self.assertEqual(memory.stored[0]["content"], "warden|Open up.|Stay near the gate.")
        self.assertEqual(memory.stored[0]["memory_type"], "policy_memory")
        self.assertEqual(memory.stored[0]["importance"], 0.73)
        self.assertEqual(memory.stored[0]["tags"], ["npc", "policy"])

    async def test_generation_policy_controls_missing_character_response(self):
        class MissingDB:
            def get_character_by_id_for_session(self, character_id, session_id):
                return None

            def get_character_state(self, character_id, session_id):
                return None

        service = CharacterService(
            db=MissingDB(),
            memory_service=object(),
            dialogue_guidance_service=object(),
            generation_policy=CharacterGenerationPolicy(
                missing_character_response_template="missing:{character_id}",
            ),
        )

        response = await service.generate_character_response("ghost", "Hello?", "s1")

        self.assertEqual(response, "missing:ghost")


class CharacterInteractionPolicyTests(unittest.TestCase):
    class Memory:
        def __init__(self):
            self.relationship_updates = []
            self.memories = []

        def update_relationship(self, **kwargs):
            self.relationship_updates.append(kwargs)

        def store_memory(self, **kwargs):
            self.memories.append(kwargs)

    def test_interaction_policy_controls_memory_and_emotion_effects(self):
        service = object.__new__(CharacterService)
        service.memory_service = self.Memory()
        service.interaction_policy = CharacterInteractionPolicy(
            default_intensity=0.4,
            memory_type="policy_relationship",
            positive_memory_emotional_intensity=0.8,
            negative_memory_emotional_intensity=0.9,
            positive_happiness_multiplier=0.5,
            trust_multiplier=0.25,
            negative_anger_multiplier=0.75,
        )
        emotion_updates = []

        def update_emotional_state(**kwargs):
            emotion_updates.append(kwargs)

        service.update_emotional_state = update_emotional_state

        service.process_interaction(
            source_id="elder",
            target_id="hero",
            session_id="s1",
            positive=False,
            description="The argument unsettled both of them.",
        )

        self.assertEqual(service.memory_service.relationship_updates[0]["intensity"], 0.4)
        self.assertEqual(service.memory_service.memories[0]["memory_type"], "policy_relationship")
        self.assertEqual(service.memory_service.memories[0]["emotional_intensity"], 0.9)
        self.assertEqual(
            emotion_updates[0]["emotion_changes"],
            {"happiness": 0.0, "trust": -0.1, "anger": 0.30000000000000004},
        )


if __name__ == "__main__":
    unittest.main()
