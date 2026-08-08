import sys
import unittest
from pathlib import Path
from types import SimpleNamespace


V2_ROOT = Path(__file__).resolve().parents[1]
if str(V2_ROOT) not in sys.path:
    sys.path.insert(0, str(V2_ROOT))

from app.agent.core import CharacterMatchPolicy, find_character_by_name


class CharacterMatchPolicyTests(unittest.TestCase):
    def test_character_match_policy_controls_lookup_id_normalization(self):
        character = SimpleNamespace(id="elder-orion", name="Elder Orion")

        class DB:
            def get_session_characters(self, session_id):
                return []

        class Characters:
            db = DB()

            def __init__(self):
                self.lookups = []

            def get_character(self, character_id, session_id=None):
                self.lookups.append(character_id)
                return character if character_id == "elder-orion" else None

        characters = Characters()

        missing, missing_id = find_character_by_name("Elder Orion", characters, "s1")
        matched, matched_id = find_character_by_name(
            "Elder Orion",
            characters,
            "s1",
            policy=CharacterMatchPolicy(id_space_replacement="-"),
        )

        self.assertIsNone(missing)
        self.assertIsNone(missing_id)
        self.assertEqual(matched, character)
        self.assertEqual(matched_id, "elder-orion")
        self.assertEqual(characters.lookups, ["elder_orion", "elder-orion"])

    def test_character_match_policy_controls_partial_score_and_thresholds(self):
        character = SimpleNamespace(id="elder", name="Elder Orion")

        class DB:
            def get_session_characters(self, session_id):
                return [character]

        class Characters:
            db = DB()

            def get_character(self, character_id, session_id=None):
                return character if character_id == "elder" else None

        strict_policy = CharacterMatchPolicy(
            confident_match_threshold=90,
            low_confidence_match_threshold=80,
        )
        boosted_policy = CharacterMatchPolicy(
            input_contains_score_base=90,
            confident_match_threshold=90,
            low_confidence_match_threshold=80,
        )

        strict_match, strict_id = find_character_by_name("Eld", Characters(), "s1", policy=strict_policy)
        boosted_match, boosted_id = find_character_by_name("Eld", Characters(), "s1", policy=boosted_policy)

        self.assertIsNone(strict_match)
        self.assertIsNone(strict_id)
        self.assertEqual(boosted_match, character)
        self.assertEqual(boosted_id, "elder")


if __name__ == "__main__":
    unittest.main()
