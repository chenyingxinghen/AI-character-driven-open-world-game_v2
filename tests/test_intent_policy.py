import sys
import unittest
from pathlib import Path
from types import SimpleNamespace


V2_ROOT = Path(__file__).resolve().parents[1]
if str(V2_ROOT) not in sys.path:
    sys.path.insert(0, str(V2_ROOT))

try:
    from app.services.intent import IntentClassification, IntentClassificationPolicy, IntentService
except ModuleNotFoundError as exc:
    raise unittest.SkipTest(f"optional intent service dependency missing: {exc.name}") from exc


class StubWorld:
    def __init__(self, db=None):
        self.db = db

    async def get_current_location(self, session_id):
        return SimpleNamespace(id="square", name="Square", connections=[])

    async def get_location(self, session_id, location_id):
        return None


class StubCharacterService:
    db = SimpleNamespace(get_session_characters=lambda session_id: [])

    def get_nearby_characters(self, location_id, session_id):
        return []


class StubRenderer:
    def __init__(self):
        self.rendered = []

    def followup_text(self, action):
        self.rendered.append(action)
        return f"option-{action.get('target_location_id') or action.get('type')}"


class IntentPolicyTests(unittest.IsolatedAsyncioTestCase):
    async def test_policy_controls_recent_menu_limit_structured_option_limit_and_confidence(self):
        class DB:
            def __init__(self):
                self.calls = []

            def get_session_events(self, session_id, limit=8):
                self.calls.append((session_id, limit))
                return [
                    SimpleNamespace(
                        event_type="npc_action",
                        description="1. old text",
                        story_data={
                            "game_action_result": {
                                "followup_actions": [
                                    {"type": "suggest_movement", "target_location_id": "market"},
                                    {"type": "suggest_movement", "target_location_id": "library"},
                                    {"type": "suggest_movement", "target_location_id": "docks"},
                                ]
                            }
                        },
                    )
                ]

        db = DB()
        renderer = StubRenderer()
        service = IntentService(
            classification_policy=IntentClassificationPolicy(
                recent_menu_event_limit=3,
                structured_menu_option_limit=2,
                menu_resolved_confidence=97,
                menu_unresolved_confidence=41,
            ),
            menu_option_renderer=renderer,
        )

        resolved = await service.classify("2", "s1", "p1", StubWorld(db), StubCharacterService())
        unresolved = await service.classify("3", "s1", "p1", StubWorld(db), StubCharacterService())

        self.assertEqual(db.calls, [("s1", 3), ("s1", 3)])
        self.assertEqual(resolved.confidence, 97)
        self.assertEqual(resolved.metadata["resolved_input"], "option-library")
        self.assertEqual(unresolved.confidence, 41)
        self.assertIsNone(unresolved.metadata["selected_option"])
        self.assertEqual(len(renderer.rendered), 4)

    async def test_policy_controls_compound_action_limit_and_target_length(self):
        service = IntentService(
            classification_policy=IntentClassificationPolicy(
                compound_max_actions=2,
                max_extracted_target_length=3,
                creation_without_target_confidence=61,
            )
        )

        compound = await service.classify(
            "观察，然后前往 market，然后观察周围",
            "s1",
            "p1",
            StubWorld(),
            StubCharacterService(),
        )
        creation = await service.classify(
            "创建一位很长很长的守夜人",
            "s1",
            "p1",
            StubWorld(),
            StubCharacterService(),
        )

        self.assertEqual([item.intent for item in compound.sub_actions], ["observation", "movement"])
        self.assertEqual(creation.intent, "character_creation")
        self.assertIsNone(creation.target_character)
        self.assertEqual(creation.confidence, 61)

    async def test_policy_controls_system_and_query_classifier_patterns(self):
        service = IntentService(
            classification_policy=IntentClassificationPolicy(
                help_pattern=r"\bassistme\b",
                guidance_pattern=r"\boracle\b",
                relationship_pattern=r"\bbond\b",
                status_pattern=r"\bvitals\b",
                observation_pattern=r"\bsurvey\b",
                help_confidence=71,
                guidance_confidence=72,
                relationship_implicit_confidence=73,
                status_implicit_confidence=74,
                observation_confidence=75,
            )
        )

        help_intent = await service.classify("assistme", "s1", "p1", StubWorld(), StubCharacterService())
        guidance_intent = await service.classify("oracle", "s1", "p1", StubWorld(), StubCharacterService())
        relationship_intent = await service.classify("bond", "s1", "p1", StubWorld(), StubCharacterService())
        status_intent = await service.classify("vitals", "s1", "p1", StubWorld(), StubCharacterService())
        observation_intent = await service.classify("survey", "s1", "p1", StubWorld(), StubCharacterService())

        self.assertEqual((help_intent.intent, help_intent.confidence), ("system_help", 71))
        self.assertEqual((guidance_intent.intent, guidance_intent.confidence), ("guidance_request", 72))
        self.assertEqual((relationship_intent.intent, relationship_intent.confidence), ("relationship_query", 73))
        self.assertEqual((status_intent.intent, status_intent.confidence), ("character_status", 74))
        self.assertEqual((observation_intent.intent, observation_intent.confidence), ("observation", 75))

    async def test_policy_controls_route_classifier_patterns_and_compound_split(self):
        service = IntentService(
            classification_policy=IntentClassificationPolicy(
                observation_pattern=r"\bsurvey\b",
                movement_pattern=r"\bwarp\b",
                dialogue_pattern=r"\bparley\b",
                interaction_pattern=r"\btinker\b",
                character_create_pattern=r"\bspawnnpc\b",
                location_create_pattern=r"\bnewzone\b",
                compound_split_pattern=r"\s*\+\+\s*",
            )
        )

        movement = await service.classify("warp market", "s1", "p1", StubWorld(), StubCharacterService())
        dialogue = await service.classify("parley", "s1", "p1", StubWorld(), StubCharacterService())
        interaction = await service.classify("tinker device", "s1", "p1", StubWorld(), StubCharacterService())
        character_creation = await service.classify("spawnnpc Mira", "s1", "p1", StubWorld(), StubCharacterService())
        location_creation = await service.classify("newzone Harbor", "s1", "p1", StubWorld(), StubCharacterService())
        compound = await service.classify(
            "survey ++ warp market",
            "s1",
            "p1",
            StubWorld(),
            StubCharacterService(),
        )

        self.assertEqual(movement.intent, "movement")
        self.assertEqual(dialogue.intent, "dialogue")
        self.assertEqual(interaction.intent, "interaction")
        self.assertEqual(character_creation.intent, "character_creation")
        self.assertEqual(location_creation.intent, "location_creation")
        self.assertEqual(compound.intent, "observation")
        self.assertEqual([item.intent for item in compound.sub_actions], ["observation", "movement"])

    async def test_policy_controls_menu_selection_and_deictic_location_vocabulary(self):
        menu_service = IntentService(
            classification_policy=IntentClassificationPolicy(
                menu_selection_pattern=r"^#([1-9])$",
            )
        )
        default_location_service = IntentService(
            classification_policy=IntentClassificationPolicy(
                movement_pattern=r"\bgo to\b",
            )
        )
        deictic_location_service = IntentService(
            classification_policy=IntentClassificationPolicy(
                movement_pattern=r"\bgo to\b",
                deictic_location_words=("home",),
            )
        )

        menu_selection = await menu_service.classify("#1", "s1", "p1", StubWorld(), StubCharacterService())
        default_location = await default_location_service.classify(
            "go to home",
            "s1",
            "p1",
            StubWorld(),
            StubCharacterService(),
        )
        deictic_location = await deictic_location_service.classify(
            "go to home",
            "s1",
            "p1",
            StubWorld(),
            StubCharacterService(),
        )

        self.assertEqual(menu_selection.intent, "menu_selection")
        self.assertEqual(default_location.target_location, "home")
        self.assertEqual(deictic_location.intent, "movement")
        self.assertIsNone(deictic_location.target_location)
        self.assertIn("needs_movement_target", deictic_location.contextual_hints)

    async def test_policy_controls_target_extraction_patterns(self):
        service = IntentService(
            classification_policy=IntentClassificationPolicy(
                movement_pattern=r"\bwarp\b",
                movement_target_extract_pattern=r"(?:warp)\s+([^,]+)",
                movement_target_prefix_pattern=r"^zone-",
                movement_target_suffix_pattern=r"\s+please$",
                character_create_pattern=r"\bspawnnpc\b",
                character_creation_extract_pattern=r"(?:spawnnpc)\s+([^,]+)",
                character_creation_trailing_pattern=r"\s+unit$",
                location_create_pattern=r"\bnewzone\b",
                location_creation_extract_pattern=r"(?:newzone)\s+([^,]+)",
                location_creation_trailing_pattern=r"\s+area$",
                interaction_pattern=r"\btinker\b",
                interaction_target_extract_pattern=r"(?:tinker)\s+(.+)",
                interaction_target_prefix_pattern=r"^the-",
                interaction_target_strip_chars=".",
            )
        )

        movement = await service.classify(
            "warp zone-market please",
            "s1",
            "p1",
            StubWorld(),
            StubCharacterService(),
        )
        character_creation = await service.classify(
            "spawnnpc Mira unit",
            "s1",
            "p1",
            StubWorld(),
            StubCharacterService(),
        )
        location_creation = await service.classify(
            "newzone Harbor area",
            "s1",
            "p1",
            StubWorld(),
            StubCharacterService(),
        )
        interaction = await service.classify(
            "tinker the-device.",
            "s1",
            "p1",
            StubWorld(),
            StubCharacterService(),
        )

        self.assertEqual(movement.target_location, "market")
        self.assertEqual(character_creation.target_character, "Mira")
        self.assertEqual(location_creation.target_location, "Harbor")
        self.assertEqual(interaction.metadata["interaction_target"], "device")

    async def test_policy_controls_numbered_option_parsing(self):
        class DB:
            def get_session_events(self, session_id, limit=8):
                return [
                    SimpleNamespace(
                        event_type="world_event",
                        description="#1 -> inspect the clock",
                        story_data={},
                    )
                ]

        service = IntentService(
            classification_policy=IntentClassificationPolicy(
                numbered_option_pattern=r"^#([1-9])\s*->\s*(.+)$",
            )
        )

        selection = await service.classify("1", "s1", "p1", StubWorld(DB()), StubCharacterService())

        self.assertEqual(selection.intent, "menu_selection")
        self.assertEqual(selection.metadata["resolved_input"], "inspect the clock")

    def test_policy_controls_structured_menu_selection_confidence_floor(self):
        service = IntentService(
            classification_policy=IntentClassificationPolicy(structured_menu_confidence=92)
        )
        intent = IntentClassification(
            input_text="2",
            action_type="selection",
            intent="menu_selection",
            confidence=50,
        )
        selected_option = {
            "source": "structured_followup",
            "action": {
                "type": "suggest_movement",
                "target_location_id": "market",
            },
        }

        updated = service.apply_structured_menu_selection(intent, selected_option)

        self.assertEqual(updated.intent, "movement")
        self.assertEqual(updated.confidence, 92)
        self.assertEqual(updated.target_location, "market")


