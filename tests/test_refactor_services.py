import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace


V2_ROOT = Path(__file__).resolve().parents[1]
if str(V2_ROOT) not in sys.path:
    sys.path.insert(0, str(V2_ROOT))

from app.services.event_log import EventLogService
from app.services.game_action import GameActionService
from app.services.game_mode import GameModeService
from app.agent.core import GameAgentResult
from app.services.action_plan import append_planned_tool_call, build_action_plan
from app.services.reaction_renderer import ReactionRenderer
from app.services.turn_pipeline import EffectApplier, TurnPipeline
from app.services.intent import IntentClassification, IntentService
from app.services.database_config import (
    default_sqlite_database_url,
    ensure_sqlite_parent_dir,
    resolve_database_url,
    safe_database_url,
)

DIRECTOR_IMPORT_ERROR = None
AGENT_CORE_IMPORT_ERROR = None

try:
    from app.services.director import DirectorService
except ModuleNotFoundError as exc:
    DirectorService = None
    DIRECTOR_IMPORT_ERROR = exc

try:
    from app.agent.core import determine_response_budget
except ModuleNotFoundError as exc:
    determine_response_budget = None
    AGENT_CORE_IMPORT_ERROR = exc


class StubLocation:
    id = "town_square"
    name = "Town Square"
    description = "A central plaza."
    connections = ["market"]
    atmosphere = "calm"


class StubWorld:
    def __init__(self):
        self.moved_to = None
        self.generated_locations = []
        self.db = SimpleNamespace(get_session_events=lambda session_id, limit=8: [])

    async def get_current_location(self, session_id):
        return StubLocation()

    async def get_location(self, session_id, location_id):
        return type("Location", (), {"id": location_id, "name": location_id, "description": "A connected place."})()

    async def generate_location(self, session_id, location_name_or_id):
        self.generated_locations.append((session_id, location_name_or_id))
        location_id = location_name_or_id.lower().replace(" ", "_")
        return type("Location", (), {"id": location_id, "name": location_name_or_id, "description": "Generated."})()

    def move_player(self, session_id, location_id):
        self.moved_to = location_id
        return True


class StubWorldWithoutLocation(StubWorld):
    async def get_current_location(self, session_id):
        return None


class MultiExitWorld(StubWorld):
    async def get_current_location(self, session_id):
        return type("Location", (), {
            "id": "town_square",
            "name": "Town Square",
            "description": "A central plaza.",
            "connections": ["market", "library", "blacksmith"],
            "atmosphere": "busy",
        })()


class StubCharacterDB:
    def get_session_characters(self, session_id):
        return []


class StubCharacterService:
    db = StubCharacterDB()

    def __init__(self):
        self.last_response_request = None
        self.character_lookup_calls = []
        self.generated_characters = []

    def get_nearby_characters(self, location_id, session_id):
        return [type("Character", (), {"id": "elder", "name": "Elder"})()]

    def get_character(self, character_id, session_id=None):
        self.character_lookup_calls.append((character_id, session_id))
        characters = {
            "elder": type("Character", (), {"id": "elder", "name": "Elder", "description": "A patient guide."})(),
            "merchant": type("Character", (), {"id": "merchant", "name": "Merchant", "description": "A local trader."})(),
        }
        return characters.get(character_id)

    def get_character_state(self, character_id, session_id):
        if character_id != "elder":
            return None
        emotion = type("Emotion", (), {"get_dominant_emotion": lambda self: "trust"})()
        return type("State", (), {"emotional_state": emotion, "current_goals": ["守护广场"]})()

    async def generate_character_response(self, character_id, player_input, session_id, context=None):
        self.last_response_request = {
            "character_id": character_id,
            "player_input": player_input,
            "session_id": session_id,
            "context": context or {},
        }
        return f"回应：{player_input}"

    async def generate_character(
        self,
        name,
        archetype="villager",
        session_id="default",
        player_id="player1",
        location_id=None,
        context="",
        establish_relationships=True,
    ):
        self.generated_characters.append({
            "name": name,
            "archetype": archetype,
            "session_id": session_id,
            "player_id": player_id,
            "location_id": location_id,
            "context": context,
            "establish_relationships": establish_relationships,
        })
        character_id = name.lower().replace(" ", "_")
        return type("Character", (), {
            "id": character_id,
            "name": name,
            "description": f"{archetype} generated at {location_id}",
        })()


class MultiNearbyCharacterService(StubCharacterService):
    def get_nearby_characters(self, location_id, session_id):
        return [
            type("Character", (), {"id": "elder", "name": "Elder"})(),
            type("Character", (), {"id": "merchant", "name": "Merchant"})(),
        ]


class StubMemoryService:
    def get_all_relationships(self, character_id, session_id):
        if character_id == "elder":
            return {
                "merchant": type("Relationship", (), {
                    "relationship_type": "ally",
                    "trust": 0.7,
                    "affection": 0.5,
                })()
            }
        return {}


class StubBeat:
    def __init__(self, beat_id="b1", done=False, conditions=None):
        self.id = beat_id
        self.title = "First Contact"
        self.description = "Talk to someone."
        self.completion_conditions = conditions or ["talk_to_npc"]
        self.is_completed = done


class StubScriptDB:
    def __init__(self):
        self.done = False
        self.saved = []
        self.metadata_updates = []

    def get_session_story_beats(self, session_id, include_completed=True):
        return [
            StubBeat(done=self.done),
            StubBeat("b2", done=False, conditions=["receive_quest"]),
        ]

    def save_story_event(self, **kwargs):
        self.saved.append(kwargs)
        return kwargs

    def update_session_metadata(self, session_id, updates):
        self.metadata_updates.append(updates)

    def get_session_events(self, session_id, limit=20):
        return []


class StubOutlineDB(StubScriptDB):
    def __init__(self):
        super().__init__()
        self.saved_beats = []

    def get_session_story_beats(self, session_id, include_completed=True):
        return []

    def save_story_beat(self, **kwargs):
        self.saved_beats.append(kwargs)
        return type(
            "BeatRow",
            (),
            {
                "id": kwargs.get("title", "beat").lower().replace(" ", "_"),
                "session_id": kwargs["session_id"],
                "title": kwargs["title"],
                "description": kwargs["description"],
                "beat_type": kwargs["beat_type"],
                "is_completed": kwargs.get("is_completed", False),
                "triggered_at": None,
                "completion_conditions": kwargs["completion_conditions"],
            },
        )()


class StubDirector:
    def __init__(self, db):
        self.db = db

    def get_current_beats(self, session_id):
        return [StubBeat()]

    def complete_beat(self, session_id, beat_id):
        self.db.done = True
        return StubBeat(done=True)


class EventRow:
    def __init__(self, index, event_type, description, story_data, involved):
        self.id = str(index)
        self.session_id = "s1"
        self.event_type = event_type
        self.description = description
        self.location_id = None
        self.story_data = story_data
        self.involved_character_ids = involved
        self.created_at = datetime(2026, 1, 1) + timedelta(seconds=index)


