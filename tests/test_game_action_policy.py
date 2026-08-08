import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


V2_ROOT = Path(__file__).resolve().parents[1]
if str(V2_ROOT) not in sys.path:
    sys.path.insert(0, str(V2_ROOT))

try:
    from app.core.character_matching import CharacterMatchPolicy
    from app.services.game_action import (
        GameActionCreationPolicy,
        GameActionEffectPolicy,
        GameActionLocationPolicy,
        GameActionMetadataPolicy,
        GameActionOutputPolicy,
        GameActionRuntimePolicy,
        GameActionService,
    )
    from app.services.intent import IntentClassification, SubAction
except ModuleNotFoundError as exc:
    raise unittest.SkipTest(f"optional game action dependency missing: {exc.name}") from exc


class CurrentLocationWorld:
    async def get_current_location(self, session_id):
        return SimpleNamespace(id="town_square", name="Town Square")


class MissingLocationWorld:
    async def get_current_location(self, session_id):
        return None


class ConnectedWorld:
    def __init__(self):
        self.locations = {
            "town_square": SimpleNamespace(
                id="town_square",
                name="Town Square",
                description="A busy square.",
                connections=["market", "library", "harbor"],
            ),
            "market": SimpleNamespace(id="market", name="Market", description="A covered market."),
            "library": SimpleNamespace(id="library", name="Library", description="A quiet library."),
            "harbor": SimpleNamespace(id="harbor", name="Harbor", description="A working harbor."),
        }

    async def get_current_location(self, session_id):
        return self.locations["town_square"]

    async def get_location(self, session_id, location_id):
        return self.locations.get(location_id)


class StubCharacterService:
    def __init__(self):
        self.nearby_calls = []

    def get_nearby_characters(self, location_id, session_id):
        self.nearby_calls.append((location_id, session_id))
        return []


class NearbyCharacterService:
    def get_nearby_characters(self, location_id, session_id):
        return [
            SimpleNamespace(id="elder", name="Elder"),
            SimpleNamespace(id="merchant", name="Merchant"),
            SimpleNamespace(id="guard", name="Guard"),
        ]


class MatchingCharacterService:
    def __init__(self):
        self.character = SimpleNamespace(id="elder", name="Elder Orion")
        self.db = SimpleNamespace(get_session_characters=lambda session_id: [self.character])
        self.last_response_request = None

    def get_nearby_characters(self, location_id, session_id):
        return [self.character]

    def get_character(self, character_id, session_id=None):
        return self.character if character_id == "elder" else None

    async def generate_character_response(self, character_id, player_input, session_id, context=None):
        self.last_response_request = {
            "character_id": character_id,
            "player_input": player_input,
            "session_id": session_id,
            "context": context or {},
        }
        return f"回应：{player_input}"


