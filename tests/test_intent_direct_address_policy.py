import sys
import unittest
from pathlib import Path
from types import SimpleNamespace


V2_ROOT = Path(__file__).resolve().parents[1]
if str(V2_ROOT) not in sys.path:
    sys.path.insert(0, str(V2_ROOT))

try:
    from app.services.intent import IntentClassificationPolicy, IntentService
except ModuleNotFoundError as exc:
    raise unittest.SkipTest(f"optional intent service dependency missing: {exc.name}") from exc


CHARACTERS = [
    SimpleNamespace(id="伊恩·苔痕", name="伊恩·苔痕"),
    SimpleNamespace(id="玛芙拉·灰铃", name="玛芙拉·灰铃"),
]


class StubLocation:
    def __init__(self, location_id):
        self.id = location_id
        self.name = location_id
        self.connections = ["钟楼后巷", "雾灯旅店"]


class StubWorld:
    async def get_current_location(self, session_id):
        return StubLocation("灰雾镇中央广场")

    async def get_location(self, session_id, location_id):
        return StubLocation(location_id)


class StubCharacterService:
    def __init__(self, characters=None):
        resolved = CHARACTERS if characters is None else characters
        self._characters = resolved
        self.db = SimpleNamespace(get_session_characters=lambda session_id: resolved)

    def get_nearby_characters(self, location_id, session_id):
        return self._characters


class DirectAddressIntentTests(unittest.IsolatedAsyncioTestCase):
    """Addressing an NPC by name is the most natural way to talk to them.

    Before this was handled, such input fell below the deterministic-dispatch threshold and
    reached the LLM agent instead, which also skipped the whole social-causality layer.
    """

    async def _classify(self, text, service=None, characters=None):
        service = service or IntentService()
        return await service._classify_deterministic(
            text,
            "session-1",
            "player1",
            StubWorld(),
            StubCharacterService(characters),
        )

    async def test_full_name_direct_address_is_dialogue_with_that_target(self):
        result = await self._classify("伊恩·苔痕，你偷走了钟楼的钥匙吗？我听说是你干的。")

        self.assertEqual(result.intent, "dialogue")
        self.assertEqual(result.target_character, "伊恩·苔痕")
        self.assertTrue(result.is_direct_speech)
        self.assertIn("direct_address", result.contextual_hints)

    async def test_direct_address_beats_an_interaction_verb_in_the_same_sentence(self):
        result = await self._classify("玛芙拉·灰铃，你为什么要打开那扇门？")

        self.assertEqual(result.intent, "dialogue")
        self.assertEqual(result.target_character, "玛芙拉·灰铃")

    async def test_short_name_direct_address_resolves_when_unambiguous(self):
        result = await self._classify("伊恩，你偷了钥匙吗？")

        self.assertEqual(result.intent, "dialogue")
        self.assertEqual(result.target_character, "伊恩·苔痕")

    async def test_ambiguous_short_address_is_not_forced_into_dialogue(self):
        twins = [
            SimpleNamespace(id="伊恩·苔痕", name="伊恩·苔痕"),
            SimpleNamespace(id="伊恩·灰石", name="伊恩·灰石"),
        ]
        result = await self._classify("伊恩，你偷了钥匙吗？", characters=twins)

        self.assertNotIn("direct_address", result.contextual_hints)

    async def test_longest_matching_name_wins(self):
        overlapping = [
            SimpleNamespace(id="伊恩", name="伊恩"),
            SimpleNamespace(id="伊恩·苔痕", name="伊恩·苔痕"),
        ]
        result = await self._classify("伊恩·苔痕，你在吗？", characters=overlapping)

        self.assertEqual(result.target_character, "伊恩·苔痕")

    async def test_mid_sentence_mention_is_not_treated_as_direct_address(self):
        result = await self._classify("我攻击伊恩·苔痕")

        self.assertNotIn("direct_address", result.contextual_hints)

    async def test_policy_controls_direct_address_confidence_and_separators(self):
        service = IntentService(
            classification_policy=IntentClassificationPolicy(
                direct_address_confidence=93,
                direct_address_separators=("|",),
            )
        )

        piped = await self._classify("伊恩·苔痕|你在吗？", service=service)
        comma = await self._classify("伊恩·苔痕，你在吗？", service=service)

        self.assertEqual(piped.intent, "dialogue")
        self.assertEqual(piped.confidence, 93)
        self.assertNotIn("direct_address", comma.contextual_hints)

    async def test_policy_controls_short_address_length_bounds(self):
        service = IntentService(
            classification_policy=IntentClassificationPolicy(min_short_address_length=99)
        )

        result = await self._classify("伊恩，你偷了钥匙吗？", service=service)

        self.assertNotIn("direct_address", result.contextual_hints)


class SeekCharacterIntentTests(unittest.IsolatedAsyncioTestCase):
    """"去找<角色>" reads as movement, but the destination is a person."""

    async def _classify(self, text, service=None):
        service = service or IntentService()
        return await service._classify_deterministic(
            text,
            "session-1",
            "player1",
            StubWorld(),
            StubCharacterService(),
        )

    async def test_seeking_a_character_becomes_dialogue_not_movement(self):
        result = await self._classify("我去找伊恩·苔痕，质问他：你是不是偷了钟楼的钥匙？")

        self.assertEqual(result.intent, "dialogue")
        self.assertEqual(result.target_character, "伊恩·苔痕")
        self.assertIsNone(result.target_location)
        self.assertIn("seek_character", result.contextual_hints)

    async def test_seeking_a_place_is_still_movement(self):
        result = await self._classify("我去雾灯旅店")

        self.assertEqual(result.intent, "movement")
        self.assertEqual(result.target_location, "雾灯旅店")

    async def test_policy_controls_seek_confidence(self):
        service = IntentService(
            classification_policy=IntentClassificationPolicy(seek_character_confidence=91)
        )

        result = await self._classify("我去找伊恩·苔痕", service=service)

        self.assertEqual(result.confidence, 91)


class IntentRegressionGuardTests(unittest.IsolatedAsyncioTestCase):
    """The new dialogue branches must not swallow other intents."""

    async def _classify(self, text):
        return await IntentService()._classify_deterministic(
            text,
            "session-1",
            "player1",
            StubWorld(),
            StubCharacterService(),
        )

    async def test_common_intents_are_unchanged(self):
        for text, expected in [
            ("前往钟楼后巷", "movement"),
            ("观察周围", "observation"),
            ("打开门", "interaction"),
            ("帮助", "system_help"),
            ("1", "menu_selection"),
        ]:
            with self.subTest(text=text):
                result = await self._classify(text)
                self.assertEqual(result.intent, expected)

    async def test_direct_address_reaches_the_deterministic_dispatch_threshold(self):
        """Below 80 the turn goes to the LLM agent, which skips social causality."""
        result = await self._classify("伊恩·苔痕，你偷走了钥匙吗？")

        self.assertGreaterEqual(result.confidence, 80)


if __name__ == "__main__":
    unittest.main()