class ReplayDB:
    def get_session_events(self, session_id, limit=100):
        rows = [
            EventRow(
                1,
                "player_action",
                "观察",
                {
                    "schema": "game_event.v1",
                    "intent": {"intent": "observation"},
                    "game_mode_plan": {"mode": "free"},
                    "event_source": "p1",
                },
                ["p1"],
            ),
            EventRow(
                2,
                "npc_action",
                "你观察四周",
                {
                    "schema": "game_event.v1",
                    "mode_update": {"mode": "free"},
                    "action_plan": {
                        "intent": "observation",
                        "tool_call_sequence": [{"order": 1, "tool_name": "get_world_state"}],
                    },
                    "game_action_result": {"action": "observation", "handled": True},
                    "event_source": "dungeon_master",
                },
                ["dungeon_master"],
            ),
            EventRow(
                3,
                "world_event",
                "风吹过广场",
                {
                    "schema": "game_event.v1",
                    "kind": "world_change",
                    "event_source": "world",
                },
                ["world"],
            ),
        ]
        return list(reversed(rows))


class MutableReplayDB:
    def __init__(self):
        self.rows = [
            EventRow(3, "world_event", "第三", {"event_source": "world"}, ["world"]),
            EventRow(2, "npc_action", "第二", {"event_source": "dungeon_master"}, ["dungeon_master"]),
            EventRow(1, "player_action", "第一", {"event_source": "p1"}, ["p1"]),
        ]

    def get_session_events(self, session_id, limit=100):
        return self.rows


class IntentServiceTests(unittest.IsolatedAsyncioTestCase):
    async def test_classifies_observation_movement_dialogue_and_guidance(self):
        service = IntentService()
        world = StubWorld()
        characters = StubCharacterService()

        cases = [
            ("观察周围", "observation", None, None),
            ("前往 market", "movement", "market", None),
            ("和 Elder 说你好", "dialogue", None, "elder"),
            ("我该做什么", "guidance_request", None, None),
        ]

        for text, intent, target_location, target_character in cases:
            with self.subTest(text=text):
                result = await service.classify(text, "s1", "p1", world, characters)
                self.assertEqual(result.intent, intent)
                self.assertEqual(result.target_location, target_location)
                self.assertEqual(result.target_character, target_character)

    async def test_dialogue_with_contextual_here_is_not_classified_as_movement(self):
        service = IntentService()
        world = StubWorld()
        characters = StubCharacterService()

        result = await service.classify(
            "与莉涅丝交谈：你似乎知道我为什么会来到这里？",
            "s1",
            "p1",
            world,
            characters,
        )

        self.assertEqual(result.intent, "dialogue")
        self.assertIsNone(result.target_location)

    async def test_status_and_relationship_queries_use_single_nearby_character(self):
        service = IntentService()
        world = StubWorld()
        characters = StubCharacterService()

        status = await service.classify("查看他的状态", "s1", "p1", world, characters)
        relationship = await service.classify("我们关系如何", "s1", "p1", world, characters)

        self.assertEqual(status.intent, "character_status")
        self.assertEqual(status.target_character, "elder")
        self.assertIn("implicit_nearby_target", status.contextual_hints)
        self.assertEqual(relationship.intent, "relationship_query")
        self.assertEqual(relationship.target_character, "elder")
        self.assertIn("implicit_nearby_target", relationship.contextual_hints)

    async def test_status_query_does_not_guess_when_multiple_characters_are_nearby(self):
        service = IntentService()
        result = await service.classify(
            "查看他的状态",
            "s1",
            "p1",
            StubWorld(),
            MultiNearbyCharacterService(),
        )

        self.assertEqual(result.intent, "character_status")
        self.assertIsNone(result.target_character)
        self.assertIn("ambiguous_character_target", result.contextual_hints)

    async def test_extracts_explicit_creation_targets_with_high_confidence(self):
        service = IntentService()
        world = StubWorld()
        characters = StubCharacterService()

        character_result = await service.classify("创建一位守夜人", "s1", "p1", world, characters)
        location_result = await service.classify("建造一处钟楼", "s1", "p1", world, characters)

        self.assertEqual(character_result.intent, "character_creation")
        self.assertEqual(character_result.target_character, "守夜人")
        self.assertGreaterEqual(character_result.confidence, 85)
        self.assertEqual(location_result.intent, "location_creation")
        self.assertEqual(location_result.target_location, "钟楼")
        self.assertGreaterEqual(location_result.confidence, 85)

    async def test_empty_input_is_classified_as_system_query_with_empty_hint(self):
        service = IntentService()
        result = await service.classify("   ", "s1", "p1", StubWorld(), StubCharacterService())

        self.assertEqual(result.intent, "empty_input")
        self.assertTrue(result.is_system_query)
        self.assertIn("empty", result.contextual_hints)

    async def test_numeric_menu_selection_uses_recent_session_options(self):
        service = IntentService()
        world = StubWorld()
        world.db = SimpleNamespace(
            get_session_events=lambda session_id, limit=8: [
                SimpleNamespace(
                    event_type="npc_action",
                    description="1. 继续问缇雅新人委托在哪里\n2. 询问莉薇娅更具体的路线\n3. 先确认广场附近的可用出口与地点",
                )
            ]
        )

        result = await service.classify("1", "s1", "p1", world, StubCharacterService())

        self.assertEqual(result.intent, "menu_selection")
        self.assertEqual(result.metadata["selection_number"], 1)
        self.assertEqual(result.metadata["resolved_input"], "继续问缇雅新人委托在哪里")

    async def test_numeric_menu_selection_prefers_structured_followup_actions(self):
        service = IntentService()
        world = StubWorld()
        world.db = SimpleNamespace(
            get_session_events=lambda session_id, limit=8: [
                SimpleNamespace(
                    event_type="npc_action",
                    description="1. 旧文本不应优先\n2. 旧文本也不应优先",
                    story_data={
                        "game_action_result": {
                            "followup_actions": [
                                {"type": "suggest_dialogue", "target_character_id": "elder", "target_character_name": "Elder"},
                                {"type": "suggest_movement", "target_location_id": "market", "target_location_name": "Market"},
                            ]
                        }
                    },
                )
            ]
        )

        result = await service.classify("2", "s1", "p1", world, StubCharacterService())

        self.assertEqual(result.intent, "menu_selection")
        self.assertEqual(result.metadata["resolved_input"], "前往Market")
        self.assertEqual(result.metadata["selected_option"]["source"], "structured_followup")
        self.assertEqual(
            result.metadata["selected_option"]["action"]["target_location_id"],
            "market",
        )

    async def test_compound_input_uses_first_action_as_primary_intent(self):
        service = IntentService()
        result = await service.classify(
            "前往 market，然后观察周围",
            "s1",
            "p1",
            StubWorld(),
            StubCharacterService(),
        )

        self.assertEqual(result.intent, "movement")
        self.assertEqual(result.target_location, "market")
        self.assertTrue(result.is_compound_action)
        self.assertEqual([action.intent for action in result.sub_actions], ["movement", "observation"])


