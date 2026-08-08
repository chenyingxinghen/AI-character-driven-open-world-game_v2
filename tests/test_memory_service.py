import sys
import unittest
from pathlib import Path


V2_ROOT = Path(__file__).resolve().parents[1]
if str(V2_ROOT) not in sys.path:
    sys.path.insert(0, str(V2_ROOT))

MEMORY_IMPORT_ERROR = None
CHARACTER_IMPORT_ERROR = None

try:
    from app.models.character import CharacterMemory, MemoryType
    from app.services.memory import MemoryPromptPolicy, MemoryRuntimePolicy, MemoryService
except ModuleNotFoundError as exc:
    CharacterMemory = None
    MemoryPromptPolicy = None
    MemoryRuntimePolicy = None
    MemoryType = None
    MemoryService = None
    MEMORY_IMPORT_ERROR = exc

try:
    from app.services.character import (
        CharacterFallbackResponsePolicy,
        CharacterGenerationPolicy,
        CharacterService,
    )
except ModuleNotFoundError as exc:
    CharacterFallbackResponsePolicy = None
    CharacterGenerationPolicy = None
    CharacterService = None
    CHARACTER_IMPORT_ERROR = exc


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


@unittest.skipIf(MemoryService is None, f"optional memory test dependency missing: {MEMORY_IMPORT_ERROR}")
class MemoryServiceTests(unittest.TestCase):
    class StubMemoryDB:
        def __init__(self, memories=None):
            self.memories = memories or []
            self.about_calls = []
            self.memory_calls = []
            self.updated_strengths = []
            self.saved_memories = []
            self.saved_relationships = []

        def get_character_memories(self, character_id, session_id, limit=20):
            self.memory_calls.append((character_id, session_id, limit))
            rows = [
                memory
                for memory in self.memories
                if memory.character_id == character_id and memory.session_id == session_id
            ]
            return rows[:limit]

        def save_memory(self, **kwargs):
            self.saved_memories.append(kwargs)
            data = {
                **kwargs,
                "related_character_ids": kwargs.get("related_character_ids") or [],
                "tags": kwargs.get("tags") or [],
            }
            return CharacterMemory(id="saved", **data)

        def get_character_memories_about(self, character_id, target_character_id, session_id, limit=50):
            self.about_calls.append((character_id, target_character_id, session_id, limit))
            rows = [
                memory
                for memory in self.memories
                if (
                    memory.character_id == character_id
                    and memory.session_id == session_id
                    and target_character_id in memory.related_character_ids
                )
            ]
            return rows[:limit]

        def get_character_relationships(self, character_id, session_id):
            return []

        def get_relationship(self, source_character_id, target_character_id, session_id):
            return None

        def save_relationship(self, **kwargs):
            self.saved_relationships.append(kwargs)
            return kwargs

        def update_memory_strength(self, memory_id, current_strength):
            self.updated_strengths.append((memory_id, current_strength))
            for memory in self.memories:
                if memory.id == memory_id:
                    memory.current_strength = current_strength
                    return True
            return False

    def setUp(self):
        self.memories = [
            CharacterMemory(
                id="m1",
                character_id="elder",
                session_id="s1",
                content="The player asked about the hidden library key beneath the bell tower.",
                memory_type=MemoryType.EPISODIC,
                importance=0.9,
                emotional_intensity=0.6,
                current_strength=0.8,
                tags=["library", "key", "bell_tower"],
            ),
            CharacterMemory(
                id="m2",
                character_id="elder",
                session_id="s1",
                content="A storm frightened the town and damaged the market stalls.",
                memory_type=MemoryType.EMOTIONAL,
                importance=0.7,
                emotional_intensity=0.9,
                current_strength=0.7,
                tags=["storm", "market"],
            ),
            CharacterMemory(
                id="m3",
                character_id="elder",
                session_id="s2",
                content="This memory belongs to another session and must stay isolated.",
                memory_type=MemoryType.SEMANTIC,
                importance=1.0,
                emotional_intensity=0.2,
                current_strength=1.0,
                tags=["isolated"],
            ),
        ]
        self.service = MemoryService()
        self.service.db = self.StubMemoryDB(self.memories)

    def test_relevant_memories_prioritize_context_match_with_weights(self):
        results = self.service.get_relevant_memories(
            character_id="elder",
            session_id="s1",
            context="Ask about the bell tower key",
            limit=2,
        )

        self.assertEqual([memory.id for memory in results], ["m1", "m2"])

    def test_build_memory_context_excludes_other_sessions(self):
        context = self.service.build_memory_context(
            character_id="elder",
            session_id="s1",
            current_input="What happened at the market during the storm?",
            limit=3,
        )

        self.assertIn("Relevant recalled memories:", context)
        self.assertIn("storm frightened the town", context)
        self.assertNotIn("another session", context)

    def test_relevant_memories_match_chinese_keywords(self):
        self.memories.append(
            CharacterMemory(
                id="m4",
                character_id="elder",
                session_id="s1",
                content="玩家在旧钟楼下找到了铜钥匙。",
                memory_type=MemoryType.EPISODIC,
                importance=0.9,
                emotional_intensity=0.4,
                current_strength=0.9,
                tags=["钟楼", "钥匙"],
            )
        )

        results = self.service.get_relevant_memories(
            character_id="elder",
            session_id="s1",
            context="钟楼钥匙在哪里",
            limit=1,
        )

        self.assertEqual(results[0].id, "m4")

    def test_format_memories_for_prompt_without_memories_returns_default_text(self):
        text = self.service.format_memories_for_prompt(
            character_id="elder",
            session_id="missing",
            limit=3,
            context="library",
        )

        self.assertEqual(text, "No significant memories.")

    def test_constructor_accepts_db_and_prompt_policy(self):
        db = self.StubMemoryDB([])
        service = MemoryService(
            db=db,
            prompt_policy=MemoryPromptPolicy(
                no_memories_text="没有可用记忆。",
                no_relationships_text="没有已建立关系。",
            ),
        )

        memory_text = service.format_memories_for_prompt("elder", "s1")
        relationship_text = service.format_relationships_for_prompt("elder", "s1")

        self.assertIs(service.db, db)
        self.assertEqual(memory_text, "没有可用记忆。")
        self.assertEqual(relationship_text, "没有已建立关系。")

    def test_runtime_policy_controls_store_memory_defaults(self):
        db = self.StubMemoryDB([])
        service = MemoryService(
            db=db,
            runtime_policy=MemoryRuntimePolicy(
                default_memory_type=MemoryType.SEMANTIC,
                default_importance=0.8,
                default_emotional_intensity=0.6,
            ),
        )

        memory = service.store_memory(
            character_id="elder",
            session_id="s1",
            content="The archive door is sealed.",
        )

        self.assertEqual(memory.memory_type, MemoryType.SEMANTIC)
        self.assertEqual(db.saved_memories[0]["importance"], 0.8)
        self.assertEqual(db.saved_memories[0]["emotional_intensity"], 0.6)

    def test_runtime_policy_controls_memory_scan_limits(self):
        service = MemoryService(
            db=self.StubMemoryDB(self.memories),
            runtime_policy=MemoryRuntimePolicy(
                memories_about_fallback_limit=3,
                memory_decay_scan_limit=4,
            ),
        )

        service.get_memories_about(
            character_id="elder",
            target_character_id="player",
            session_id="s1",
        )
        service.apply_memory_decay("elder", "s1")

        self.assertEqual(service.db.about_calls, [("elder", "player", "s1", 3)])
        self.assertIn(("elder", "s1", 4), service.db.memory_calls)

    def test_runtime_policy_controls_default_relationship_intensity(self):
        db = self.StubMemoryDB([])
        service = MemoryService(
            db=db,
            runtime_policy=MemoryRuntimePolicy(default_relationship_intensity=0.4),
        )

        relationship = service.update_relationship(
            source_character_id="elder",
            target_character_id="player",
            session_id="s1",
            positive=True,
        )

        self.assertAlmostEqual(relationship.trust, 0.7)
        self.assertAlmostEqual(relationship.affection, 0.9)
        self.assertEqual(db.saved_relationships[0]["trust"], relationship.trust)

    def test_prompt_policy_controls_candidate_limit_and_scoring_weights(self):
        memories = [
            CharacterMemory(
                id="content",
                character_id="elder",
                session_id="s1",
                content="The bell tower key was hidden.",
                memory_type=MemoryType.EPISODIC,
                importance=0.1,
                emotional_intensity=0.1,
                current_strength=0.1,
                tags=[],
            ),
            CharacterMemory(
                id="tagged",
                character_id="elder",
                session_id="s1",
                content="A quiet unrelated conversation.",
                memory_type=MemoryType.SEMANTIC,
                importance=0.1,
                emotional_intensity=0.1,
                current_strength=0.1,
                tags=["bell"],
            ),
        ]
        db = self.StubMemoryDB(memories)
        service = MemoryService(
            db=db,
            prompt_policy=MemoryPromptPolicy(
                relevance_candidate_multiplier=2,
                min_relevance_candidates=3,
                content_overlap_weight=1.0,
                tag_overlap_weight=8.0,
                related_character_overlap_weight=1.0,
            ),
        )

        results = service.get_relevant_memories("elder", "s1", "bell", limit=2)

        self.assertEqual(db.memory_calls[0], ("elder", "s1", 4))
        self.assertEqual([memory.id for memory in results], ["tagged", "content"])

    def test_prompt_policy_controls_memory_context_labels_and_emotional_threshold(self):
        memories = [
            CharacterMemory(
                id="m1",
                character_id="elder",
                session_id="s1",
                content="玩家承诺会帮助守望者调查钟楼。",
                memory_type=MemoryType.EMOTIONAL,
                importance=0.8,
                emotional_intensity=0.6,
                current_strength=0.8,
                tags=["钟楼"],
            )
        ]
        service = MemoryService(
            db=self.StubMemoryDB(memories),
            prompt_policy=MemoryPromptPolicy(
                memory_context_header="【可用记忆】",
                emotional_anchors_header="【情绪锚点】",
                emotional_anchor_threshold=0.5,
            ),
        )

        text = service.build_memory_context("elder", "s1", "钟楼", limit=3)

        self.assertIn("【可用记忆】", text)
        self.assertIn("【情绪锚点】 玩家承诺会帮助守望者调查钟楼。", text)

    def test_apply_memory_decay_updates_session_scoped_memories(self):
        updated = self.service.apply_memory_decay("elder", "s1")

        self.assertEqual(updated, 2)
        self.assertEqual([item[0] for item in self.service.db.updated_strengths], ["m1", "m2"])
        self.assertAlmostEqual(self.service.db.updated_strengths[0][1], 0.79)
        self.assertAlmostEqual(self.service.db.updated_strengths[1][1], 0.69)
        self.assertEqual(self.memories[2].current_strength, 1.0)

    def test_memories_about_uses_targeted_database_lookup(self):
        self.memories[0].related_character_ids = ["player"]
        self.memories[1].related_character_ids = ["merchant"]
        self.memories[2].related_character_ids = ["player"]

        results = self.service.get_memories_about(
            character_id="elder",
            target_character_id="player",
            session_id="s1",
        )

        self.assertEqual([memory.id for memory in results], ["m1"])
        self.assertEqual(self.service.db.about_calls, [("elder", "player", "s1", 50)])