class IntentLLMRefinementTests(unittest.IsolatedAsyncioTestCase):
    def _low_confidence(self, **overrides):
        payload = {
            "input_text": "那个铁匠最近怎么样",
            "action_type": "dialogue",
            "intent": "fallback_dialogue",
            "confidence": 60,
            "metadata": {"nearby_characters": [{"id": "smith", "name": "铁匠"}]},
            "contextual_hints": ["fallback_dialogue"],
        }
        payload.update(overrides)
        return IntentClassification(**payload)

    async def test_no_refiner_leaves_classification_untouched(self):
        service = IntentService()
        classification = self._low_confidence()

        result = await service.refine_with_llm(classification)

        self.assertIs(result, classification)

    async def test_high_confidence_skips_refiner(self):
        calls = []

        async def refiner(**kwargs):
            calls.append(kwargs)
            return "movement"

        service = IntentService(llm_refiner=refiner)
        result = await service.refine_with_llm(self._low_confidence(confidence=95))

        self.assertEqual(calls, [])
        self.assertEqual(result.intent, "fallback_dialogue")

    async def test_low_confidence_adopts_refined_label(self):
        async def refiner(**kwargs):
            return "information_query"

        service = IntentService(llm_refiner=refiner)
        result = await service.refine_with_llm(self._low_confidence())

        self.assertEqual(result.intent, "information_query")
        self.assertEqual(result.confidence, 78)
        self.assertIn("llm_refined", result.contextual_hints)
        self.assertEqual(result.metadata["llm_refined_from"], "fallback_dialogue")
        self.assertEqual(result.metadata["llm_refined_from_confidence"], 60)

    async def test_refiner_cannot_invent_an_intent_outside_the_allowed_set(self):
        async def refiner(**kwargs):
            return "cast_fireball"

        service = IntentService(llm_refiner=refiner)
        classification = self._low_confidence()
        result = await service.refine_with_llm(classification)

        self.assertEqual(result.intent, "fallback_dialogue")
        self.assertEqual(result.confidence, 60)
        self.assertNotIn("llm_refined", result.contextual_hints)

    async def test_refiner_none_reply_keeps_regex_result(self):
        async def refiner(**kwargs):
            return "none"

        service = IntentService(llm_refiner=refiner)
        result = await service.refine_with_llm(self._low_confidence())

        self.assertEqual(result.intent, "fallback_dialogue")

    async def test_refiner_failure_degrades_to_regex_result(self):
        async def refiner(**kwargs):
            raise RuntimeError("provider down")

        service = IntentService(llm_refiner=refiner)
        result = await service.refine_with_llm(self._low_confidence())

        self.assertEqual(result.intent, "fallback_dialogue")
        self.assertEqual(result.confidence, 60)

    async def test_refiner_prompt_carries_nearby_names_labels_and_sub_model(self):
        seen = {}

        async def refiner(**kwargs):
            seen.update(kwargs)
            return "none"

        service = IntentService(llm_refiner=refiner)
        await service.refine_with_llm(self._low_confidence())

        self.assertIn("铁匠", seen["prompt"])
        self.assertIn("information_query", seen["prompt"])
        self.assertEqual(seen["model_type"], "sub")

    async def test_policy_controls_refine_threshold_and_labels(self):
        async def refiner(**kwargs):
            return "observation"

        service = IntentService(
            classification_policy=IntentClassificationPolicy(
                llm_refine_confidence_threshold=50,
                llm_refine_confidence=88,
                llm_refinable_intent_types=("observation",),
            ),
            llm_refiner=refiner,
        )

        # confidence 60 is above the lowered threshold of 50, so the refiner is skipped
        untouched = await service.refine_with_llm(self._low_confidence())
        self.assertEqual(untouched.intent, "fallback_dialogue")

        refined = await service.refine_with_llm(self._low_confidence(confidence=40))
        self.assertEqual(refined.intent, "observation")
        self.assertEqual(refined.confidence, 88)

    async def test_braces_in_player_input_do_not_break_prompt_building(self):
        seen = {}

        async def refiner(**kwargs):
            seen.update(kwargs)
            return "none"

        service = IntentService(llm_refiner=refiner)
        await service.refine_with_llm(self._low_confidence(input_text="{reasons} 那边{"))

        self.assertIn("{reasons} 那边{", seen["prompt"])

    async def test_classify_applies_refinement_end_to_end(self):
        async def refiner(**kwargs):
            return "observation"

        service = IntentService(llm_refiner=refiner)
        result = await service.classify(
            input_text="嗯……那边",
            session_id="s1",
            player_id="player1",
            world_service=StubWorld(),
            character_service=StubCharacterService(),
        )

        deterministic = await service._classify_deterministic(
            input_text="嗯……那边",
            session_id="s1",
            player_id="player1",
            world_service=StubWorld(),
            character_service=StubCharacterService(),
        )

        if deterministic.confidence < 75:
            self.assertEqual(result.intent, "observation")
            self.assertEqual(result.metadata["llm_refined_from"], deterministic.intent)
        else:
            self.assertEqual(result.intent, deterministic.intent)


if __name__ == "__main__":
    unittest.main()