class PlayerTurnFlowTests(unittest.IsolatedAsyncioTestCase):
    async def test_menu_selection_is_reclassified_before_mode_planning(self):
        from unittest.mock import AsyncMock, patch
        from app.main import classify_player_intent_and_mode

        world = StubWorld()
        world.db = SimpleNamespace(
            get_session_events=lambda session_id, limit=8: [
                SimpleNamespace(
                    event_type="npc_action",
                    description="1. 继续问Elder新人委托在哪里\n2. 前往market\n3. 观察周围",
                )
            ]
        )

        with patch("app.main.send_pipeline_update", new=AsyncMock()):
            intent, _mode_service, mode_plan = await classify_player_intent_and_mode(
                ws=object(),
                input_text="1",
                session_id="s1",
                player_id="p1",
                game_session=SimpleNamespace(game_mode="guided", session_metadata={}),
                world_service=world,
                character_service=StubCharacterService(),
            )

        self.assertEqual(intent.intent, "dialogue")
        self.assertEqual(intent.input_text, "继续问Elder新人委托在哪里")
        self.assertEqual(intent.target_character, "elder")
        self.assertTrue(intent.metadata["resolved_from_menu_selection"])
        self.assertEqual(intent.metadata["original_input"], "1")
        self.assertEqual(intent.metadata["selection_number"], 1)
        self.assertEqual(mode_plan.metadata["intent"], "dialogue")

    async def test_structured_menu_selection_overrides_reclassified_target(self):
        from unittest.mock import AsyncMock, patch
        from app.main import classify_player_intent_and_mode

        world = StubWorld()
        world.db = SimpleNamespace(
            get_session_events=lambda session_id, limit=8: [
                SimpleNamespace(
                    event_type="npc_action",
                    description="1. 前往北门",
                    story_data={
                        "game_action_result": {
                            "followup_actions": [
                                {
                                    "type": "suggest_movement",
                                    "target_location_id": "secret_gate",
                                    "target_location_name": "北门",
                                },
                            ],
                        },
                    },
                )
            ]
        )

        with patch("app.main.send_pipeline_update", new=AsyncMock()):
            intent, _mode_service, mode_plan = await classify_player_intent_and_mode(
                ws=object(),
                input_text="1",
                session_id="s1",
                player_id="p1",
                game_session=SimpleNamespace(game_mode="guided", session_metadata={}),
                world_service=world,
                character_service=StubCharacterService(),
            )

        self.assertEqual(intent.intent, "movement")
        self.assertEqual(intent.target_location, "secret_gate")
        self.assertIn("structured_menu_action", intent.contextual_hints)
        self.assertEqual(mode_plan.metadata["intent"], "movement")