@unittest.skipIf(CharacterService is None, f"optional dependency missing: {CHARACTER_IMPORT_ERROR}")
class CharacterServiceSessionLookupTests(unittest.TestCase):
    def test_character_response_parser_uses_shared_json_extraction(self):
        service = object.__new__(CharacterService)

        data = service._parse_character_response("""```json
{
  "appearance": "披着旧斗篷的守望者",
  "background": "熟悉钟楼旧事",
  "relationships": {"player": {"trust": 0.4}}
}
```""")

        self.assertEqual(data["appearance"], "披着旧斗篷的守望者")
        self.assertEqual(data["background"], "熟悉钟楼旧事")
        self.assertIn("potential_relationships", data)
        self.assertEqual(data["potential_relationships"]["player"]["trust"], 0.4)

    def test_get_character_prefers_session_scoped_lookup_when_session_is_provided(self):
        service = CharacterService()

        class StubDB:
            def __init__(self):
                self.calls = []

            def get_character_by_id_for_session(self, character_id, session_id):
                self.calls.append(("session", character_id, session_id))
                return type(
                    "Row",
                    (),
                    {
                        "id": character_id,
                        "name": "Scoped Elder",
                        "description": "Scoped result",
                        "background": "",
                        "current_location_id": "square",
                        "char_metadata": {},
                    },
                )()

            def get_character_by_id(self, character_id):
                self.calls.append(("global", character_id))
                return None

        stub_db = StubDB()
        service.db = stub_db

        character = service.get_character("elder", session_id="s1")

        self.assertEqual(character.name, "Scoped Elder")
        self.assertEqual(stub_db.calls, [("session", "elder", "s1")])