class GameActionPolicyTests(unittest.IsolatedAsyncioTestCase):
    async def test_runtime_policy_controls_confidence_gate_and_reason(self):
        service = GameActionService(
            runtime_policy=GameActionRuntimePolicy(
                min_confidence=60,
                low_confidence_reason="policy_low_confidence",
            )
        )
        low_intent = IntentClassification(
            input_text="",
            action_type="system",
            intent="empty_input",
            confidence=55,
        )
        accepted_intent = IntentClassification(
            input_text="",
            action_type="system",
            intent="empty_input",
            confidence=60,
        )

        low_result = await service.execute(
            intent=low_intent,
            session_id="s1",
            player_id="p1",
            world_service=object(),
            character_service=object(),
            memory_service=object(),
        )
        accepted_result = await service.execute(
            intent=accepted_intent,
            session_id="s1",
            player_id="p1",
            world_service=object(),
            character_service=object(),
            memory_service=object(),
        )

        self.assertFalse(low_result.handled)
        self.assertEqual(low_result.metadata["reason"], "policy_low_confidence")
        self.assertTrue(accepted_result.handled)

    async def test_output_policy_controls_unhandled_metadata_contracts(self):
        service = GameActionService(
            runtime_policy=GameActionRuntimePolicy(
                min_confidence=60,
                low_confidence_reason="policy_low_confidence",
            ),
            output_policy=GameActionOutputPolicy(
                unhandled_metadata_reason_key="because",
                unhandled_metadata_intent_key="intent_name",
                unhandled_metadata_player_id_key="actor",
            ),
        )
        low_intent = IntentClassification(
            input_text="",
            action_type="system",
            intent="empty_input",
            confidence=55,
        )
        unknown_intent = IntentClassification(
            input_text="dance",
            action_type="custom",
            intent="custom_intent",
            confidence=95,
        )

        low_result = await service.execute(
            intent=low_intent,
            session_id="s1",
            player_id="p1",
            world_service=object(),
            character_service=object(),
            memory_service=object(),
        )
        unknown_result = await service.execute(
            intent=unknown_intent,
            session_id="s1",
            player_id="p1",
            world_service=object(),
            character_service=object(),
            memory_service=object(),
        )

        self.assertFalse(low_result.handled)
        self.assertEqual(low_result.metadata, {"because": "policy_low_confidence"})
        self.assertFalse(unknown_result.handled)
        self.assertEqual(unknown_result.metadata["because"], "intent_requires_agent")
        self.assertEqual(unknown_result.metadata["intent_name"], "custom_intent")
        self.assertEqual(unknown_result.metadata["actor"], "p1")
        self.assertNotIn("reason", unknown_result.metadata)
        self.assertNotIn("player_id", unknown_result.metadata)

    async def test_metadata_policy_controls_movement_metadata_contracts(self):
        service = GameActionService(
            metadata_policy=GameActionMetadataPolicy(
                movement_target_location_key="destination",
                movement_success_key="arrived",
                movement_reason_key="why",
                movement_available_connections_key="exits",
                movement_missing_target_reason="choose_destination",
                movement_not_connected_reason="blocked_route",
                movement_unknown_location_reason="lost_destination",
            )
        )
        missing_target_intent = IntentClassification(
            input_text="go",
            action_type="move",
            intent="movement",
            confidence=95,
        )
        success_intent = IntentClassification(
            input_text="go to market",
            action_type="move",
            intent="movement",
            confidence=95,
            target_location="market",
        )
        unknown_intent = IntentClassification(
            input_text="go to moon",
            action_type="move",
            intent="movement",
            confidence=95,
            target_location="moon",
        )
        disconnected_intent = IntentClassification(
            input_text="go to tower",
            action_type="move",
            intent="movement",
            confidence=95,
            target_location="tower",
        )
        disconnected_world = ConnectedWorld()
        disconnected_world.locations["tower"] = SimpleNamespace(
            id="tower",
            name="Tower",
            description="A watch tower.",
        )

        missing_target = await service.execute(
            intent=missing_target_intent,
            session_id="s1",
            player_id="p1",
            world_service=ConnectedWorld(),
            character_service=StubCharacterService(),
            memory_service=object(),
        )
        success = await service.execute(
            intent=success_intent,
            session_id="s1",
            player_id="p1",
            world_service=ConnectedWorld(),
            character_service=StubCharacterService(),
            memory_service=object(),
        )
        unknown = await service.execute(
            intent=unknown_intent,
            session_id="s1",
            player_id="p1",
            world_service=ConnectedWorld(),
            character_service=StubCharacterService(),
            memory_service=object(),
        )
        disconnected = await service.execute(
            intent=disconnected_intent,
            session_id="s1",
            player_id="p1",
            world_service=disconnected_world,
            character_service=StubCharacterService(),
            memory_service=object(),
        )

        self.assertIsNone(missing_target.metadata["destination"])
        self.assertEqual(missing_target.metadata["arrived"], False)
        self.assertEqual(missing_target.metadata["why"], "choose_destination")
        self.assertEqual(missing_target.metadata["exits"], ["market", "library", "harbor"])
        self.assertEqual(success.metadata["destination"], "market")
        self.assertEqual(success.metadata["arrived"], True)
        self.assertNotIn("why", success.metadata)
        self.assertEqual(unknown.metadata["destination"], "moon")
        self.assertEqual(unknown.metadata["arrived"], False)
        self.assertEqual(unknown.metadata["why"], "lost_destination")
        self.assertEqual(disconnected.metadata["destination"], "tower")
        self.assertEqual(disconnected.metadata["arrived"], False)
        self.assertEqual(disconnected.metadata["why"], "blocked_route")
        self.assertEqual(disconnected.metadata["exits"], ["market", "library", "harbor"])
        for result in (missing_target, success, unknown, disconnected):
            self.assertNotIn("target_location", result.metadata)
            self.assertNotIn("success", result.metadata)
            self.assertNotIn("reason", result.metadata)
            self.assertNotIn("available_connections", result.metadata)

    async def test_metadata_policy_controls_character_lookup_contracts(self):
        service = GameActionService(
            metadata_policy=GameActionMetadataPolicy(
                character_target_key="actor",
                character_found_key="located",
                character_reason_key="why",
                character_missing_target_reason="choose_actor",
            )
        )
        dialogue_found_intent = IntentClassification(
            input_text="hello",
            action_type="speech",
            intent="dialogue",
            confidence=95,
            target_character="elder",
        )
        dialogue_missing_intent = IntentClassification(
            input_text="hello",
            action_type="speech",
            intent="dialogue",
            confidence=95,
            target_character="ghost",
        )
        status_found_intent = IntentClassification(
            input_text="status elder",
            action_type="inspect",
            intent="character_status",
            confidence=95,
            target_character="elder",
        )
        status_missing_target_intent = IntentClassification(
            input_text="status",
            action_type="inspect",
            intent="character_status",
            confidence=95,
        )

        class StatusCharacterService:
            def __init__(self):
                self.character = SimpleNamespace(
                    id="elder",
                    name="Elder Orion",
                    description="A patient elder.",
                )
                self.state = SimpleNamespace(
                    emotional_state=SimpleNamespace(get_dominant_emotion=lambda: "calm"),
                    current_goals=[],
                )

            def get_character(self, character_id, session_id=None):
                return self.character if character_id == "elder" else None

            def get_character_state(self, character_id, session_id):
                return self.state if character_id == "elder" else None

            def get_nearby_characters(self, location_id, session_id):
                return []

        context_builder = SimpleNamespace(build_dialogue_context=lambda **kwargs: {})
        with patch("app.services.game_action.get_context_builder_service", return_value=context_builder):
            dialogue_found = await service.execute(
                intent=dialogue_found_intent,
                session_id="s1",
                player_id="p1",
                world_service=CurrentLocationWorld(),
                character_service=MatchingCharacterService(),
                memory_service=object(),
            )
            dialogue_missing = await service.execute(
                intent=dialogue_missing_intent,
                session_id="s1",
                player_id="p1",
                world_service=CurrentLocationWorld(),
                character_service=MatchingCharacterService(),
                memory_service=object(),
            )

        status_character_service = StatusCharacterService()
        status_found = await service.execute(
            intent=status_found_intent,
            session_id="s1",
            player_id="p1",
            world_service=CurrentLocationWorld(),
            character_service=status_character_service,
            memory_service=object(),
        )
        status_missing_target = await service.execute(
            intent=status_missing_target_intent,
            session_id="s1",
            player_id="p1",
            world_service=CurrentLocationWorld(),
            character_service=status_character_service,
            memory_service=object(),
        )

        self.assertEqual(dialogue_found.metadata["actor"], "elder")
        self.assertTrue(dialogue_found.metadata["located"])
        self.assertEqual(dialogue_missing.metadata["actor"], "ghost")
        self.assertFalse(dialogue_missing.metadata["located"])
        self.assertEqual(status_found.metadata["actor"], "elder")
        self.assertTrue(status_found.metadata["located"])
        self.assertIsNone(status_missing_target.metadata["actor"])
        self.assertFalse(status_missing_target.metadata["located"])
        self.assertEqual(status_missing_target.metadata["why"], "choose_actor")
        for result in (dialogue_found, dialogue_missing, status_found, status_missing_target):
            self.assertNotIn("target_character", result.metadata)
            self.assertNotIn("found", result.metadata)
            self.assertNotIn("reason", result.metadata)

    async def test_metadata_policy_controls_relationship_metadata_contracts(self):
        service = GameActionService(
            metadata_policy=GameActionMetadataPolicy(
                relationship_target_key="actor",
                relationship_count_key="links",
                relationship_reason_key="why",
                relationship_missing_target_reason="choose_actor",
            )
        )
        missing_target_intent = IntentClassification(
            input_text="relationships",
            action_type="inspect",
            intent="relationship_query",
            confidence=95,
        )
        found_intent = IntentClassification(
            input_text="relationships elder",
            action_type="inspect",
            intent="relationship_query",
            confidence=95,
            target_character="elder",
        )

        class RelationshipCharacterService:
            def get_character(self, character_id, session_id=None):
                characters = {
                    "elder": SimpleNamespace(id="elder", name="Elder Orion"),
                    "merchant": SimpleNamespace(id="merchant", name="Merchant"),
                }
                return characters.get(character_id)

        class RelationshipMemoryService:
            def get_all_relationships(self, character_id, session_id):
                if character_id != "elder":
                    return {}
                return {
                    "merchant": SimpleNamespace(
                        relationship_type="ally",
                        trust=0.7,
                        affection=0.4,
                    )
                }

        missing_target = await service.execute(
            intent=missing_target_intent,
            session_id="s1",
            player_id="p1",
            world_service=CurrentLocationWorld(),
            character_service=RelationshipCharacterService(),
            memory_service=RelationshipMemoryService(),
        )
        found = await service.execute(
            intent=found_intent,
            session_id="s1",
            player_id="p1",
            world_service=CurrentLocationWorld(),
            character_service=RelationshipCharacterService(),
            memory_service=RelationshipMemoryService(),
        )

        self.assertIsNone(missing_target.metadata["actor"])
        self.assertEqual(missing_target.metadata["links"], 0)
        self.assertEqual(missing_target.metadata["why"], "choose_actor")
        self.assertEqual(found.metadata["actor"], "elder")
        self.assertEqual(found.metadata["links"], 1)
        self.assertNotIn("why", found.metadata)
        for result in (missing_target, found):
            self.assertNotIn("target_character", result.metadata)
            self.assertNotIn("relationship_count", result.metadata)
            self.assertNotIn("reason", result.metadata)

    async def test_metadata_policy_controls_creation_metadata_contracts(self):
        service = GameActionService(
            metadata_policy=GameActionMetadataPolicy(
                creation_allowed_key="can_spawn",
                creation_mode_key="mode_name",
                creation_created_key="spawned",
                creation_target_character_key="actor_name",
                creation_target_character_id_key="actor_id",
                creation_location_id_key="place",
                creation_archetype_key="role",
                creation_context_key="brief",
                creation_establish_relationships_key="link_relationships",
                creation_target_location_key="place_name",
                creation_target_location_id_key="place_id",
                creation_from_location_key="origin",
            )
        )
        character_intent = IntentClassification(
            input_text="create Mira",
            action_type="creation",
            intent="character_creation",
            confidence=95,
            target_character="Mira",
            metadata={
                "archetype": "guide",
                "context": "dock",
                "establish_relationships": False,
            },
        )
        location_intent = IntentClassification(
            input_text="create Hidden Garden",
            action_type="creation",
            intent="location_creation",
            confidence=95,
            target_location="Hidden Garden",
        )
        denied_plan = SimpleNamespace(allow_dynamic_creation=False, mode="story")

        character = await service.execute(
            intent=character_intent,
            session_id="s1",
            player_id="p1",
            world_service=CurrentLocationWorld(),
            character_service=StubCharacterService(),
            memory_service=object(),
        )
        location = await service.execute(
            intent=location_intent,
            session_id="s1",
            player_id="p1",
            world_service=CurrentLocationWorld(),
            character_service=StubCharacterService(),
            memory_service=object(),
        )
        denied_character = await service.execute(
            intent=character_intent,
            session_id="s1",
            player_id="p1",
            world_service=CurrentLocationWorld(),
            character_service=StubCharacterService(),
            memory_service=object(),
            game_mode_plan=denied_plan,
        )
        denied_location = await service.execute(
            intent=location_intent,
            session_id="s1",
            player_id="p1",
            world_service=CurrentLocationWorld(),
            character_service=StubCharacterService(),
            memory_service=object(),
            game_mode_plan=denied_plan,
        )

        self.assertTrue(character.metadata["can_spawn"])
        self.assertTrue(character.metadata["spawned"])
        self.assertEqual(character.metadata["actor_name"], "Mira")
        self.assertEqual(character.metadata["actor_id"], "mira")
        self.assertEqual(character.metadata["place"], "town_square")
        self.assertEqual(character.metadata["role"], "guide")
        self.assertEqual(character.metadata["brief"], "dock 当前地点已有角色: 无")
        self.assertFalse(character.metadata["link_relationships"])
        self.assertTrue(location.metadata["can_spawn"])
        self.assertTrue(location.metadata["spawned"])
        self.assertEqual(location.metadata["place_name"], "Hidden Garden")
        self.assertEqual(location.metadata["place_id"], "hidden_garden")
        self.assertEqual(location.metadata["origin"], "town_square")
        self.assertFalse(denied_character.metadata["can_spawn"])
        self.assertEqual(denied_character.metadata["mode_name"], "story")
        self.assertFalse(denied_location.metadata["can_spawn"])
        self.assertEqual(denied_location.metadata["mode_name"], "story")

        character_old_keys = {
            "allowed",
            "created",
            "target_character",
            "target_character_id",
            "location_id",
            "archetype",
            "context",
            "establish_relationships",
        }
        location_old_keys = {
            "allowed",
            "created",
            "target_location",
            "target_location_id",
            "from_location",
        }
        for key in character_old_keys:
            self.assertNotIn(key, character.metadata)
        for key in location_old_keys:
            self.assertNotIn(key, location.metadata)
        for result in (denied_character, denied_location):
            self.assertNotIn("allowed", result.metadata)
            self.assertNotIn("mode", result.metadata)

    async def test_metadata_policy_controls_simple_handler_metadata_contracts(self):
        service = GameActionService(
            metadata_policy=GameActionMetadataPolicy(
                simple_reason_key="because",
                menu_selection_number_key="choice",
                empty_input_reason="blank_input",
                unresolved_menu_selection_reason="bad_choice",
                information_query_reason="ask_in_scene",
                character_target_key="actor",
                character_found_key="located",
                character_reason_key="why",
                character_missing_target_reason="choose_actor",
            )
        )
        empty_intent = IntentClassification(
            input_text="",
            action_type="system",
            intent="empty_input",
            confidence=95,
        )
        menu_intent = IntentClassification(
            input_text="7",
            action_type="menu",
            intent="menu_selection",
            confidence=95,
            metadata={"selection_number": 7},
        )
        information_intent = IntentClassification(
            input_text="what happened here?",
            action_type="query",
            intent="information_query",
            confidence=95,
        )
        dialogue_choice_intent = IntentClassification(
            input_text="talk",
            action_type="speech",
            intent="dialogue",
            confidence=95,
        )

        empty = await service.execute(
            intent=empty_intent,
            session_id="s1",
            player_id="p1",
            world_service=object(),
            character_service=object(),
            memory_service=object(),
        )
        menu = await service.execute(
            intent=menu_intent,
            session_id="s1",
            player_id="p1",
            world_service=object(),
            character_service=object(),
            memory_service=object(),
        )
        information = await service.execute(
            intent=information_intent,
            session_id="s1",
            player_id="p1",
            world_service=object(),
            character_service=object(),
            memory_service=object(),
        )
        dialogue_choice = await service.execute(
            intent=dialogue_choice_intent,
            session_id="s1",
            player_id="p1",
            world_service=object(),
            character_service=object(),
            memory_service=object(),
        )

        self.assertEqual(empty.metadata["because"], "blank_input")
        self.assertEqual(menu.metadata["because"], "bad_choice")
        self.assertEqual(menu.metadata["choice"], 7)
        self.assertEqual(information.metadata["because"], "ask_in_scene")
        self.assertIsNone(dialogue_choice.metadata["actor"])
        self.assertFalse(dialogue_choice.metadata["located"])
        self.assertEqual(dialogue_choice.metadata["why"], "choose_actor")
        for result in (empty, menu, information, dialogue_choice):
            self.assertNotIn("reason", result.metadata)
        self.assertNotIn("selection_number", menu.metadata)
        self.assertNotIn("target_character", dialogue_choice.metadata)
        self.assertNotIn("found", dialogue_choice.metadata)

    async def test_runtime_policy_controls_observation_followup_limits(self):
        service = GameActionService(
            runtime_policy=GameActionRuntimePolicy(
                observation_character_followup_limit=1,
                observation_movement_followup_limit=1,
            )
        )
        intent = IntentClassification(
            input_text="look",
            action_type="observe",
            intent="observation",
            confidence=95,
        )

        result = await service.execute(
            intent=intent,
            session_id="s1",
            player_id="p1",
            world_service=ConnectedWorld(),
            character_service=NearbyCharacterService(),
            memory_service=object(),
        )

        self.assertEqual(
            [action["type"] for action in result.followup_actions],
            ["suggest_dialogue", "suggest_movement", "suggest_guidance"],
        )
        self.assertEqual(result.followup_actions[0]["target_character_id"], "elder")
        self.assertEqual(result.followup_actions[1]["target_location_id"], "market")

    async def test_output_policy_controls_general_followup_contracts(self):
        service = GameActionService(
            output_policy=GameActionOutputPolicy(
                handled_tool_name_template="policy_tool::{action}",
                handled_metadata_intent_key="intent_name",
                handled_metadata_confidence_key="score",
                followup_type_key="action",
                followup_reason_key="because",
                followup_target_character_id_key="actor",
                followup_target_character_name_key="actor_name",
                followup_target_location_id_key="place",
                followup_target_location_name_key="place_name",
            )
        )
        observation_intent = IntentClassification(
            input_text="look",
            action_type="observe",
            intent="observation",
            confidence=95,
        )
        movement_choice_intent = IntentClassification(
            input_text="go",
            action_type="move",
            intent="movement",
            confidence=95,
        )

        observation = await service.execute(
            intent=observation_intent,
            session_id="s1",
            player_id="p1",
            world_service=ConnectedWorld(),
            character_service=NearbyCharacterService(),
            memory_service=object(),
        )
        movement_choice = await service.execute(
            intent=movement_choice_intent,
            session_id="s1",
            player_id="p1",
            world_service=ConnectedWorld(),
            character_service=NearbyCharacterService(),
            memory_service=object(),
        )

        self.assertEqual(observation.followup_actions[0]["action"], "suggest_dialogue")
        self.assertEqual(observation.tools_used, ["policy_tool::observation"])
        self.assertEqual(observation.metadata["intent_name"], "observation")
        self.assertEqual(observation.metadata["score"], 95)
        self.assertNotIn("intent", observation.metadata)
        self.assertNotIn("confidence", observation.metadata)
        self.assertEqual(observation.followup_actions[0]["actor"], "elder")
        self.assertEqual(observation.followup_actions[0]["actor_name"], "Elder")
        self.assertEqual(observation.followup_actions[2]["action"], "suggest_movement")
        self.assertEqual(observation.followup_actions[2]["place"], "market")
        self.assertEqual(observation.followup_actions[2]["place_name"], "Market")
        self.assertEqual(observation.followup_actions[-1]["action"], "suggest_guidance")
        self.assertNotIn("type", observation.followup_actions[0])
        self.assertNotIn("target_character_id", observation.followup_actions[0])
        self.assertNotIn("target_location_id", observation.followup_actions[2])
        self.assertEqual(movement_choice.followup_actions[0]["action"], "suggest_movement")
        self.assertEqual(movement_choice.followup_actions[0]["place"], "market")
        self.assertEqual(movement_choice.followup_actions[0]["because"], "choose_exit")
        self.assertNotIn("type", movement_choice.followup_actions[0])
        self.assertNotIn("reason", movement_choice.followup_actions[0])

    async def test_output_policy_controls_compound_followup_contracts(self):
        service = GameActionService(
            output_policy=GameActionOutputPolicy(
                followup_type_key="action",
                continue_sub_action_type="continue_policy",
                continue_sub_action_text_key="label",
                continue_sub_action_intent_key="intent_name",
                continue_sub_action_action_type_key="category",
                continue_sub_action_priority_key="rank",
                continue_sub_action_execution_order_key="order",
            )
        )
        intent = IntentClassification(
            input_text="look then go to market",
            action_type="observe",
            intent="observation",
            confidence=95,
            is_compound_action=True,
            sub_actions=[
                SubAction(
                    action_type="observe",
                    intent="observation",
                    description="look around",
                    priority=8,
                    execution_order=1,
                ),
                SubAction(
                    action_type="move",
                    intent="movement",
                    description="go to market",
                    priority=6,
                    execution_order=2,
                ),
            ],
        )

        result = await service.execute(
            intent=intent,
            session_id="s1",
            player_id="p1",
            world_service=ConnectedWorld(),
            character_service=NearbyCharacterService(),
            memory_service=object(),
        )

        followup = result.followup_actions[0]
        self.assertEqual(followup["action"], "continue_policy")
        self.assertEqual(followup["label"], "go to market")
        self.assertEqual(followup["intent_name"], "movement")
        self.assertEqual(followup["category"], "move")
        self.assertEqual(followup["rank"], 6)
        self.assertEqual(followup["order"], 2)
        self.assertNotIn("type", followup)
        self.assertNotIn("text", followup)

    async def test_runtime_policy_controls_dialogue_memory_defaults(self):
        service = GameActionService(
            runtime_policy=GameActionRuntimePolicy(
                dialogue_memory_type="relationship",
                dialogue_memory_importance=0.9,
                dialogue_memory_tags=("dialogue", "configured"),
            )
        )
        intent = IntentClassification(
            input_text="hello",
            action_type="speech",
            intent="dialogue",
            confidence=95,
            target_character="elder",
            metadata={"message": "hello"},
        )
        context_builder = SimpleNamespace(build_dialogue_context=lambda **kwargs: {})

        with patch("app.services.game_action.get_context_builder_service", return_value=context_builder):
            result = await service.execute(
                intent=intent,
                session_id="s1",
                player_id="p1",
                world_service=CurrentLocationWorld(),
                character_service=MatchingCharacterService(),
                memory_service=object(),
            )

        memory_effect = result.state_effects[0]
        self.assertEqual(memory_effect["memory_type"], "relationship")
        self.assertEqual(memory_effect["importance"], 0.9)
        self.assertEqual(memory_effect["tags"], ["dialogue", "configured"])

    async def test_effect_policy_controls_dialogue_state_effect_contracts(self):
        service = GameActionService(
            effect_policy=GameActionEffectPolicy(
                effect_type_key="effect",
                store_memory_effect_type="remember",
                store_memory_character_id_key="actor",
                store_memory_content_key="memo",
                store_memory_type_key="category",
                store_memory_importance_key="weight",
                store_memory_tags_key="labels",
                save_character_state_effect_type="state_save",
                save_character_state_character_id_key="actor",
                save_character_state_last_spoken_key="spoken",
            ),
            output_policy=GameActionOutputPolicy(
                observation_type_key="kind",
                character_response_observation_type="reply",
                character_response_character_id_key="actor",
                character_response_character_name_key="actor_name",
                character_response_message_key="line",
                followup_type_key="action",
                followup_target_character_id_key="actor",
                followup_target_character_name_key="actor_name",
            )
        )
        intent = IntentClassification(
            input_text="hello",
            action_type="speech",
            intent="dialogue",
            confidence=95,
            target_character="elder",
            metadata={"message": "hello"},
        )
        context_builder = SimpleNamespace(build_dialogue_context=lambda **kwargs: {})

        with patch("app.services.game_action.get_context_builder_service", return_value=context_builder):
            result = await service.execute(
                intent=intent,
                session_id="s1",
                player_id="p1",
                world_service=CurrentLocationWorld(),
                character_service=MatchingCharacterService(),
                memory_service=object(),
            )

        memory_effect = result.state_effects[0]
        save_effect = result.state_effects[1]
        observation = result.observations[0]
        status_followup = result.followup_actions[0]
        guidance_followup = result.followup_actions[1]
        self.assertEqual(observation["kind"], "reply")
        self.assertEqual(observation["actor"], "elder")
        self.assertEqual(observation["actor_name"], "Elder Orion")
        self.assertEqual(observation["line"], "回应：hello")
        self.assertNotIn("type", observation)
        self.assertNotIn("character_id", observation)
        self.assertEqual(status_followup["action"], "suggest_status")
        self.assertEqual(status_followup["actor"], "elder")
        self.assertEqual(status_followup["actor_name"], "Elder Orion")
        self.assertEqual(guidance_followup["action"], "suggest_guidance")
        self.assertNotIn("type", status_followup)
        self.assertNotIn("target_character_id", status_followup)
        self.assertEqual(memory_effect["effect"], "remember")
        self.assertEqual(memory_effect["actor"], "elder")
        self.assertIn("玩家说: hello", memory_effect["memo"])
        self.assertEqual(memory_effect["category"], "episodic")
        self.assertEqual(memory_effect["weight"], 0.4)
        self.assertEqual(memory_effect["labels"], ["conversation", "player"])
        self.assertEqual(save_effect["effect"], "state_save")
        self.assertEqual(save_effect["actor"], "elder")
        self.assertEqual(save_effect["spoken"], "回应：hello")
        self.assertNotIn("type", memory_effect)
        self.assertNotIn("character_id", memory_effect)
        self.assertNotIn("last_spoken", save_effect)

    async def test_effect_policy_controls_movement_state_effect_contracts(self):
        service = GameActionService(
            effect_policy=GameActionEffectPolicy(
                effect_type_key="effect",
                move_player_effect_type="relocate_player",
                move_player_target_location_id_key="destination",
                move_player_target_location_name_key="destination_name",
            ),
            output_policy=GameActionOutputPolicy(
                observation_type_key="kind",
                location_preview_observation_type="place_preview",
                location_preview_location_id_key="place",
                location_preview_location_name_key="label",
                location_preview_description_key="summary",
                followup_type_key="action",
                followup_reason_key="because",
            )
        )
        intent = IntentClassification(
            input_text="go to market",
            action_type="move",
            intent="movement",
            confidence=95,
            target_location="market",
        )

        result = await service.execute(
            intent=intent,
            session_id="s1",
            player_id="p1",
            world_service=ConnectedWorld(),
            character_service=StubCharacterService(),
            memory_service=object(),
        )

        move_effect = result.state_effects[0]
        observation = result.observations[0]
        followup = result.followup_actions[0]
        self.assertEqual(observation["kind"], "place_preview")
        self.assertEqual(observation["place"], "market")
        self.assertEqual(observation["label"], "Market")
        self.assertEqual(observation["summary"], "A covered market.")
        self.assertNotIn("type", observation)
        self.assertNotIn("location_id", observation)
        self.assertEqual(followup["action"], "suggest_observation")
        self.assertEqual(followup["because"], "new_location")
        self.assertNotIn("type", followup)
        self.assertNotIn("reason", followup)
        self.assertEqual(move_effect["effect"], "relocate_player")
        self.assertEqual(move_effect["destination"], "market")
        self.assertEqual(move_effect["destination_name"], "Market")
        self.assertNotIn("type", move_effect)
        self.assertNotIn("target_location_id", move_effect)

    async def test_character_creation_uses_injected_fallback_location_policy(self):
        characters = StubCharacterService()
        service = GameActionService(
            location_policy=GameActionLocationPolicy(fallback_location_id="harbor_gate")
        )
        intent = IntentClassification(
            input_text="创建一位码头向导",
            action_type="creation",
            intent="character_creation",
            confidence=95,
            target_character="Mira",
            metadata={"archetype": "guide"},
        )

        result = await service.execute(
            intent=intent,
            session_id="s1",
            player_id="p1",
            world_service=MissingLocationWorld(),
            character_service=characters,
            memory_service=object(),
        )

        self.assertTrue(result.handled)
        self.assertEqual(result.metadata["location_id"], "harbor_gate")
        self.assertEqual(result.state_effects[0]["location_id"], "harbor_gate")
        self.assertEqual(characters.nearby_calls, [("harbor_gate", "s1")])

    async def test_character_creation_uses_injected_creation_policy_defaults(self):
        service = GameActionService(
            creation_policy=GameActionCreationPolicy(
                default_character_archetype="scout",
                default_establish_relationships=False,
                default_creation_context="policy context",
                id_space_replacement="-",
            ),
            effect_policy=GameActionEffectPolicy(
                effect_type_key="effect",
                create_character_effect_type="spawn_character",
                create_character_name_key="label",
                create_character_target_character_id_key="actor_id",
                create_character_archetype_key="role",
                create_character_player_id_key="owner",
                create_character_location_id_key="place",
                create_character_context_key="brief",
                create_character_establish_relationships_key="link_relationships",
            ),
            output_policy=GameActionOutputPolicy(
                observation_type_key="kind",
                creation_plan_observation_type="plan",
                creation_plan_entity_key="entity_kind",
                creation_plan_name_key="label",
                creation_plan_location_id_key="place",
                spawned_event_type_key="event_kind",
                planned_spawn_event_type="spawn_plan",
                planned_spawn_entity_key="entity_kind",
                planned_spawn_name_key="label",
                planned_spawn_location_id_key="place",
                followup_type_key="action",
                followup_reason_key="because",
                followup_target_character_id_key="actor",
                followup_target_character_name_key="actor_name",
            )
        )
        intent = IntentClassification(
            input_text="create Night Watcher",
            action_type="creation",
            intent="character_creation",
            confidence=95,
        )

        result = await service.execute(
            intent=intent,
            session_id="s1",
            player_id="p1",
            world_service=CurrentLocationWorld(),
            character_service=StubCharacterService(),
            memory_service=object(),
        )

        self.assertTrue(result.handled)
        self.assertEqual(result.metadata["target_character"], "Night Watcher")
        self.assertEqual(result.metadata["target_character_id"], "night-watcher")
        self.assertEqual(result.metadata["archetype"], "scout")
        self.assertEqual(result.metadata["context"], "policy context 当前地点已有角色: 无")
        self.assertFalse(result.metadata["establish_relationships"])
        create_effect = result.state_effects[0]
        observation = result.observations[0]
        spawned_event = result.spawned_events[0]
        dialogue_followup = result.followup_actions[0]
        status_followup = result.followup_actions[1]
        self.assertEqual(observation["kind"], "plan")
        self.assertEqual(observation["entity_kind"], "character")
        self.assertEqual(observation["label"], "Night Watcher")
        self.assertEqual(observation["place"], "town_square")
        self.assertEqual(spawned_event["event_kind"], "spawn_plan")
        self.assertEqual(spawned_event["entity_kind"], "character")
        self.assertEqual(spawned_event["label"], "Night Watcher")
        self.assertEqual(spawned_event["place"], "town_square")
        self.assertEqual(dialogue_followup["action"], "suggest_dialogue")
        self.assertEqual(dialogue_followup["actor"], "night-watcher")
        self.assertEqual(dialogue_followup["actor_name"], "Night Watcher")
        self.assertEqual(dialogue_followup["because"], "new_character_created")
        self.assertEqual(status_followup["action"], "suggest_status")
        self.assertEqual(status_followup["actor"], "night-watcher")
        self.assertEqual(status_followup["because"], "new_character_created")
        self.assertNotIn("type", observation)
        self.assertNotIn("entity", spawned_event)
        self.assertNotIn("type", dialogue_followup)
        self.assertNotIn("target_character_id", dialogue_followup)
        self.assertEqual(create_effect["effect"], "spawn_character")
        self.assertEqual(create_effect["label"], "Night Watcher")
        self.assertEqual(create_effect["actor_id"], "night-watcher")
        self.assertEqual(create_effect["role"], "scout")
        self.assertEqual(create_effect["owner"], "p1")
        self.assertEqual(create_effect["place"], "town_square")
        self.assertEqual(create_effect["brief"], "policy context 当前地点已有角色: 无")
        self.assertFalse(create_effect["link_relationships"])
        self.assertNotIn("type", create_effect)
        self.assertNotIn("target_character_id", create_effect)

    async def test_location_creation_uses_injected_creation_policy_ids(self):
        service = GameActionService(
            creation_policy=GameActionCreationPolicy(id_space_replacement="-"),
            effect_policy=GameActionEffectPolicy(
                effect_type_key="effect",
                create_location_effect_type="spawn_location",
                create_location_name_key="label",
                create_location_target_location_id_key="place_id",
                create_location_from_location_key="origin",
            ),
            output_policy=GameActionOutputPolicy(
                observation_type_key="kind",
                creation_plan_observation_type="plan",
                creation_plan_entity_key="entity_kind",
                creation_plan_name_key="label",
                creation_plan_from_location_key="origin",
                spawned_event_type_key="event_kind",
                planned_spawn_event_type="spawn_plan",
                planned_spawn_entity_key="entity_kind",
                planned_spawn_name_key="label",
                planned_spawn_from_location_key="origin",
                followup_type_key="action",
                followup_reason_key="because",
                followup_target_location_id_key="place",
                followup_target_location_name_key="label",
            )
        )
        intent = IntentClassification(
            input_text="create Hidden Garden",
            action_type="creation",
            intent="location_creation",
            confidence=95,
        )

        result = await service.execute(
            intent=intent,
            session_id="s1",
            player_id="p1",
            world_service=CurrentLocationWorld(),
            character_service=StubCharacterService(),
            memory_service=object(),
        )

        self.assertTrue(result.handled)
        self.assertEqual(result.metadata["target_location_id"], "hidden-garden")
        create_effect = result.state_effects[0]
        observation = result.observations[0]
        spawned_event = result.spawned_events[0]
        movement_followup = result.followup_actions[0]
        observation_followup = result.followup_actions[1]
        self.assertEqual(observation["kind"], "plan")
        self.assertEqual(observation["entity_kind"], "location")
        self.assertEqual(observation["label"], "Hidden Garden")
        self.assertEqual(observation["origin"], "town_square")
        self.assertEqual(spawned_event["event_kind"], "spawn_plan")
        self.assertEqual(spawned_event["entity_kind"], "location")
        self.assertEqual(spawned_event["label"], "Hidden Garden")
        self.assertEqual(spawned_event["origin"], "town_square")
        self.assertEqual(movement_followup["action"], "suggest_movement")
        self.assertEqual(movement_followup["place"], "hidden-garden")
        self.assertEqual(movement_followup["label"], "Hidden Garden")
        self.assertEqual(movement_followup["because"], "new_location_created")
        self.assertEqual(observation_followup["action"], "suggest_observation")
        self.assertEqual(observation_followup["because"], "after_location_creation")
        self.assertNotIn("type", observation)
        self.assertNotIn("entity", spawned_event)
        self.assertNotIn("type", movement_followup)
        self.assertNotIn("target_location_id", movement_followup)
        self.assertEqual(create_effect["effect"], "spawn_location")
        self.assertEqual(create_effect["label"], "Hidden Garden")
        self.assertEqual(create_effect["place_id"], "hidden-garden")
        self.assertEqual(create_effect["origin"], "town_square")
        self.assertNotIn("type", create_effect)
        self.assertNotIn("target_location_id", create_effect)

    async def test_dialogue_resolution_uses_injected_character_match_policy(self):
        strict_service = GameActionService(
            character_match_policy=CharacterMatchPolicy(
                confident_match_threshold=90,
                low_confidence_match_threshold=80,
            )
        )
        boosted_service = GameActionService(
            character_match_policy=CharacterMatchPolicy(
                input_contains_score_base=90,
                confident_match_threshold=90,
                low_confidence_match_threshold=80,
            )
        )
        intent = IntentClassification(
            input_text="hello",
            action_type="speech",
            intent="dialogue",
            confidence=95,
            target_character="Eld",
            metadata={"message": "hello"},
        )

        strict_result = await strict_service.execute(
            intent=intent,
            session_id="s1",
            player_id="p1",
            world_service=CurrentLocationWorld(),
            character_service=MatchingCharacterService(),
            memory_service=object(),
        )
        boosted_characters = MatchingCharacterService()
        boosted_result = await boosted_service.execute(
            intent=intent,
            session_id="s1",
            player_id="p1",
            world_service=CurrentLocationWorld(),
            character_service=boosted_characters,
            memory_service=object(),
        )

        self.assertFalse(strict_result.metadata["found"])
        self.assertIn("没有找到角色", strict_result.response)
        self.assertTrue(boosted_result.metadata["found"])
        self.assertEqual(boosted_result.metadata["target_character"], "elder")
        self.assertEqual(boosted_characters.last_response_request["character_id"], "elder")


if __name__ == "__main__":
    unittest.main()