class GameActionServiceTests(unittest.IsolatedAsyncioTestCase):
    async def test_low_confidence_intent_is_not_executed(self):
        service = GameActionService()
        intent = IntentClassification(
            input_text="可能去哪里",
            action_type="action",
            intent="movement",
            confidence=45,
            target_location="market",
        )

        result = await service.execute(
            intent=intent,
            session_id="s1",
            player_id="p1",
            world_service=StubWorld(),
            character_service=StubCharacterService(),
            memory_service=StubMemoryService(),
        )

        self.assertFalse(result.handled)
        self.assertEqual(result.metadata["reason"], "missing_or_low_confidence_intent")

    async def test_system_help_offers_playable_next_steps(self):
        service = GameActionService()
        intent = IntentClassification(
            input_text="怎么玩",
            action_type="system_query",
            intent="system_help",
            confidence=95,
        )

        result = await service.execute(
            intent=intent,
            session_id="s1",
            player_id="p1",
            world_service=StubWorld(),
            character_service=StubCharacterService(),
            memory_service=StubMemoryService(),
        )

        self.assertTrue(result.handled)
        self.assertEqual(result.action, "system_help")
        self.assertEqual(result.followup_actions[0]["type"], "suggest_observation")
        self.assertEqual(result.followup_actions[1]["type"], "suggest_guidance")

    async def test_executes_observation_without_agent(self):
        service = GameActionService()
        intent = IntentClassification(
            input_text="观察周围",
            action_type="action",
            intent="observation",
            confidence=90,
        )

        result = await service.execute(
            intent=intent,
            session_id="s1",
            player_id="p1",
            world_service=StubWorld(),
            character_service=StubCharacterService(),
            memory_service=StubMemoryService(),
        )

        self.assertTrue(result.handled)
        self.assertEqual(result.action, "observation")
        self.assertIn("Town Square", result.response)
        self.assertIn("Elder", result.response)
        self.assertEqual(result.followup_actions[0]["type"], "suggest_dialogue")
        self.assertEqual(result.followup_actions[0]["target_character_name"], "Elder")
        self.assertEqual(result.followup_actions[1]["type"], "suggest_movement")
        self.assertEqual(result.followup_actions[2]["type"], "suggest_guidance")

    async def test_observation_offers_multiple_nearby_characters_and_exits(self):
        service = GameActionService()
        intent = IntentClassification(
            input_text="观察周围",
            action_type="action",
            intent="observation",
            confidence=90,
        )

        result = await service.execute(
            intent=intent,
            session_id="s1",
            player_id="p1",
            world_service=MultiExitWorld(),
            character_service=MultiNearbyCharacterService(),
            memory_service=StubMemoryService(),
        )

        self.assertEqual(
            [action["type"] for action in result.followup_actions[:4]],
            ["suggest_dialogue", "suggest_dialogue", "suggest_movement", "suggest_movement"],
        )
        self.assertEqual(result.followup_actions[0]["target_character_id"], "elder")
        self.assertEqual(result.followup_actions[1]["target_character_id"], "merchant")
        self.assertEqual(result.followup_actions[2]["target_location_id"], "market")
        self.assertEqual(result.followup_actions[3]["target_location_id"], "library")

    async def test_executes_movement_as_state_effect_without_updating_world(self):
        world = StubWorld()
        service = GameActionService()
        intent = IntentClassification(
            input_text="前往 market",
            action_type="action",
            intent="movement",
            confidence=90,
            target_location="market",
        )

        result = await service.execute(
            intent=intent,
            session_id="s1",
            player_id="p1",
            world_service=world,
            character_service=StubCharacterService(),
            memory_service=StubMemoryService(),
        )

        self.assertTrue(result.handled)
        self.assertEqual(result.action, "movement")
        self.assertIsNone(world.moved_to)
        self.assertIn("A connected place", result.response)
        self.assertTrue(result.metadata["success"])
        self.assertEqual(result.response_fragment, result.response)
        self.assertEqual(result.observations[0]["type"], "location_preview")
        self.assertEqual(result.state_effects[0]["type"], "move_player")
        self.assertEqual(result.state_effects[0]["target_location_id"], "market")
        self.assertEqual(result.followup_actions[0]["type"], "suggest_observation")

    async def test_compound_action_preserves_remaining_steps_as_followups(self):
        service = GameActionService()
        intent = await IntentService().classify(
            "前往 market，然后观察周围",
            "s1",
            "p1",
            StubWorld(),
            StubCharacterService(),
        )

        result = await service.execute(
            intent=intent,
            session_id="s1",
            player_id="p1",
            world_service=StubWorld(),
            character_service=StubCharacterService(),
            memory_service=StubMemoryService(),
        )

        self.assertTrue(result.handled)
        self.assertEqual(result.action, "movement")
        self.assertEqual(result.followup_actions[0]["type"], "continue_sub_action")
        self.assertEqual(result.followup_actions[0]["text"], "观察周围")

    async def test_executes_dialogue_with_resolved_character(self):
        characters = StubCharacterService()
        service = GameActionService()
        intent = IntentClassification(
            input_text="你好",
            action_type="speech",
            intent="dialogue",
            confidence=90,
            target_character="Elder",
            is_direct_speech=True,
            metadata={"message": "你好"},
        )

        result = await service.execute(
            intent=intent,
            session_id="s1",
            player_id="p1",
            world_service=StubWorld(),
            character_service=characters,
            memory_service=StubMemoryService(),
        )

        self.assertTrue(result.handled)
        self.assertEqual(result.action, "dialogue")
        self.assertIn("Elder", result.response)
        self.assertEqual(characters.last_response_request["character_id"], "elder")
        self.assertEqual(characters.last_response_request["player_input"], "你好")
        self.assertEqual(result.metadata["target_character"], "elder")

    async def test_dialogue_reports_nearby_characters_when_target_missing(self):
        service = GameActionService()
        intent = IntentClassification(
            input_text="你好",
            action_type="speech",
            intent="dialogue",
            confidence=90,
            target_character="Ghost",
            is_direct_speech=True,
        )

        result = await service.execute(
            intent=intent,
            session_id="s1",
            player_id="p1",
            world_service=StubWorld(),
            character_service=StubCharacterService(),
            memory_service=StubMemoryService(),
        )

        self.assertTrue(result.handled)
        self.assertEqual(result.action, "dialogue")
        self.assertIn("没有找到角色", result.response)
        self.assertIn("Elder", result.response)
        self.assertFalse(result.metadata["found"])

    async def test_executes_character_creation_when_mode_allows(self):
        service = GameActionService()
        intent = IntentClassification(
            input_text="创建守夜人",
            action_type="creation",
            intent="character_creation",
            confidence=95,
            target_character="守夜人",
            metadata={"archetype": "guard", "context": "钟楼附近"},
        )

        result = await service.execute(
            intent=intent,
            session_id="s1",
            player_id="p1",
            world_service=StubWorld(),
            character_service=StubCharacterService(),
            memory_service=StubMemoryService(),
        )

        self.assertTrue(result.handled)
        self.assertEqual(result.action, "character_creation")
        self.assertTrue(result.metadata["created"])
        self.assertEqual(result.metadata["target_character"], "守夜人")
        self.assertIn("新角色创建计划已确认", result.response)
        self.assertEqual(result.observations[0]["type"], "creation_plan")
        self.assertEqual(result.state_effects[0]["type"], "create_character")
        self.assertEqual(result.state_effects[0]["name"], "守夜人")
        self.assertEqual(result.spawned_events[0]["entity"], "character")
        self.assertEqual(result.followup_actions[0]["type"], "suggest_dialogue")
        self.assertEqual(result.followup_actions[0]["target_character_id"], "守夜人")
        self.assertEqual(result.followup_actions[0]["reason"], "new_character_created")
        self.assertEqual(result.followup_actions[1]["type"], "suggest_status")

    async def test_character_creation_falls_back_when_current_location_is_missing(self):
        service = GameActionService()
        intent = IntentClassification(
            input_text="创建守夜人",
            action_type="creation",
            intent="character_creation",
            confidence=95,
            target_character="守夜人",
        )

        result = await service.execute(
            intent=intent,
            session_id="s1",
            player_id="p1",
            world_service=StubWorldWithoutLocation(),
            character_service=StubCharacterService(),
            memory_service=StubMemoryService(),
        )

        self.assertTrue(result.handled)
        self.assertEqual(result.metadata["location_id"], "town_square")
        self.assertIn("附近", result.response)

    async def test_character_creation_respects_mode_restriction(self):
        service = GameActionService()
        intent = IntentClassification(
            input_text="创建守夜人",
            action_type="creation",
            intent="character_creation",
            confidence=95,
            target_character="守夜人",
        )
        locked_plan = type("Plan", (), {"allow_dynamic_creation": False, "mode": "script"})()

        result = await service.execute(
            intent=intent,
            session_id="s1",
            player_id="p1",
            world_service=StubWorld(),
            character_service=StubCharacterService(),
            memory_service=StubMemoryService(),
            game_mode_plan=locked_plan,
        )

        self.assertTrue(result.handled)
        self.assertFalse(result.metadata["allowed"])
        self.assertIn("限制动态创建新角色", result.response)

    async def test_executes_location_creation_when_mode_allows(self):
        service = GameActionService()
        intent = IntentClassification(
            input_text="创建钟楼",
            action_type="creation",
            intent="location_creation",
            confidence=95,
            target_location="钟楼",
        )

        result = await service.execute(
            intent=intent,
            session_id="s1",
            player_id="p1",
            world_service=StubWorld(),
            character_service=StubCharacterService(),
            memory_service=StubMemoryService(),
        )

        self.assertTrue(result.handled)
        self.assertEqual(result.action, "location_creation")
        self.assertTrue(result.metadata["created"])
        self.assertEqual(result.metadata["target_location"], "钟楼")
        self.assertIn("新地点创建计划已确认", result.response)
        self.assertEqual(result.observations[0]["entity"], "location")
        self.assertEqual(result.state_effects[0]["type"], "create_location")
        self.assertEqual(result.state_effects[0]["name"], "钟楼")
        self.assertEqual(result.spawned_events[0]["type"], "planned_spawn")
        self.assertEqual(result.followup_actions[0]["type"], "suggest_movement")
        self.assertEqual(result.followup_actions[0]["target_location_id"], "钟楼")
        self.assertEqual(result.followup_actions[0]["reason"], "new_location_created")
        self.assertEqual(result.followup_actions[1]["type"], "suggest_observation")

    async def test_executes_character_status_without_agent(self):
        service = GameActionService()
        intent = IntentClassification(
            input_text="查看 Elder 状态",
            action_type="query",
            intent="character_status",
            confidence=90,
            target_character="elder",
        )

        result = await service.execute(
            intent=intent,
            session_id="s1",
            player_id="p1",
            world_service=StubWorld(),
            character_service=StubCharacterService(),
            memory_service=StubMemoryService(),
        )

        self.assertTrue(result.handled)
        self.assertEqual(result.action, "character_status")
        self.assertIn("当前主要情绪：trust", result.response)
        self.assertIn("守护广场", result.response)

    async def test_character_status_handles_missing_character_cleanly(self):
        service = GameActionService()
        intent = IntentClassification(
            input_text="查看 Ghost 状态",
            action_type="query",
            intent="character_status",
            confidence=90,
            target_character="ghost",
        )

        result = await service.execute(
            intent=intent,
            session_id="s1",
            player_id="p1",
            world_service=StubWorld(),
            character_service=StubCharacterService(),
            memory_service=StubMemoryService(),
        )

        self.assertTrue(result.handled)
        self.assertIn("没有找到角色", result.response)
        self.assertFalse(result.metadata["found"])

    async def test_character_status_without_target_returns_character_choices(self):
        service = GameActionService()
        intent = IntentClassification(
            input_text="查看他的状态",
            action_type="query",
            intent="character_status",
            confidence=80,
            metadata={
                "nearby_characters": [
                    {"id": "elder", "name": "Elder"},
                    {"id": "merchant", "name": "Merchant"},
                ]
            },
        )

        result = await service.execute(
            intent=intent,
            session_id="s1",
            player_id="p1",
            world_service=StubWorld(),
            character_service=StubCharacterService(),
            memory_service=StubMemoryService(),
        )

        self.assertTrue(result.handled)
        self.assertEqual(result.metadata["reason"], "missing_target")
        self.assertEqual(result.followup_actions[0]["type"], "suggest_status")
        self.assertEqual(result.followup_actions[0]["target_character_id"], "elder")

    async def test_executes_relationship_query_without_llm(self):
        service = GameActionService()
        characters = StubCharacterService()
        intent = IntentClassification(
            input_text="查看 Elder 的关系",
            action_type="query",
            intent="relationship_query",
            confidence=90,
            target_character="elder",
        )

        result = await service.execute(
            intent=intent,
            session_id="s1",
            player_id="p1",
            world_service=StubWorld(),
            character_service=characters,
            memory_service=StubMemoryService(),
        )

        self.assertTrue(result.handled)
        self.assertEqual(result.action, "relationship_query")
        self.assertIn("Merchant", result.response)
        self.assertEqual(result.metadata["relationship_count"], 1)
        self.assertIn(("elder", "s1"), characters.character_lookup_calls)
        self.assertIn(("merchant", "s1"), characters.character_lookup_calls)

    async def test_relationship_query_without_target_returns_relationship_choices(self):
        service = GameActionService()
        intent = IntentClassification(
            input_text="关系如何",
            action_type="query",
            intent="relationship_query",
            confidence=80,
            metadata={
                "nearby_characters": [
                    {"id": "elder", "name": "Elder"},
                    {"id": "merchant", "name": "Merchant"},
                ]
            },
        )

        result = await service.execute(
            intent=intent,
            session_id="s1",
            player_id="p1",
            world_service=StubWorld(),
            character_service=StubCharacterService(),
            memory_service=StubMemoryService(),
        )

        self.assertTrue(result.handled)
        self.assertEqual(result.metadata["reason"], "missing_target")
        self.assertEqual(result.followup_actions[0]["type"], "suggest_relationship")
        self.assertEqual(result.followup_actions[0]["target_character_id"], "elder")

    async def test_character_status_uses_session_scoped_character_lookup(self):
        service = GameActionService()
        characters = StubCharacterService()
        intent = IntentClassification(
            input_text="查看 Elder 状态",
            action_type="query",
            intent="character_status",
            confidence=90,
            target_character="elder",
        )

        result = await service.execute(
            intent=intent,
            session_id="s1",
            player_id="p1",
            world_service=StubWorld(),
            character_service=characters,
            memory_service=StubMemoryService(),
        )

        self.assertTrue(result.handled)
        self.assertIn(("elder", "s1"), characters.character_lookup_calls)

    async def test_effect_applier_is_single_write_boundary_for_state_effects(self):
        world = StubWorld()
        characters = StubCharacterService()
        applier = EffectApplier()

        applied = await applier.apply(
            session_id="s1",
            effects=[
                {"type": "move_player", "target_location_id": "market"},
                {
                    "type": "create_character",
                    "name": "守夜人",
                    "archetype": "guard",
                    "player_id": "p1",
                    "location_id": "town_square",
                    "context": "钟楼附近",
                    "establish_relationships": False,
                },
                {"type": "create_location", "name": "钟楼"},
            ],
            world_service=world,
            character_service=characters,
        )

        self.assertEqual(world.moved_to, "market")
        self.assertEqual(world.generated_locations, [("s1", "钟楼")])
        self.assertEqual(characters.generated_characters[0]["name"], "守夜人")
        self.assertEqual(characters.generated_characters[0]["location_id"], "town_square")
        self.assertEqual([effect["type"] for effect in applied], [
            "move_player",
            "create_character",
            "create_location",
        ])
        self.assertEqual(applied[1]["character_id"], "守夜人")
        self.assertEqual(applied[2]["target_location_id"], "钟楼")

    async def test_effect_applier_commits_turn_event_log_effects_in_order(self):
        class EventLog:
            def __init__(self):
                self.calls = []

            def record_player_action(self, **kwargs):
                self.calls.append(("player", kwargs))

            def record_npc_response(self, **kwargs):
                self.calls.append(("npc", kwargs))

            def record_action_world_effect(self, **kwargs):
                self.calls.append(("action_world", kwargs))
                return {"description": "世界变化"}

            def record_world_change(self, **kwargs):
                self.calls.append(("world", kwargs))
                return {"description": kwargs["description"]}

        event_log = EventLog()
        applier = EffectApplier()

        applied = await applier.apply(
            session_id="s1",
            effects=[
                {"type": "record_player_action", "player_id": "p1", "input_text": "观察"},
                {"type": "move_player", "target_location_id": "market"},
                {"type": "record_npc_response", "response": "你前往市场", "thought": "hidden"},
                {
                    "type": "record_action_world_effect",
                    "game_action_result": {"action": "movement", "metadata": {"success": True}},
                },
                {
                    "type": "record_world_change",
                    "description": "导演事件",
                    "source": "director",
                    "payload": {"kind": "director_world_event"},
                },
            ],
            world_service=StubWorld(),
            character_service=StubCharacterService(),
            event_log_service=event_log,
        )

        self.assertEqual([name for name, _ in event_log.calls], [
            "player",
            "npc",
            "action_world",
            "world",
        ])
        self.assertEqual([effect["type"] for effect in applied], [
            "record_player_action",
            "move_player",
            "record_npc_response",
            "record_action_world_effect",
            "record_world_change",
        ])

    async def test_effect_applier_commits_dialogue_memory_and_state_effects(self):
        class Memory:
            def __init__(self):
                self.stored = []

            def store_memory(self, **kwargs):
                self.stored.append(kwargs)

        class CharacterDB:
            def __init__(self):
                self.saved_states = []

            def save_character_state(self, **kwargs):
                self.saved_states.append(kwargs)

        class Characters:
            def __init__(self):
                self.memory_service = Memory()
                self.db = CharacterDB()

            def get_character_state(self, character_id, session_id):
                emotion = SimpleNamespace(dict=lambda: {"trust": 0.5})
                return SimpleNamespace(
                    emotional_state=emotion,
                    current_goals=["守住秘密"],
                    last_action="等待",
                    last_spoken="旧话",
                )

        characters = Characters()
        applier = EffectApplier()

        applied = await applier.apply(
            session_id="s1",
            effects=[
                {
                    "type": "store_memory",
                    "character_id": "watcher",
                    "content": "玩家说: 你好。我回答了: 你好。",
                    "memory_type": "episodic",
                    "importance": 0.4,
                    "tags": ["conversation", "player"],
                },
                {
                    "type": "save_character_state",
                    "character_id": "watcher",
                    "last_spoken": "你好。",
                },
            ],
            world_service=StubWorld(),
            character_service=characters,
        )

        self.assertEqual([effect["type"] for effect in applied], ["store_memory", "save_character_state"])
        self.assertEqual(characters.memory_service.stored[0]["session_id"], "s1")
        self.assertEqual(characters.memory_service.stored[0]["character_id"], "watcher")
        self.assertEqual(characters.db.saved_states[0]["last_spoken"], "你好。")
        self.assertEqual(characters.db.saved_states[0]["current_goals"], ["守住秘密"])

    async def test_effect_applier_commits_mode_update_effect(self):
        class ModeService:
            def __init__(self):
                self.calls = []

            def apply_turn_result(self, **kwargs):
                self.calls.append(kwargs)
                return {"mode": "free", "persisted": kwargs["persist"]}

        mode_service = ModeService()
        applier = EffectApplier()

        applied = await applier.apply(
            session_id="s1",
            effects=[
                {
                    "type": "apply_mode_update",
                    "game_mode_service": mode_service,
                    "plan": "plan",
                    "intent": "intent",
                    "input_text": "观察",
                    "director_service": "director",
                    "db": "db",
                }
            ],
            world_service=StubWorld(),
            character_service=StubCharacterService(),
            event_log_service=object(),
        )

        self.assertEqual(mode_service.calls[0]["session_id"], "s1")
        self.assertTrue(mode_service.calls[0]["persist"])
        self.assertEqual(applied[0]["mode_update"], {"mode": "free", "persisted": True})

    async def test_effect_applier_commits_director_intervention_effect(self):
        class DB:
            def __init__(self):
                self.saved = []

            def save_intervention(self, **kwargs):
                self.saved.append(kwargs)
                return SimpleNamespace(id="i1")

        db = DB()
        world = SimpleNamespace(db=db)

        applied = await EffectApplier().apply(
            session_id="s1",
            effects=[
                {
                    "type": "save_director_intervention",
                    "intervention": {
                        "intervention_type": "hint",
                        "content": "钟楼传来一声轻响。",
                        "effectiveness": 0.7,
                    },
                    "reason": "pacing",
                }
            ],
            world_service=world,
            character_service=StubCharacterService(),
        )

        self.assertEqual(applied[0]["intervention_id"], "i1")
        self.assertEqual(db.saved[0]["session_id"], "s1")
        self.assertEqual(db.saved[0]["intervention_type"], "hint")

    async def test_turn_pipeline_renders_visible_reaction_before_commit(self):
        class EventLog:
            def __init__(self):
                self.npc_response = None
                self.action_plan = None

            def record_player_action(self, **kwargs):
                return kwargs

            def record_npc_response(self, **kwargs):
                self.npc_response = kwargs["response"]
                self.action_plan = kwargs["action_plan"]

            def record_action_world_effect(self, **kwargs):
                return None

        async def fake_process(_input_text, _context):
            return GameAgentResult(
                response="raw agent text",
                thought="hidden",
                tools_used=["game_action_observation"],
                action_plan={
                    "intent": "observation",
                    "tool_call_sequence": [{"order": 1, "tool_name": "get_world_state"}],
                },
                game_action_result={
                    "handled": True,
                    "action": "observation",
                    "response": "fallback response",
                    "response_fragment": "rendered fragment",
                    "tools_used": ["game_action_observation"],
                    "metadata": {},
                    "observations": [{"type": "scene"}],
                    "state_effects": [],
                    "spawned_events": [],
                    "followup_actions": [],
                },
            )

        event_log = EventLog()
        context = SimpleNamespace(
            session_id="s1",
            player_id="p1",
            intent=None,
            game_mode_plan=None,
            pending_state_effects=[],
        )
        mode_update = SimpleNamespace(response_suffix="\n\nsuffix")

        result = await TurnPipeline().run(
            input_text="观察",
            context=context,
            world_service=StubWorld(),
            character_service=StubCharacterService(),
            event_log_service=event_log,
            mode_update=mode_update,
            process_func=fake_process,
        )

        self.assertEqual(result.agent_result.response, "rendered fragment\n\nsuffix")
        self.assertEqual(event_log.npc_response, "rendered fragment\n\nsuffix")
        self.assertEqual(event_log.action_plan["tool_call_sequence"][0]["tool_name"], "get_world_state")
        self.assertEqual(result.rendered_reaction.observations, [{"type": "scene"}])


