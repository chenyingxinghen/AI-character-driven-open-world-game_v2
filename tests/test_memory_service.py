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
    from app.services.memory import MemoryService
except ModuleNotFoundError as exc:
    CharacterMemory = None
    MemoryType = None
    MemoryService = None
    MEMORY_IMPORT_ERROR = exc

try:
    from app.services.character import CharacterService
except ModuleNotFoundError as exc:
    CharacterService = None
    CHARACTER_IMPORT_ERROR = exc


@unittest.skipIf(MemoryService is None, f"optional memory test dependency missing: {MEMORY_IMPORT_ERROR}")
class MemoryServiceTests(unittest.TestCase):
    class StubMemoryDB:
        def __init__(self, memories=None):
            self.memories = memories or []

        def get_character_memories(self, character_id, session_id, limit=20):
            rows = [
                memory
                for memory in self.memories
                if memory.character_id == character_id and memory.session_id == session_id
            ]
            return rows[:limit]

        def get_character_relationships(self, character_id, session_id):
            return []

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

    def test_format_memories_for_prompt_without_memories_returns_default_text(self):
        text = self.service.format_memories_for_prompt(
            character_id="elder",
            session_id="missing",
            limit=3,
            context="library",
        )

        self.assertEqual(text, "No significant memories.")


@unittest.skipIf(CharacterService is None, f"optional dependency missing: {CHARACTER_IMPORT_ERROR}")
class CharacterServiceSessionLookupTests(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()