@unittest.skipIf(CharacterService is None, f"optional dependency missing: {CHARACTER_IMPORT_ERROR}")
class CharacterServiceGenerationPolicyTests(unittest.IsolatedAsyncioTestCase):
    def test_text_parser_uses_generation_policy_defaults(self):
        service = object.__new__(CharacterService)
        service.generation_policy = CharacterGenerationPolicy(
            default_background="没有留下记录",
            default_core_traits=("警觉", "沉默"),
            default_social_tendency="谨慎观察",
            default_relationship_identity="临时同伴",
            default_relationship_trust=0.33,
            default_relationship_affection=0.44,
            default_relationship_description="在路口短暂同行。",
        )

        data = service._parse_character_response("appearance: 戴着银面具的旅人")

        self.assertEqual(data["appearance"], "戴着银面具的旅人")
        self.assertEqual(data["background"], "没有留下记录")
        self.assertEqual(data["core_traits"], ["警觉", "沉默"])
        self.assertEqual(data["social_tendency"], "谨慎观察")
        self.assertEqual(
            data["player_relationship"],
            {
                "identity": "临时同伴",
                "trust": 0.33,
                "affection": 0.44,
                "description": "在路口短暂同行。",
            },
        )

    async def test_generation_location_fallback_uses_policy(self):
        service = object.__new__(CharacterService)
        service.world_service = None
        service.generation_policy = CharacterGenerationPolicy(fallback_location_id="hidden_archive")

        self.assertEqual(await service._resolve_generation_location_id("s1"), "hidden_archive")

        class EmptyWorld:
            async def get_current_location(self, session_id):
                return None

        service.world_service = EmptyWorld()

        self.assertEqual(await service._resolve_generation_location_id("s1"), "hidden_archive")

    async def test_generate_character_uses_generation_policy_for_sparse_llm_output(self):
        class StubDB:
            def __init__(self):
                self.saved_character = None
                self.relationships = []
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

        db = StubDB()
        text_generator = FakeTextGenerator(output='{"player_relationship": {"trust": 0.7}}')
        service = CharacterService(
            db=db,
            memory_service=object(),
            dialogue_guidance_service=object(),
            text_generator=text_generator,
            generation_policy=CharacterGenerationPolicy(
                default_appearance="披着铁灰斗篷",
                default_background="档案缺失",
                default_relationship_affection=0.41,
                default_inferred_relationship_description="在危机中短暂合作。",
                default_last_spoken="先别靠近。",
            ),
        )

        character = await service.generate_character(
            "灰斗篷",
            archetype="wanderer",
            session_id="s1",
            location_id="old_gate",
        )

        self.assertEqual(character.background, "档案缺失")
        self.assertEqual(text_generator.calls[0]["model_type"], "main")
        self.assertIn("披着铁灰斗篷", db.saved_character["description"])
        self.assertEqual(db.saved_character["background"], "档案缺失")
        self.assertEqual(len(db.relationships), 2)
        self.assertEqual(db.relationships[0]["trust"], 0.7)
        self.assertEqual(db.relationships[0]["affection"], 0.41)
        self.assertEqual(db.relationships[0]["shared_experiences"], ["在危机中短暂合作。"])
        self.assertEqual(db.saved_state["emotional_state"]["trust"], 0.7)
        self.assertEqual(db.saved_state["emotional_state"]["happiness"], 0.41)
        self.assertEqual(db.saved_state["last_spoken"], "先别靠近。")