class ActionPlanTests(unittest.TestCase):
    def test_builds_structured_plan_from_intent_and_appends_tool_calls(self):
        intent = IntentClassification(
            input_text="前往 market",
            action_type="action",
            intent="movement",
            confidence=90,
            target_location="market",
        )
        mode_plan = SimpleNamespace(mode="free", allow_dynamic_creation=True, story_adherence=0.1)

        plan = build_action_plan(intent, mode_plan, source="deterministic").model_dump()
        plan = append_planned_tool_call(
            plan,
            IntentClassification(
                input_text="观察",
                action_type="question",
                intent="observation",
                confidence=100,
            ),
            "get_world_state",
        )

        self.assertEqual(plan["intent"], "movement")
        self.assertEqual(plan["constraints"]["source"], "deterministic")
        self.assertEqual(plan["tool_call_sequence"][0]["tool_name"], "move_to")
        self.assertEqual(plan["tool_call_sequence"][0]["arguments"]["target_location"], "market")
        self.assertEqual(plan["tool_call_sequence"][1]["order"], 2)
        self.assertEqual(plan["tool_call_sequence"][1]["tool_name"], "get_world_state")


class ReactionRendererTests(unittest.TestCase):
    def test_renderer_uses_structured_fragment_and_mode_suffix_without_side_effects(self):
        renderer = ReactionRenderer()
        agent_result = SimpleNamespace(response="agent fallback")
        action_result = {
            "response_fragment": "工具片段",
            "observations": [{"type": "observation"}],
            "spawned_events": [{"type": "spawn"}],
            "followup_actions": [{"type": "followup"}],
        }
        mode_update = SimpleNamespace(response_suffix="\n\n模式提示")

        rendered = renderer.render(agent_result, action_result, mode_update)

        self.assertEqual(rendered.response, "工具片段\n\n模式提示")
        self.assertEqual(rendered.observations, [{"type": "observation"}])
        self.assertEqual(rendered.spawned_events, [{"type": "spawn"}])
        self.assertEqual(rendered.followup_actions, [{"type": "followup"}])

    def test_renderer_formats_known_followups_as_numbered_playable_options(self):
        renderer = ReactionRenderer()
        agent_result = SimpleNamespace(response="agent fallback")
        action_result = {
            "response_fragment": "你环顾四周。",
            "followup_actions": [
                {"type": "suggest_dialogue", "target_character_name": "Elder"},
                {"type": "suggest_movement", "target_location_name": "Market"},
                {"type": "suggest_guidance"},
                {"type": "suggest_relationship", "target_character_name": "Merchant"},
            ],
        }

        rendered = renderer.render(agent_result, action_result)

        self.assertIn("【可选行动】", rendered.response)
        self.assertIn("1. 与Elder交谈，获取更多线索", rendered.response)
        self.assertIn("2. 前往Market", rendered.response)
        self.assertIn("3. 查看当前剧情指引", rendered.response)
        self.assertIn("4. 查看Merchant的关系", rendered.response)

    def test_renderer_formats_compound_followup_with_original_action_text(self):
        renderer = ReactionRenderer()
        rendered = renderer.render(
            SimpleNamespace(response="agent fallback"),
            {
                "response_fragment": "你抵达市场。",
                "followup_actions": [
                    {"type": "continue_sub_action", "text": "观察周围", "intent": "observation"},
                ],
            },
        )

        self.assertIn("1. 观察周围", rendered.response)