@unittest.skipIf(CharacterService is None, f"optional dependency missing: {CHARACTER_IMPORT_ERROR}")
class CharacterServiceFallbackResponseTests(unittest.IsolatedAsyncioTestCase):
    class StubMemoryService:
        def build_memory_context(self, character_id, session_id, current_input, limit=5):
            return "No significant memories."

        def format_relationships_for_prompt(self, character_id, session_id):
            return "No significant relationships."

    class StubDB:
        def get_character_by_id_for_session(self, character_id, session_id):
            return type(
                "CharacterRow",
                (),
                {
                    "id": character_id,
                    "name": "Scoped Elder",
                    "description": "Scoped result",
                    "background": "",
                    "current_location_id": "square",
                    "char_metadata": {},
                },
            )()

        def get_character_state(self, character_id, session_id):
            return type(
                "StateRow",
                (),
                {
                    "happiness": 0.1,
                    "sadness": 0.0,
                    "anger": 0.9,
                    "fear": 0.0,
                    "surprise": 0.0,
                    "disgust": 0.0,
                    "trust": 0.2,
                    "anticipation": 0.1,
                    "overall_mood": 0.25,
                    "emotional_stability": 0.7,
                    "current_goals": ["protect_square"],
                    "last_action": None,
                    "last_spoken": None,
                },
            )()

    async def test_fallback_response_policy_is_used_when_llm_generation_fails(self):
        service = CharacterService(
            db=self.StubDB(),
            memory_service=self.StubMemoryService(),
            dialogue_guidance_service=object(),
            text_generator=FakeTextGenerator(error=RuntimeError("no model")),
            fallback_response_policy=CharacterFallbackResponsePolicy(
                emotion_responses={
                    "anger": "{character_name} lowers their voice while feeling {emotion}.",
                },
                default_response="{character_name} waits.",
            ),
        )

        response = await service.generate_character_response("elder", "What happened?", "s1")

        self.assertEqual(response, "Scoped Elder lowers their voice while feeling anger.")

    def test_default_fallback_response_matches_existing_templates(self):
        service = CharacterService(
            db=self.StubDB(),
            memory_service=self.StubMemoryService(),
            dialogue_guidance_service=object(),
        )
        character = service.get_character("elder", session_id="s1")
        state = service.get_character_state("elder", "s1")

        self.assertEqual(service._get_fallback_response(character, state), "Scoped Elder frowns. 'Hmm.'")


if __name__ == "__main__":
    unittest.main()