class GameModeServiceTests(unittest.TestCase):
    def test_script_mode_allows_explicit_high_confidence_creation(self):
        service = GameModeService()
        intent = IntentClassification(
            input_text="创建一位守夜人",
            action_type="action",
            intent="character_creation",
            confidence=88,
            target_character="守夜人",
        )

        plan = service.plan_for("script", intent, {"story_outline": {}})

        self.assertTrue(plan.allow_dynamic_creation)

    def test_script_turn_completes_matching_beat_and_updates_progress(self):
        db = StubScriptDB()
        service = GameModeService()
        intent = IntentClassification(
            input_text="和 elder 说话",
            action_type="speech",
            intent="dialogue",
            confidence=90,
            target_character="elder",
        )
        plan = service.plan_for("script", intent, {"story_outline": {}})

        update = service.apply_turn_result(plan, intent, intent.input_text, "s1", StubDirector(db), db)

        self.assertEqual(update.completed_beat_ids, ["b1"])
        self.assertEqual(update.story_progress_percent, 50.0)
        self.assertLess(update.deviation_score, 0.1)
        self.assertTrue(db.metadata_updates)

    def test_script_turn_can_be_evaluated_without_persisting_mode_effects(self):
        db = StubScriptDB()
        director = StubDirector(db)
        service = GameModeService()
        intent = IntentClassification(
            input_text="和 elder 说话",
            action_type="speech",
            intent="dialogue",
            confidence=90,
            target_character="elder",
        )
        plan = service.plan_for("script", intent, {"story_outline": {}})

        update = service.apply_turn_result(
            plan,
            intent,
            intent.input_text,
            "s1",
            director,
            db,
            persist=False,
        )

        self.assertEqual(update.completed_beat_ids, ["b1"])
        self.assertFalse(db.done)
        self.assertEqual(db.saved, [])
        self.assertEqual(db.metadata_updates, [])

    def test_free_turn_records_world_change_as_event_envelope(self):
        class FreeEvent:
            event_type = "player_action"
            story_data = {"intent": {"intent": "movement"}}

        class FreeDB:
            def __init__(self):
                self.rows = []
                self.metadata_updates = []

            def get_session_events(self, session_id, limit=20):
                return [FreeEvent(), FreeEvent(), FreeEvent(), FreeEvent()]

            def save_story_event(self, **kwargs):
                self.rows.append(kwargs)
                return kwargs

            def update_session_metadata(self, session_id, updates):
                self.metadata_updates.append(updates)

        db = FreeDB()
        event_log = EventLogService(db)
        service = GameModeService()
        intent = IntentClassification(
            input_text="前往 market",
            action_type="action",
            intent="movement",
            confidence=90,
            target_location="market",
        )
        plan = service.plan_for("free", intent, {})

        update = service.apply_turn_result(plan, intent, intent.input_text, "s1", None, db, event_log)

        self.assertTrue(update.generated_event_descriptions)
        self.assertEqual(db.rows[0]["story_data"]["schema"], "game_event.v1")
        self.assertEqual(db.rows[0]["story_data"]["kind"], "world_change")
        self.assertEqual(db.rows[0]["story_data"]["event_source"], "world")

    def test_free_turn_can_be_evaluated_without_persisting_mode_effects(self):
        class FreeEvent:
            event_type = "player_action"
            story_data = {"intent": {"intent": "movement"}}

        class FreeDB:
            def __init__(self):
                self.rows = []
                self.metadata_updates = []

            def get_session_events(self, session_id, limit=20):
                return [FreeEvent(), FreeEvent(), FreeEvent(), FreeEvent()]

            def save_story_event(self, **kwargs):
                self.rows.append(kwargs)
                return kwargs

            def update_session_metadata(self, session_id, updates):
                self.metadata_updates.append(updates)

        db = FreeDB()
        service = GameModeService()
        intent = IntentClassification(
            input_text="前往 market",
            action_type="action",
            intent="movement",
            confidence=90,
            target_location="market",
        )
        plan = service.plan_for("free", intent, {})

        update = service.apply_turn_result(plan, intent, intent.input_text, "s1", None, db, persist=False)

        self.assertTrue(update.generated_event_descriptions)
        self.assertEqual(db.rows, [])
        self.assertEqual(db.metadata_updates, [])

    def test_script_turn_flags_high_deviation_for_dynamic_creation(self):
        db = StubScriptDB()
        service = GameModeService()
        intent = IntentClassification(
            input_text="创建一个远方的地下城",
            action_type="creation",
            intent="location_creation",
            confidence=92,
            target_location="dungeon",
        )
        plan = service.plan_for("script", intent, {"story_outline": {}})

        update = service.apply_turn_result(plan, intent, intent.input_text, "s1", StubDirector(db), db)

        self.assertGreaterEqual(update.deviation_score, 0.65)
        self.assertIn("剧情偏离", update.response_suffix)
        self.assertEqual(update.completed_beat_ids, [])

    def test_free_turn_scores_creative_specific_compound_creation(self):
        class FreeDB:
            def __init__(self):
                self.metadata_updates = []

            def get_session_events(self, session_id, limit=20):
                return []

            def update_session_metadata(self, session_id, updates):
                self.metadata_updates.append(updates)

        db = FreeDB()
        service = GameModeService()
        intent = IntentClassification(
            input_text="创建一位掌管旧钟楼魔法的守夜人，并请他告诉我隐藏入口在哪里",
            action_type="creation",
            intent="character_creation",
            confidence=95,
            target_character="watchman",
            is_compound_action=True,
            metadata={"available_locations": [], "nearby_characters": []},
        )
        plan = service.plan_for("free", intent, {})

        update = service.apply_turn_result(plan, intent, intent.input_text, "s1", None, db)

        self.assertGreaterEqual(update.creativity_score, 90)
        self.assertTrue(update.dynamic_content_recommendations)
        self.assertIn("free_mode_state", db.metadata_updates[0])

    def test_script_mode_without_outline_reports_story_assembly_state(self):
        db = StubScriptDB()
        db.get_session_story_beats = lambda session_id, include_completed=True: []
        service = GameModeService()
        intent = IntentClassification(
            input_text="我接下来该做什么？",
            action_type="query",
            intent="guidance_request",
            confidence=90,
        )
        plan = service.plan_for("script", intent, {})

        update = service.apply_turn_result(plan, intent, intent.input_text, "s1", None, db)

        self.assertIn("剧情装配中", update.response_suffix)
        self.assertFalse(update.metadata["outline_available"])

    def test_guided_mode_without_outline_returns_explicit_fallback_guidance(self):
        service = GameModeService()
        intent = IntentClassification(
            input_text="我该做什么",
            action_type="query",
            intent="guidance_request",
            confidence=90,
        )
        plan = service.plan_for("guided", intent, {})

        update = service.apply_turn_result(plan, intent, intent.input_text, "s1", None, StubScriptDB())

        self.assertIn("轻量指引", update.response_suffix)
        self.assertFalse(update.metadata["outline_available"])
        self.assertTrue(update.suggestions)


@unittest.skipIf(DirectorService is None, f"optional dependency missing: {DIRECTOR_IMPORT_ERROR}")
class DirectorServiceTests(unittest.IsolatedAsyncioTestCase):
    async def test_generate_story_outline_persists_fallback_when_generation_fails(self):
        from unittest.mock import patch

        db = StubOutlineDB()
        service = DirectorService(db=db)

        with patch("app.services.director.LLMService.get_model", return_value=object()), patch(
            "app.services.director.Agent"
        ) as agent_cls:
            agent_cls.return_value.run.side_effect = RuntimeError("llm unavailable")

            outline = await service.generate_story_outline("s1", theme="fantasy", setting="fantasy")

        self.assertEqual(outline.title, "An Adventure")
        self.assertTrue(db.saved_beats)
        self.assertTrue(db.metadata_updates)
        self.assertIn("story_outline", db.metadata_updates[0])

    async def test_evaluate_and_intervene_can_defer_persistence(self):
        from unittest.mock import AsyncMock, patch

        class DB:
            def __init__(self):
                self.saved = []

            def save_intervention(self, **kwargs):
                self.saved.append(kwargs)
                return SimpleNamespace(
                    id="saved",
                    session_id=kwargs["session_id"],
                    intervention_type=kwargs["intervention_type"],
                    content=kwargs["content"],
                    effectiveness=kwargs["effectiveness"],
                    created_at=datetime(2026, 1, 1),
                )

        db = DB()
        service = DirectorService(db=db)
        decision = SimpleNamespace(
            should_intervene=True,
            intervention_type="hint",
            content="钟楼传来一声轻响。",
            urgency=0.7,
            reason="pacing",
        )
        service._generate_intervention_decision = AsyncMock(return_value=decision)

        intervention = await service.evaluate_and_intervene(
            SimpleNamespace(
                session_id="s1",
                current_location="square",
                recent_dialogue=[],
            ),
            persist=False,
        )

        self.assertEqual(intervention.intervention_type, "hint")
        self.assertEqual(intervention.content, "钟楼传来一声轻响。")
        self.assertEqual(db.saved, [])


@unittest.skipIf(determine_response_budget is None, f"optional dependency missing: {AGENT_CORE_IMPORT_ERROR}")
class AgentBudgetTests(unittest.TestCase):
    def test_response_budget_varies_by_intent(self):
        dialogue_budget = determine_response_budget(IntentClassification(
            input_text="你好",
            action_type="speech",
            intent="dialogue",
            confidence=90,
        ))
        guidance_budget = determine_response_budget(IntentClassification(
            input_text="1",
            action_type="selection",
            intent="menu_selection",
            confidence=98,
        ))

        self.assertLess(dialogue_budget[0], guidance_budget[0])
        self.assertEqual(guidance_budget[1], "structured")


class EventLogServiceTests(unittest.TestCase):
    def test_records_player_and_npc_events_as_structured_envelopes(self):
        class WriteDB:
            def __init__(self):
                self.rows = []

            def save_story_event(self, **kwargs):
                self.rows.append(kwargs)
                return kwargs

        db = WriteDB()
        service = EventLogService(db)
        intent = IntentClassification(
            input_text="观察周围",
            action_type="action",
            intent="observation",
            confidence=90,
        )
        plan = GameModeService().plan_for("free", intent, {})

        service.record_player_action("s1", "p1", intent.input_text, intent, plan)
        service.record_npc_response(
            "s1",
            "你观察四周",
            "玩家正在收集环境信息",
            {"mode": "free"},
            action_plan={
                "intent": "observation",
                "tool_call_sequence": [{"order": 1, "tool_name": "get_world_state"}],
            },
            game_action_result={"action": "observation", "handled": True},
        )

        player_data = db.rows[0]["story_data"]
        npc_data = db.rows[1]["story_data"]
        self.assertEqual(player_data["schema"], "game_event.v1")
        self.assertEqual(player_data["kind"], "player_action")
        self.assertEqual(player_data["intent"]["intent"], "observation")
        self.assertEqual(player_data["game_mode_plan"]["mode"], "free")
        self.assertEqual(player_data["event_source"], "p1")
        self.assertEqual(npc_data["kind"], "npc_response")
        self.assertEqual(npc_data["mode_update"]["mode"], "free")
        self.assertEqual(npc_data["action_plan"]["tool_call_sequence"][0]["tool_name"], "get_world_state")
        self.assertEqual(npc_data["game_action_result"]["action"], "observation")

    def test_replay_turns_group_player_response_and_world_events(self):
        turns = EventLogService(ReplayDB()).get_replay_turns("s1")

        self.assertEqual(len(turns), 1)
        self.assertEqual(turns[0].intent["intent"], "observation")
        self.assertEqual(turns[0].game_mode_plan["mode"], "free")
        self.assertEqual(turns[0].response_event.summary, "你观察四周")
        self.assertEqual(len(turns[0].world_events), 1)
        self.assertEqual(turns[0].mode_update["mode"], "free")
        self.assertEqual(turns[0].action_plan["tool_call_sequence"][0]["tool_name"], "get_world_state")
        self.assertEqual(turns[0].game_action_result["action"], "observation")

    def test_replay_timeline_does_not_mutate_database_event_list(self):
        db = MutableReplayDB()
        timeline = EventLogService(db).get_replay_timeline("s1")

        self.assertEqual([row.id for row in db.rows], ["3", "2", "1"])
        self.assertEqual([event.id for event in timeline], ["1", "2", "3"])

    def test_conversation_history_restores_frontend_messages_without_mutating_rows(self):
        db = MutableReplayDB()
        history = EventLogService(db).get_conversation_history("s1")

        self.assertEqual([row.id for row in db.rows], ["3", "2", "1"])
        self.assertEqual([message["id"] for message in history], ["1", "2", "3"])
        self.assertEqual(history[0]["role"], "player")
        self.assertEqual(history[1]["role"], "narrator")
        self.assertEqual(history[1]["sender"], "AI Game Master")
        self.assertEqual(history[2]["role"], "narrator")
        self.assertEqual(history[2]["metadata"]["event_type"], "world_event")

    def test_records_world_effect_for_successful_creation_action(self):
        class WriteDB:
            def __init__(self):
                self.rows = []

            def save_story_event(self, **kwargs):
                self.rows.append(kwargs)
                return kwargs

        db = WriteDB()
        service = EventLogService(db)

        service.record_action_world_effect(
            "s1",
            {
                "action": "character_creation",
                "response": "新角色已创建",
                "metadata": {"created": True, "target_character": "watchman"},
            },
        )
        service.record_action_world_effect(
            "s1",
            {
                "action": "location_creation",
                "response": "当前游戏模式限制动态创建新地点",
                "metadata": {"created": False, "allowed": False},
            },
        )

        self.assertEqual(len(db.rows), 1)
        story_data = db.rows[0]["story_data"]
        self.assertEqual(db.rows[0]["event_type"], "world_event")
        self.assertEqual(story_data["kind"], "game_action_world_change")
        self.assertEqual(story_data["action"], "character_creation")
        self.assertEqual(story_data["event_source"], "game_action")

    def test_records_world_effect_for_successful_movement_action(self):
        class WriteDB:
            def __init__(self):
                self.rows = []

            def save_story_event(self, **kwargs):
                self.rows.append(kwargs)
                return kwargs

        db = WriteDB()
        service = EventLogService(db)

        service.record_action_world_effect(
            "s1",
            {
                "action": "movement",
                "response": "你前往 Market。",
                "metadata": {"success": True, "target_location": "market"},
            },
        )
        service.record_action_world_effect(
            "s1",
            {
                "action": "movement",
                "response": "没有找到可前往的地点。",
                "metadata": {"success": False, "target_location": "unknown"},
            },
        )

        self.assertEqual(len(db.rows), 1)
        story_data = db.rows[0]["story_data"]
        self.assertEqual(story_data["kind"], "game_action_world_change")
        self.assertEqual(story_data["action"], "movement")
        self.assertEqual(story_data["game_action_result"]["metadata"]["target_location"], "market")


class DatabaseConfigTests(unittest.TestCase):
    def test_resolves_explicit_url_before_environment_and_default(self):
        url = resolve_database_url(
            "sqlite:///explicit.db",
            environ={"DATABASE_URL": "postgresql+psycopg://user:pass@db/game"},
            base_dir=Path("ignored"),
        )

        self.assertEqual(url, "sqlite:///explicit.db")

    def test_resolves_database_url_from_environment(self):
        url = resolve_database_url(
            environ={"DATABASE_URL": " postgresql+psycopg://user:pass@db/game "},
            base_dir=Path("ignored"),
        )

        self.assertEqual(url, "postgresql+psycopg://user:pass@db/game")

    def test_default_url_points_at_data_directory(self):
        url = default_sqlite_database_url(Path("project-root"))

        self.assertTrue(url.endswith("/project-root/data/game.db"))
        self.assertTrue(url.startswith("sqlite:///"))

    def test_masks_database_password_for_logs(self):
        safe_url = safe_database_url("postgresql+psycopg://user:secret@localhost:5432/game")

        self.assertEqual(safe_url, "postgresql+psycopg://user:***@localhost:5432/game")

    def test_creates_parent_directory_for_sqlite_url(self):
        from unittest.mock import patch

        with patch("app.services.database_config.Path.mkdir") as mkdir:
            db_path = Path("project-root") / "nested" / "game.db"
            ensure_sqlite_parent_dir(f"sqlite:///{db_path.as_posix()}")

            mkdir.assert_called_once_with(parents=True, exist_ok=True)


if __name__ == "__main__":
    unittest.main()
