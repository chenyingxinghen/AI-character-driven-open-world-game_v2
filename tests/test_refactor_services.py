import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace


V2_ROOT = Path(__file__).resolve().parents[1]
if str(V2_ROOT) not in sys.path:
    sys.path.insert(0, str(V2_ROOT))

from app.services.event_log import EventLogService
from app.services.character import CharacterService
from app.services.dialogue_guidance import DialogueGuidanceService, GuidanceType
from app.services.event_generation import EventGenerationService, EventType
from app.services.game_action import GameActionResult, GameActionService
from app.services.game_mode import GameModePlan, GameModeService, GameModeTurnUpdate
from app.agent.core import (
    AgentContext,
    GameAgentResult,
    _build_director_context,
    _director_guidance_payload,
    process_player_input,
    _try_handle_deterministic_intent,
)
from app.services.action_plan import ActionPlanBuilder, ToolPlanDecision, append_planned_tool_call, build_action_plan
from app.services.reaction_renderer import ReactionRenderer
from app.services.turn_pipeline import EffectApplier, TurnPipeline
from app.services.intent import IntentClassification, IntentService, SubAction
from app.services.world_lore import DefaultLoreEntry, WorldLoreService
from app.services.database_config import (
    DatabaseConfigPolicy,
    default_sqlite_database_url,
    ensure_sqlite_parent_dir,
    resolve_database_url,
    safe_database_url,
)

DIRECTOR_IMPORT_ERROR = None
AGENT_CORE_IMPORT_ERROR = None

try:
    from app.services.director import DirectorContext, DirectorService
except ModuleNotFoundError as exc:
    DirectorContext = None
    DirectorService = None
    DIRECTOR_IMPORT_ERROR = exc

try:
    from app.agent.core import (
        AgentOutputPolicy,
        AgentOrchestrationPolicy,
        AgentToolPolicy,
        GameAgentRuntimePolicy,
        ResponseBudgetPolicy,
        build_game_agent,
        determine_response_budget,
        format_available_exits,
        _format_story_guidance,
        _execute_tool_intent,
        _resolve_create_character_tool_metadata,
        _resolve_create_location_tool_metadata,
        resolve_agent_final_response,
    )
except ModuleNotFoundError as exc:
    AgentOutputPolicy = None
    AgentOrchestrationPolicy = None
    AgentToolPolicy = None
    GameAgentRuntimePolicy = None
    ResponseBudgetPolicy = None
    build_game_agent = None
    determine_response_budget = None
    format_available_exits = None
    _format_story_guidance = None
    _execute_tool_intent = None
    _resolve_create_character_tool_metadata = None
    _resolve_create_location_tool_metadata = None
    resolve_agent_final_response = None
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
        character_id=None,
    ):
        self.generated_characters.append({
            "name": name,
            "archetype": archetype,
            "session_id": session_id,
            "player_id": player_id,
            "location_id": location_id,
            "context": context,
            "establish_relationships": establish_relationships,
            "character_id": character_id,
        })
        character_id = character_id or name.lower().replace(" ", "_")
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
            ("准备离开", "movement", None, None),
            ("和 Elder 说你好", "dialogue", None, "elder"),
            ("我该做什么", "guidance_request", None, None),
        ]

        for text, intent, target_location, target_character in cases:
            with self.subTest(text=text):
                result = await service.classify(text, "s1", "p1", world, characters)
                self.assertEqual(result.intent, intent)
                self.assertEqual(result.target_location, target_location)
                self.assertEqual(result.target_character, target_character)

        leave_result = await service.classify("准备离开", "s1", "p1", world, characters)
        self.assertGreaterEqual(leave_result.confidence, GameActionService.MIN_CONFIDENCE)
        self.assertIn("needs_movement_target", leave_result.contextual_hints)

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

    async def test_generic_dialogue_uses_single_nearby_character(self):
        service = IntentService()
        result = await service.classify("尝试沟通", "s1", "p1", StubWorld(), StubCharacterService())

        self.assertEqual(result.intent, "dialogue")
        self.assertEqual(result.target_character, "elder")
        self.assertIn("implicit_nearby_target", result.contextual_hints)

    async def test_generic_dialogue_does_not_guess_when_multiple_characters_are_nearby(self):
        service = IntentService()
        result = await service.classify(
            "尝试沟通",
            "s1",
            "p1",
            StubWorld(),
            MultiNearbyCharacterService(),
        )

        self.assertEqual(result.intent, "dialogue")
        self.assertIsNone(result.target_character)
        self.assertIn("ambiguous_character_target", result.contextual_hints)

    async def test_plain_speech_uses_single_nearby_character(self):
        service = IntentService()
        result = await service.classify("你好", "s1", "p1", StubWorld(), StubCharacterService())

        self.assertEqual(result.intent, "dialogue")
        self.assertEqual(result.target_character, "elder")
        self.assertGreaterEqual(result.confidence, GameActionService.MIN_CONFIDENCE)
        self.assertIn("implicit_nearby_target", result.contextual_hints)

    async def test_plain_speech_stays_low_confidence_with_multiple_nearby_characters(self):
        service = IntentService()
        result = await service.classify("你好", "s1", "p1", StubWorld(), MultiNearbyCharacterService())

        self.assertEqual(result.intent, "dialogue")
        self.assertIsNone(result.target_character)
        self.assertLess(result.confidence, GameActionService.MIN_CONFIDENCE)

    async def test_addressed_question_uses_single_nearby_character(self):
        service = IntentService()
        result = await service.classify("你知道钟楼的事吗？", "s1", "p1", StubWorld(), StubCharacterService())

        self.assertEqual(result.intent, "dialogue")
        self.assertEqual(result.target_character, "elder")
        self.assertIn("addressed_question", result.contextual_hints)
        self.assertGreaterEqual(result.confidence, GameActionService.MIN_CONFIDENCE)

    async def test_addressed_question_does_not_guess_with_multiple_nearby_characters(self):
        service = IntentService()
        result = await service.classify(
            "你知道钟楼的事吗？",
            "s1",
            "p1",
            StubWorld(),
            MultiNearbyCharacterService(),
        )

        self.assertEqual(result.intent, "information_query")
        self.assertIsNone(result.target_character)

    async def test_physical_interaction_is_not_classified_as_nearby_dialogue(self):
        service = IntentService()
        result = await service.classify("打开木门", "s1", "p1", StubWorld(), StubCharacterService())

        self.assertEqual(result.intent, "interaction")
        self.assertIsNone(result.target_character)
        self.assertLess(result.confidence, GameActionService.MIN_CONFIDENCE)
        self.assertEqual(result.metadata["interaction_target"], "木门")
        self.assertIn("交互目标: 木门", result.to_prompt_context())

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

    async def test_question_mark_query_reaches_deterministic_threshold(self):
        service = IntentService()
        result = await service.classify("这件事是真的吗？", "s1", "p1", StubWorld(), StubCharacterService())

        self.assertEqual(result.intent, "information_query")
        self.assertGreaterEqual(result.confidence, GameActionService.MIN_CONFIDENCE)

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

    async def test_resolve_menu_selection_converts_structured_option_to_playable_intent(self):
        service = IntentService()
        world = StubWorld()
        world.db = SimpleNamespace(
            get_session_events=lambda session_id, limit=8: [
                SimpleNamespace(
                    event_type="npc_action",
                    description="1. 前往Market",
                    story_data={
                        "game_action_result": {
                            "followup_actions": [
                                {
                                    "type": "suggest_movement",
                                    "target_location_id": "market",
                                    "target_location_name": "Market",
                                },
                            ],
                        },
                    },
                )
            ]
        )

        menu_intent = await service.classify("1", "s1", "p1", world, StubCharacterService())
        resolved = await service.resolve_menu_selection(
            menu_intent,
            "s1",
            "p1",
            world,
            StubCharacterService(),
        )

        self.assertEqual(resolved.intent, "movement")
        self.assertEqual(resolved.action_type, "action")
        self.assertEqual(resolved.target_location, "market")
        self.assertEqual(resolved.metadata["original_input"], "1")
        self.assertTrue(resolved.metadata["resolved_from_menu_selection"])
        self.assertIn("structured_menu_action", resolved.contextual_hints)

        prompt_context = resolved.to_prompt_context()
        self.assertIn("原始输入: 1", prompt_context)
        self.assertIn("菜单选择: 第 1 项", prompt_context)
        self.assertIn("结构化动作: suggest_movement", prompt_context)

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

    async def test_compound_interaction_uses_first_action_as_primary_intent(self):
        service = IntentService()
        result = await service.classify(
            "打开木门，然后进入",
            "s1",
            "p1",
            StubWorld(),
            StubCharacterService(),
        )

        self.assertEqual(result.intent, "interaction")
        self.assertTrue(result.is_compound_action)
        self.assertEqual(result.metadata["interaction_target"], "木门")
        self.assertIn("compound_primary", result.contextual_hints)
        self.assertEqual([action.intent for action in result.sub_actions], ["interaction", "movement"])

    async def test_prompt_context_includes_compound_action_sequence(self):
        service = IntentService()
        result = await service.classify(
            "前往 market，然后观察周围",
            "s1",
            "p1",
            StubWorld(),
            StubCharacterService(),
        )

        prompt_context = result.to_prompt_context()

        self.assertIn("复合行动:", prompt_context)
        self.assertIn("1. movement", prompt_context)
        self.assertIn("2. observation", prompt_context)
        self.assertIn("观察周围", prompt_context)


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

    async def test_custom_intent_handler_can_be_injected(self):
        calls = []

        async def custom_handler(context):
            calls.append((context.intent.intent, context.session_id, context.player_id))
            return GameActionResult(
                handled=True,
                action="custom_action",
                response="custom handled",
                metadata={"intent": context.intent.intent},
            )

        service = GameActionService(handlers={"custom_intent": custom_handler})
        intent = IntentClassification(
            input_text="执行自定义动作",
            action_type="action",
            intent="custom_intent",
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

        self.assertEqual(calls, [("custom_intent", "s1", "p1")])
        self.assertTrue(result.handled)
        self.assertEqual(result.action, "custom_action")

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

    async def test_empty_input_returns_playable_prompt_without_agent(self):
        service = GameActionService()
        intent = IntentClassification(
            input_text="",
            action_type="system_query",
            intent="empty_input",
            confidence=100,
            metadata={"nearby_characters": [{"id": "elder", "name": "Elder"}]},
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
        self.assertEqual(result.action, "empty_input")
        self.assertIn("还没有输入行动", result.response)
        self.assertEqual(result.followup_actions[0]["type"], "suggest_dialogue")
        self.assertEqual(result.followup_actions[-1]["type"], "suggest_guidance")

    async def test_unresolved_menu_selection_returns_recovery_options_without_agent(self):
        service = GameActionService()
        intent = IntentClassification(
            input_text="9",
            action_type="selection",
            intent="menu_selection",
            confidence=80,
            metadata={"selection_number": 9},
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
        self.assertEqual(result.action, "invalid_menu_selection")
        self.assertIn("第 9 个可选行动", result.response)
        self.assertEqual([action["type"] for action in result.followup_actions], ["suggest_observation", "suggest_guidance"])

    async def test_information_query_guides_in_world_discovery_without_agent(self):
        service = GameActionService()
        intent = IntentClassification(
            input_text="这件事是真的吗？",
            action_type="question",
            intent="information_query",
            confidence=80,
            metadata={"nearby_characters": [{"id": "elder", "name": "Elder"}]},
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
        self.assertEqual(result.action, "information_query")
        self.assertIn("寻找答案", result.response)
        self.assertEqual(result.followup_actions[0]["type"], "suggest_dialogue")
        self.assertEqual(result.followup_actions[-1]["type"], "suggest_guidance")

    async def test_guidance_request_offers_scene_aware_followups(self):
        service = GameActionService()
        intent = IntentClassification(
            input_text="我该做什么",
            action_type="question",
            intent="guidance_request",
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

        self.assertTrue(result.handled)
        self.assertEqual(result.action, "guidance")
        self.assertEqual(
            [action["type"] for action in result.followup_actions[:4]],
            ["suggest_dialogue", "suggest_dialogue", "suggest_movement", "suggest_movement"],
        )
        self.assertEqual(result.followup_actions[0]["target_character_id"], "elder")
        self.assertEqual(result.followup_actions[2]["target_location_id"], "market")
        self.assertEqual(result.followup_actions[0]["reason"], "guidance_request")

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
        self.assertIn("可前往：market", result.response)
        self.assertEqual(result.followup_actions[0]["type"], "suggest_dialogue")
        self.assertEqual(result.followup_actions[0]["target_character_name"], "Elder")
        self.assertEqual(result.followup_actions[1]["type"], "suggest_movement")
        self.assertEqual(result.followup_actions[2]["type"], "suggest_guidance")

    async def test_observation_renders_exit_names_but_keeps_structured_ids(self):
        class NamedExitWorld(StubWorld):
            async def get_current_location(self, session_id):
                return type("Location", (), {
                    "id": "town_square",
                    "name": "Town Square",
                    "description": "A central plaza.",
                    "connections": ["market_gate"],
                    "atmosphere": "calm",
                })()

            async def get_location(self, session_id, location_id):
                if location_id == "market_gate":
                    return type("Location", (), {
                        "id": "market_gate",
                        "name": "Market Gate",
                        "description": "A busy gate.",
                    })()
                return None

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
            world_service=NamedExitWorld(),
            character_service=StubCharacterService(),
            memory_service=StubMemoryService(),
        )

        self.assertIn("可前往：Market Gate", result.response)
        self.assertNotIn("可前往：market_gate", result.response)
        movement = next(action for action in result.followup_actions if action["type"] == "suggest_movement")
        self.assertEqual(movement["target_location_id"], "market_gate")
        self.assertEqual(movement["target_location_name"], "Market Gate")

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

    async def test_generic_movement_returns_exit_choices_without_moving(self):
        world = MultiExitWorld()
        service = GameActionService()
        intent = IntentClassification(
            input_text="准备离开",
            action_type="action",
            intent="movement",
            confidence=80,
            contextual_hints=["movement", "needs_movement_target"],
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
        self.assertEqual(result.action, "movement_choice")
        self.assertIsNone(world.moved_to)
        self.assertEqual(result.metadata["reason"], "missing_target")
        self.assertEqual(result.followup_actions[0]["type"], "suggest_movement")
        self.assertEqual(result.followup_actions[0]["target_location_id"], "market")
        self.assertEqual(result.followup_actions[0]["reason"], "choose_exit")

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

    async def test_dialogue_without_target_returns_character_choices(self):
        service = GameActionService()
        intent = IntentClassification(
            input_text="尝试沟通",
            action_type="speech",
            intent="dialogue",
            confidence=95,
            is_direct_speech=True,
            metadata={
                "nearby_characters": [
                    {"id": "elder", "name": "Elder"},
                    {"id": "merchant", "name": "Merchant"},
                ],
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
        self.assertEqual(result.action, "dialogue_choice")
        self.assertEqual(result.metadata["reason"], "missing_target")
        self.assertEqual(
            [action["target_character_id"] for action in result.followup_actions[:2]],
            ["elder", "merchant"],
        )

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
        self.assertEqual(result.state_effects[0]["target_character_id"], "守夜人")
        self.assertEqual(result.spawned_events[0]["entity"], "character")
        self.assertEqual(result.followup_actions[0]["type"], "suggest_dialogue")
        self.assertEqual(result.followup_actions[0]["target_character_id"], "守夜人")
        self.assertEqual(result.followup_actions[0]["reason"], "new_character_created")
        self.assertEqual(result.followup_actions[1]["type"], "suggest_status")

    async def test_character_creation_uses_same_slug_for_effect_and_followup(self):
        service = GameActionService()
        intent = IntentClassification(
            input_text="create Night Watcher",
            action_type="creation",
            intent="character_creation",
            confidence=95,
            target_character="Night Watcher",
        )

        result = await service.execute(
            intent=intent,
            session_id="s1",
            player_id="p1",
            world_service=StubWorld(),
            character_service=StubCharacterService(),
            memory_service=StubMemoryService(),
        )

        self.assertEqual(result.metadata["target_character_id"], "night_watcher")
        self.assertEqual(result.state_effects[0]["target_character_id"], "night_watcher")
        self.assertEqual(result.followup_actions[0]["target_character_id"], "night_watcher")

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
        self.assertEqual(result.state_effects[0]["target_location_id"], "钟楼")
        self.assertEqual(result.spawned_events[0]["type"], "planned_spawn")
        self.assertEqual(result.followup_actions[0]["type"], "suggest_movement")
        self.assertEqual(result.followup_actions[0]["target_location_id"], "钟楼")
        self.assertEqual(result.followup_actions[0]["reason"], "new_location_created")
        self.assertEqual(result.followup_actions[1]["type"], "suggest_observation")

    async def test_location_creation_uses_same_slug_for_effect_and_followup(self):
        service = GameActionService()
        intent = IntentClassification(
            input_text="create Hidden Garden",
            action_type="creation",
            intent="location_creation",
            confidence=95,
            target_location="Hidden Garden",
        )

        result = await service.execute(
            intent=intent,
            session_id="s1",
            player_id="p1",
            world_service=StubWorld(),
            character_service=StubCharacterService(),
            memory_service=StubMemoryService(),
        )

        self.assertEqual(result.metadata["target_location_id"], "hidden_garden")
        self.assertEqual(result.state_effects[0]["target_location_id"], "hidden_garden")
        self.assertEqual(result.followup_actions[0]["target_location_id"], "hidden_garden")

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
                    "target_character_id": "watch_guard",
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
        self.assertEqual(characters.generated_characters[0]["character_id"], "watch_guard")
        self.assertEqual(characters.generated_characters[0]["location_id"], "town_square")
        self.assertEqual([effect["type"] for effect in applied], [
            "move_player",
            "create_character",
            "create_location",
        ])
        self.assertEqual(applied[1]["character_id"], "watch_guard")
        self.assertEqual(applied[2]["target_location_id"], "钟楼")

    async def test_effect_applier_uses_location_target_id_for_creation(self):
        world = StubWorld()
        applier = EffectApplier()

        applied = await applier.apply(
            session_id="s1",
            effects=[{
                "type": "create_location",
                "name": "Hidden Garden",
                "target_location_id": "hidden_garden",
            }],
            world_service=world,
            character_service=StubCharacterService(),
        )

        self.assertEqual(world.generated_locations, [("s1", "hidden_garden")])
        self.assertEqual(applied[0]["target_location_id"], "hidden_garden")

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

    async def test_effect_applier_accepts_custom_effect_handler(self):
        calls = []

        async def custom_handler(context):
            calls.append((context.session_id, context.effect["payload"]))
            return {
                **context.effect,
                "handled_by": "custom",
            }

        applier = EffectApplier(handlers={"custom_effect": custom_handler})

        applied = await applier.apply(
            session_id="s1",
            effects=[
                {"type": "unknown_effect", "payload": "ignored"},
                {"type": "custom_effect", "payload": "handled"},
            ],
            world_service=StubWorld(),
            character_service=StubCharacterService(),
        )

        self.assertEqual(calls, [("s1", "handled")])
        self.assertEqual(applied, [{
            "type": "custom_effect",
            "payload": "handled",
            "handled_by": "custom",
        }])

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
    def test_action_plan_builder_accepts_custom_tool_planner(self):
        calls = []

        def custom_planner(context):
            calls.append((context.intent.intent, context.source, getattr(context.mode_plan, "mode", None)))
            return ToolPlanDecision(
                tool_name="inspect_clue",
                arguments={"topic": context.intent.input_text},
                purpose="Inspect a clue through deterministic tooling",
                constraints={"evidence_mode": True},
            )

        builder = ActionPlanBuilder(tool_planners={"information_query": custom_planner})
        intent = IntentClassification(
            input_text="检查门上的符号",
            action_type="query",
            intent="information_query",
            confidence=90,
        )

        plan = builder.build(intent, SimpleNamespace(mode="investigation"), source="test").model_dump()

        self.assertEqual(calls, [("information_query", "test", "investigation")])
        self.assertEqual(plan["tool_call_sequence"][0]["tool_name"], "inspect_clue")
        self.assertEqual(plan["tool_call_sequence"][0]["arguments"], {"topic": "检查门上的符号"})
        self.assertEqual(plan["tool_call_sequence"][0]["purpose"], "Inspect a clue through deterministic tooling")
        self.assertTrue(plan["constraints"]["evidence_mode"])
        self.assertEqual(plan["constraints"]["mode"], "investigation")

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

    def test_compound_plan_records_pending_sub_actions_without_extra_tool_calls(self):
        intent = IntentClassification(
            input_text="前往 market，然后观察周围",
            action_type="action",
            intent="movement",
            confidence=90,
            target_location="market",
            is_compound_action=True,
            sub_actions=[
                SubAction(
                    action_type="action",
                    intent="movement",
                    description="前往 market",
                    priority=8,
                    execution_order=1,
                ),
                SubAction(
                    action_type="question",
                    intent="observation",
                    description="观察周围",
                    priority=6,
                    execution_order=2,
                ),
            ],
        )

        plan = build_action_plan(intent, SimpleNamespace(mode="free"), source="deterministic").model_dump()

        self.assertEqual(len(plan["tool_call_sequence"]), 1)
        self.assertEqual(plan["tool_call_sequence"][0]["tool_name"], "move_to")
        self.assertEqual(plan["constraints"]["pending_sub_actions"][0]["intent"], "observation")
        self.assertEqual(plan["constraints"]["pending_sub_actions"][0]["description"], "观察周围")

    def test_targetless_movement_plan_requests_location_choice(self):
        intent = IntentClassification(
            input_text="准备离开",
            action_type="action",
            intent="movement",
            confidence=80,
        )

        plan = build_action_plan(intent, SimpleNamespace(mode="free"), source="deterministic").model_dump()

        self.assertEqual(plan["tool_call_sequence"][0]["tool_name"], "choose_movement_target")
        self.assertEqual(plan["tool_call_sequence"][0]["arguments"], {})
        self.assertEqual(plan["tool_call_sequence"][0]["purpose"], "Ask player to choose a movement target")
        self.assertEqual(plan["constraints"]["requires_target_selection"], "location")

    def test_targetless_dialogue_plan_requests_character_choice(self):
        intent = IntentClassification(
            input_text="尝试沟通",
            action_type="speech",
            intent="dialogue",
            confidence=95,
        )

        plan = build_action_plan(intent, SimpleNamespace(mode="free"), source="deterministic").model_dump()

        self.assertEqual(plan["tool_call_sequence"][0]["tool_name"], "choose_dialogue_target")
        self.assertEqual(plan["tool_call_sequence"][0]["arguments"], {})
        self.assertEqual(plan["tool_call_sequence"][0]["purpose"], "Ask player to choose a dialogue target")
        self.assertEqual(plan["constraints"]["requires_target_selection"], "character")

    def test_interaction_plan_records_interaction_target(self):
        intent = IntentClassification(
            input_text="打开木门",
            action_type="action",
            intent="interaction",
            confidence=75,
            metadata={"interaction_target": "木门"},
        )

        plan = build_action_plan(intent, SimpleNamespace(mode="free"), source="orchestrator").model_dump()

        self.assertEqual(plan["tool_call_sequence"][0]["tool_name"], "agent_narrative")
        self.assertEqual(plan["tool_call_sequence"][0]["arguments"]["interaction_target"], "木门")


class CharacterServicePromptContextTests(unittest.TestCase):
    def test_dialogue_reference_characters_excludes_current_speaker(self):
        references = CharacterService._dialogue_reference_characters(
            "elder",
            [
                {"id": "elder", "name": "Elder"},
                {"id": "merchant", "name": "Merchant"},
                {"name": "No ID"},
            ],
        )

        self.assertEqual(references, [{"id": "merchant", "name": "Merchant"}])


class ReactionRendererTests(unittest.TestCase):
    def test_renderer_accepts_custom_followup_formatter(self):
        calls = []

        def inspect_formatter(action):
            calls.append(action["target"])
            return f"检查{action['target']}的证据"

        renderer = ReactionRenderer(action_formatters={"inspect_clue": inspect_formatter})
        rendered = renderer.render(
            SimpleNamespace(response="agent fallback"),
            {
                "response_fragment": "你发现一枚符号。",
                "followup_actions": [
                    {"type": "inspect_clue", "target": "门上的符号"},
                ],
            },
        )

        self.assertEqual(calls, ["门上的符号"])
        self.assertIn("1. 检查门上的符号的证据", rendered.response)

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
    def test_custom_mode_policy_and_turn_handler_can_be_registered(self):
        calls = []

        def custom_planner(context):
            calls.append(("plan", context.raw_mode, context.canonical_mode, context.intent.intent))
            return GameModePlan(
                mode="investigation",
                should_use_director=False,
                allow_dynamic_creation=False,
                story_adherence=0.65,
                pacing="methodical",
                metadata={"raw_mode": context.raw_mode, "intent": context.intent.intent},
            )

        def custom_turn_handler(context):
            calls.append(("turn", context.plan.mode, context.session_id, context.persist))
            return GameModeTurnUpdate(
                mode=context.plan.mode,
                suggestions=["核对证据链"],
                response_suffix="\n\n[调查模式] 优先验证线索来源。",
                metadata={"input_text": context.input_text},
            )

        service = GameModeService(
            mode_aliases={"clue": "investigation"},
            planners={"investigation": custom_planner},
            turn_handlers={"investigation": custom_turn_handler},
        )
        intent = IntentClassification(
            input_text="检查线索",
            action_type="query",
            intent="information_query",
            confidence=90,
        )

        plan = service.plan_for("clue", intent, {})
        update = service.apply_turn_result(plan, intent, intent.input_text, "s1", None, StubScriptDB())

        self.assertEqual(plan.mode, "investigation")
        self.assertEqual(plan.pacing, "methodical")
        self.assertEqual(update.suggestions, ["核对证据链"])
        self.assertEqual(update.metadata["input_text"], "检查线索")
        self.assertEqual(calls, [
            ("plan", "clue", "investigation", "information_query"),
            ("turn", "investigation", "s1", True),
        ])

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

        self.assertFalse(update.generated_event_descriptions)
        self.assertTrue(update.suggestions)
        self.assertEqual(db.rows, [])
        self.assertEqual(db.metadata_updates, [])

    def test_free_turn_preview_counts_current_action_for_world_change_timing(self):
        class FreeEvent:
            event_type = "player_action"
            story_data = {"intent": {"intent": "observation"}}

        class FreeDB:
            def get_session_events(self, session_id, limit=20):
                return [FreeEvent(), FreeEvent(), FreeEvent()]

        db = FreeDB()
        service = GameModeService()
        intent = IntentClassification(
            input_text="继续观察",
            action_type="question",
            intent="observation",
            confidence=90,
        )
        plan = service.plan_for("free", intent, {})

        update = service.apply_turn_result(plan, intent, intent.input_text, "s1", None, db, persist=False)

        self.assertEqual(update.metadata["action_count"], 4)
        self.assertTrue(update.generated_event_descriptions)
        self.assertIn("开放世界变化", update.response_suffix)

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


class DialogueGuidanceServiceTests(unittest.TestCase):
    def test_parses_fenced_json_and_defaults_unknown_guidance_type(self):
        service = DialogueGuidanceService()
        response = """```json
{
  "guidance_type": "unsupported_type",
  "content": "让守望者把线索压低声音说出。",
  "suggested_tone": "谨慎",
  "target_outcome": "玩家理解钟楼危险"
}
```"""

        data = service._parse_guidance_response(response)
        guidance_type = service._guidance_type(data.get("guidance_type"))

        self.assertEqual(data["content"], "让守望者把线索压低声音说出。")
        self.assertEqual(data["suggested_tone"], "谨慎")
        self.assertEqual(data["target_outcome"], "玩家理解钟楼危险")
        self.assertEqual(guidance_type, GuidanceType.SUBTLE_HINT)


class EventGenerationServiceTests(unittest.TestCase):
    def test_parses_fenced_json_and_normalizes_event_lists(self):
        service = EventGenerationService()
        response = """```json
{
  "title": "钟楼暗影",
  "description": "钟楼门缝里滑出一张被雨水浸湿的纸条。",
  "immediate_effects": "广场上的人群安静下来",
  "involved_characters": ["守望者米拉", ""],
  "player_choices": ["拾起纸条", "询问守望者"]
}
```"""

        data = service._parse_event_response(response)
        event = {
            "title": data.get("title"),
            "immediate_effects": service._string_list(data.get("immediate_effects")),
            "involved_characters": service._string_list(data.get("involved_characters")),
            "player_choices": service._string_list(data.get("player_choices")),
        }

        self.assertEqual(event["title"], "钟楼暗影")
        self.assertEqual(event["immediate_effects"], ["广场上的人群安静下来"])
        self.assertEqual(event["involved_characters"], ["守望者米拉"])
        self.assertEqual(event["player_choices"], ["拾起纸条", "询问守望者"])


class WorldLoreServiceTests(unittest.TestCase):
    def test_parses_fenced_json_and_supports_entry_list_shape(self):
        service = WorldLoreService(db=SimpleNamespace())
        response = """```json
{
  "entries": [
    {"lore_type": "main_story", "title": "钟楼城", "content": "一座被午夜钟声支配的城市。"},
    {"lore_type": "culture", "title": "守夜习俗", "content": "居民会在钟响后闭门不出。"}
  ]
}
```"""

        data = service._parse_json_safe(response)

        self.assertEqual(service._lore_entry(data, "main_story")["title"], "钟楼城")
        self.assertEqual(service._lore_entry(data, "culture")["content"], "居民会在钟响后闭门不出。")
        self.assertEqual(service._lore_entry(data, "geography"), {})

    def test_fallback_lore_uses_configured_lore_types_and_defaults(self):
        service = WorldLoreService(
            db=SimpleNamespace(),
            lore_types=["main_story", "mythic_law"],
            default_lore_entries={
                "mythic_law": DefaultLoreEntry(
                    title="钟律",
                    content="所有誓言都会在午夜钟响时被世界记录。",
                ),
            },
        )

        fallback = service._get_fallback_lore("s1")

        self.assertEqual([entry.lore_type for entry in fallback], ["main_story", "mythic_law"])
        self.assertEqual(fallback[1].title, "钟律")
        self.assertEqual(fallback[1].content, "所有誓言都会在午夜钟响时被世界记录。")


@unittest.skipIf(DirectorService is None, f"optional dependency missing: {DIRECTOR_IMPORT_ERROR}")
class DirectorServiceTests(unittest.IsolatedAsyncioTestCase):
    async def test_generate_intervention_decision_uses_text_generator(self):
        text_generator = FakeTextGenerator(
            output=(
                "INTERVENE: yes\n"
                "TYPE: event\n"
                "CONTENT: 钟楼忽然敲响第十三声。\n"
                "REASON: 玩家连续忽略主线线索。"
            )
        )
        service = DirectorService(db=SimpleNamespace(), text_generator=text_generator)
        context = DirectorContext(
            session_id="s1",
            player_id="p1",
            current_location="clock_square",
        )

        decision = await service._generate_intervention_decision(context)

        self.assertTrue(decision.should_intervene)
        self.assertEqual(decision.intervention_type, "event")
        self.assertEqual(decision.content, "钟楼忽然敲响第十三声。")
        self.assertEqual(decision.reason, "玩家连续忽略主线线索。")
        self.assertEqual(text_generator.calls[0]["model_type"], "sub")

    async def test_generate_story_outline_uses_structured_model_output(self):
        db = StubOutlineDB()
        model_output = """```json
{
  "title": "午夜钟楼",
  "theme": "mystery",
  "setting": "clock city",
  "main_conflict": "钟声会改写居民记忆",
  "acts": [
    {"number": 1, "title": "雾中开端", "summary": "玩家抵达钟楼广场", "key_events": ["钟声响起"]},
    {"number": 2, "title": "记忆裂隙", "summary": "居民证词开始冲突", "key_events": ["守望者失踪"]}
  ],
  "key_characters": ["守望者", "钟楼学者"],
  "story_beats": [
    {"title": "调查钟声", "description": "确认第一声钟响的来源", "beat_type": "major", "completion_conditions": ["inspect_clocktower"]},
    {"title": "询问守望者", "description": "让守望者透露旧事故", "beat_type": "minor", "completion_conditions": ["talk_to_watchman"]}
  ],
  "current_act": 2
}
```"""
        text_generator = FakeTextGenerator(output=model_output)
        service = DirectorService(db=db, text_generator=text_generator)

        outline = await service.generate_story_outline("s1", theme="fantasy", setting="fantasy")

        self.assertEqual(outline.title, "午夜钟楼")
        self.assertEqual(text_generator.calls[0]["model_type"], "sub")
        self.assertEqual(outline.theme, "mystery")
        self.assertEqual(outline.setting, "clock city")
        self.assertEqual(outline.main_conflict, "钟声会改写居民记忆")
        self.assertEqual(outline.acts[0]["title"], "雾中开端")
        self.assertEqual(outline.acts[0]["key_events"], ["钟声响起"])
        self.assertEqual(outline.key_characters, ["守望者", "钟楼学者"])
        self.assertEqual(outline.current_act, 2)
        self.assertEqual([beat.title for beat in outline.story_beats], ["调查钟声", "询问守望者"])
        self.assertEqual([beat["title"] for beat in db.saved_beats], ["调查钟声", "询问守望者"])
        self.assertEqual(db.metadata_updates[0]["story_outline"]["title"], "午夜钟楼")
        self.assertEqual(db.metadata_updates[0]["story_outline"]["acts"][1]["title"], "记忆裂隙")

    async def test_generate_story_outline_persists_fallback_when_generation_fails(self):
        db = StubOutlineDB()
        service = DirectorService(
            db=db,
            text_generator=FakeTextGenerator(error=RuntimeError("llm unavailable")),
        )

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

    async def test_dialogue_guide_uses_context_character_target(self):
        from unittest.mock import AsyncMock

        class DialogueService:
            def __init__(self):
                self.calls = []

            async def generate_guidance(self, **kwargs):
                self.calls.append(kwargs)
                return SimpleNamespace(
                    guidance_type="direct_suggestion",
                    content=f"引导 {kwargs['character_name']} 透露钟楼线索",
                    suggested_tone="低声而坚定",
                    target_outcome=kwargs["target_outcome"],
                )

        dialogue_service = DialogueService()
        service = DirectorService(db=SimpleNamespace(), dialogue_service=dialogue_service)
        decision = SimpleNamespace(
            should_intervene=True,
            intervention_type="dialogue_guide",
            content="让守望者透露钟楼线索",
            urgency=0.6,
            reason="story_progress",
        )
        service._generate_intervention_decision = AsyncMock(return_value=decision)

        intervention = await service.evaluate_and_intervene(
            SimpleNamespace(
                session_id="s1",
                current_location="Clock Square [id: square]",
                recent_dialogue=["玩家：钟楼为什么响？"],
                story_state={"intent": {"target_character": "watchman"}},
                character_states={"watchman": {"name": "守望者米拉"}},
            ),
            persist=False,
        )

        self.assertEqual(intervention.content, "引导 守望者米拉 透露钟楼线索")
        self.assertEqual(dialogue_service.calls[0]["character_name"], "守望者米拉")
        self.assertEqual(dialogue_service.calls[0]["current_location"], "Clock Square [id: square]")
        self.assertEqual(dialogue_service.calls[0]["target_outcome"], "让守望者透露钟楼线索")
        self.assertEqual(service.current_guidance["guidance_type"], "direct_suggestion")
        self.assertEqual(service.current_guidance["suggested_tone"], "低声而坚定")
        self.assertEqual(service.current_guidance["target_outcome"], "让守望者透露钟楼线索")

    async def test_agent_director_context_uses_current_location_and_nearby_characters(self):
        class World:
            async def get_current_location(self, session_id):
                return SimpleNamespace(id="square", name="Clock Square")

        class Characters:
            def get_nearby_characters(self, location_id, session_id):
                self.lookup = (location_id, session_id)
                return [
                    SimpleNamespace(id="watchman", name="守望者米拉", current_location_id=location_id),
                ]

        characters = Characters()
        intent = IntentClassification(
            input_text="询问守望者钟楼为什么响",
            action_type="speech",
            intent="dialogue",
            confidence=90,
            target_character="watchman",
        )
        context = AgentContext(
            session_id="s1",
            player_id="p1",
            world_service=World(),
            character_service=characters,
            memory_service=None,
            director_service=None,
            intent=intent,
            game_mode_plan=GameModePlan(mode="guided_free", should_use_director=True, pacing="normal"),
        )

        director_context = await _build_director_context(context, intent.input_text)

        self.assertEqual(director_context.current_location, "Clock Square [id: square]")
        self.assertEqual(characters.lookup, ("square", "s1"))
        self.assertEqual(director_context.character_states["watchman"]["name"], "守望者米拉")
        self.assertEqual(director_context.story_state["intent"]["target_character"], "watchman")
        self.assertEqual(director_context.story_state["game_mode"], "guided_free")

    async def test_agent_director_context_uses_policy_defaults_without_mode_plan(self):
        context = AgentContext(
            session_id="s1",
            player_id="p1",
            world_service=None,
            character_service=None,
            memory_service=None,
            director_service=None,
            orchestration_policy=AgentOrchestrationPolicy(
                default_game_mode="sandbox",
                default_story_adherence=0.22,
                default_pacing="loose",
                default_tension_level=0.33,
            ),
        )

        director_context = await _build_director_context(context, "观察")

        self.assertEqual(director_context.story_state["game_mode"], "sandbox")
        self.assertEqual(director_context.story_state["story_adherence"], 0.22)
        self.assertEqual(director_context.pacing, "loose")
        self.assertEqual(director_context.tension_level, 0.33)

    def test_agent_director_guidance_payload_prefers_structured_guidance(self):
        intervention = SimpleNamespace(
            intervention_type="dialogue_guide",
            content="fallback content",
        )
        director_service = SimpleNamespace(current_guidance={
            "guidance_type": "warning",
            "content": "守望者必须警告玩家远离钟楼。",
            "suggested_tone": "紧急",
            "target_outcome": "玩家暂时不要进入钟楼",
        })

        payload = _director_guidance_payload(director_service, intervention)

        self.assertEqual(payload["guidance_type"], "warning")
        self.assertEqual(payload["content"], "守望者必须警告玩家远离钟楼。")
        self.assertEqual(payload["suggested_tone"], "紧急")
        self.assertEqual(payload["target_outcome"], "玩家暂时不要进入钟楼")

    async def test_custom_intervention_handler_and_guidance_formatter_can_be_registered(self):
        from unittest.mock import AsyncMock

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

        calls = []

        async def atmosphere_handler(context):
            calls.append((
                context.decision.intervention_type,
                context.story_context.current_location,
                context.decision.content,
            ))
            return f"氛围调整：{context.decision.content} @ {context.story_context.current_location}"

        db = DB()
        service = DirectorService(db=db)
        service.register_intervention_handler("atmosphere", atmosphere_handler)
        service.register_guidance_formatter(
            "atmosphere",
            lambda intervention: f"【氛围指令】\n{intervention.content}",
        )
        decision = SimpleNamespace(
            should_intervene=True,
            intervention_type="atmosphere",
            content="让钟楼广场更压抑",
            urgency=0.4,
            reason="tone",
        )
        service._generate_intervention_decision = AsyncMock(return_value=decision)

        intervention = await service.evaluate_and_intervene(
            SimpleNamespace(
                session_id="s1",
                current_location="clock_square",
                recent_dialogue=[],
            )
        )
        guidance = service.build_prompt_guidance(intervention)

        self.assertEqual(calls, [("atmosphere", "clock_square", "让钟楼广场更压抑")])
        self.assertEqual(intervention.content, "氛围调整：让钟楼广场更压抑 @ clock_square")
        self.assertEqual(db.saved[0]["intervention_type"], "atmosphere")
        self.assertIn("【氛围指令】", guidance)
        self.assertIn("clock_square", guidance)

    def test_get_current_beats_honors_include_completed(self):
        class DB:
            def __init__(self):
                self.calls = []
                self.rows = [
                    SimpleNamespace(
                        id="b1",
                        session_id="s1",
                        title="已完成节拍",
                        description="旧线索已解决",
                        beat_type="minor",
                        is_completed=True,
                        triggered_at=datetime(2026, 1, 1),
                        completion_conditions=["done"],
                    ),
                    SimpleNamespace(
                        id="b2",
                        session_id="s1",
                        title="当前节拍",
                        description="继续调查钟楼",
                        beat_type="major",
                        is_completed=False,
                        triggered_at=None,
                        completion_conditions=["inspect_clocktower"],
                    ),
                ]

            def get_session_story_beats(self, session_id, include_completed=True):
                self.calls.append((session_id, include_completed))
                if include_completed:
                    return self.rows
                return [row for row in self.rows if not row.is_completed]

        db = DB()
        service = DirectorService(db=db)

        active = service.get_current_beats("s1")
        all_beats = service.get_current_beats("s1", include_completed=True)

        self.assertEqual(db.calls, [("s1", False), ("s1", True)])
        self.assertEqual([beat.id for beat in active], ["b2"])
        self.assertEqual([beat.id for beat in all_beats], ["b1", "b2"])
        self.assertTrue(all_beats[0].is_completed)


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

    def test_response_budget_policy_accepts_custom_intent_budget(self):
        policy = ResponseBudgetPolicy(intent_budgets={
            "investigate_clue": (640, "investigation"),
        })
        budget = determine_response_budget(
            IntentClassification(
                input_text="检查钟楼齿轮上的痕迹",
                action_type="query",
                intent="investigate_clue",
                confidence=90,
            ),
            policy=policy,
        )

        self.assertEqual(budget, (640, "investigation"))


@unittest.skipIf(resolve_agent_final_response is None, f"optional dependency missing: {AGENT_CORE_IMPORT_ERROR}")
class AgentOutputPolicyTests(unittest.TestCase):
    def test_output_policy_controls_terminal_tool_priority(self):
        result = SimpleNamespace(output="agent text")
        debug_info = [
            {"type": "tool_return", "tool": "inspect_clue", "content": "线索显示齿轮被调换。"},
        ]
        policy = AgentOutputPolicy(terminal_tools=("inspect_clue",))

        response = resolve_agent_final_response(result, debug_info, policy=policy)

        self.assertEqual(response, "线索显示齿轮被调换。")

    def test_output_policy_controls_cleaning_and_empty_fallback(self):
        empty_response = resolve_agent_final_response(
            SimpleNamespace(output=""),
            [],
            policy=AgentOutputPolicy(empty_response_text="没有可展示内容。"),
        )
        cleaned_response = resolve_agent_final_response(
            SimpleNamespace(output="<think>ignore</think>最终回应"),
            [],
            policy=AgentOutputPolicy(response_cleaner=lambda text: text.split("</think>")[-1]),
        )

        self.assertEqual(empty_response, "没有可展示内容。")
        self.assertEqual(cleaned_response, "最终回应")


@unittest.skipIf(resolve_agent_final_response is None, f"optional dependency missing: {AGENT_CORE_IMPORT_ERROR}")
class AgentOrchestrationPolicyTests(unittest.IsolatedAsyncioTestCase):
    async def test_orchestration_policy_controls_deterministic_confidence_threshold(self):
        class ActionService:
            async def execute(self, **kwargs):
                return GameActionResult(
                    handled=True,
                    action="observation",
                    response="handled",
                    response_fragment="handled fragment",
                    tools_used=["observe"],
                )

        intent = IntentClassification(
            input_text="观察",
            action_type="question",
            intent="observation",
            confidence=70,
        )
        context = AgentContext(
            session_id="s1",
            player_id="p1",
            world_service=object(),
            character_service=object(),
            memory_service=object(),
            director_service=object(),
            intent=intent,
            game_action_service=ActionService(),
            orchestration_policy=AgentOrchestrationPolicy(
                deterministic_confidence_threshold=65,
                deterministic_tool_success_rate=77,
            ),
        )

        result = await _try_handle_deterministic_intent(context)

        self.assertIsNotNone(result)
        self.assertEqual(result.response, "handled")
        self.assertEqual(result.tool_stats["success_rate"], 77)

    async def test_orchestration_policy_controls_deterministic_pipeline_vocabulary(self):
        class ActionService:
            async def execute(self, **kwargs):
                return GameActionResult(
                    handled=True,
                    action="observation",
                    response="handled",
                    response_fragment="handled fragment",
                    tools_used=["observe"],
                )

        intent = IntentClassification(
            input_text="观察",
            action_type="question",
            intent="observation",
            confidence=91,
        )
        context = AgentContext(
            session_id="s1",
            player_id="p1",
            world_service=object(),
            character_service=object(),
            memory_service=object(),
            director_service=object(),
            intent=intent,
            game_action_service=ActionService(),
            orchestration_policy=AgentOrchestrationPolicy(
                stage_intent="policy_intent",
                stage_director="policy_director",
                stage_domain="policy_domain",
                stage_narrative="policy_narrative",
                status_completed="done",
                intent_classified_message_template="policy intent {intent}/{confidence}",
                director_skipped_deterministic_message="policy director skipped",
                domain_deterministic_message="policy domain handled",
                narrative_rendered_message="policy narrative rendered",
                deterministic_thought_template="policy handled {action}",
                debug_game_action_resolution_type="policy_resolution",
            ),
        )

        result = await _try_handle_deterministic_intent(context)

        self.assertEqual(result.thought, "policy handled observation")
        self.assertEqual(result.debug_info[0]["type"], "policy_resolution")
        self.assertEqual(
            result.pipeline_events,
            [
                {"stage": "policy_intent", "status": "done", "message": "policy intent observation/91"},
                {"stage": "policy_director", "status": "done", "message": "policy director skipped"},
                {"stage": "policy_domain", "status": "done", "message": "policy domain handled"},
                {"stage": "policy_narrative", "status": "done", "message": "policy narrative rendered"},
            ],
        )

    async def test_orchestration_policy_can_defer_deterministic_handling(self):
        intent = IntentClassification(
            input_text="观察",
            action_type="question",
            intent="observation",
            confidence=70,
        )
        context = AgentContext(
            session_id="s1",
            player_id="p1",
            world_service=object(),
            character_service=object(),
            memory_service=object(),
            director_service=object(),
            intent=intent,
            orchestration_policy=AgentOrchestrationPolicy(deterministic_confidence_threshold=90),
        )

        self.assertIsNone(await _try_handle_deterministic_intent(context))

    async def test_process_player_input_uses_orchestration_policy_for_history_stats_and_thought(self):
        from unittest.mock import patch

        class StubDB:
            def __init__(self):
                self.limits = []

            def get_session_events(self, session_id, limit):
                self.limits.append(limit)
                return [
                    SimpleNamespace(event_type="player_action", description="观察"),
                    SimpleNamespace(event_type="npc_action", description="旧回应"),
                ]

        class StubWorld:
            def __init__(self):
                self.db = StubDB()

            async def get_current_location(self, session_id):
                return None

        class StubAgentResult:
            output = "最终回应"

            def new_messages(self):
                return []

        class StubAgent:
            def __init__(self):
                self.calls = []

            async def run(self, input_text, *, deps, message_history):
                self.calls.append({
                    "input_text": input_text,
                    "message_history": message_history,
                })
                return StubAgentResult()

        world = StubWorld()
        agent = StubAgent()
        context = AgentContext(
            session_id="s1",
            player_id="p1",
            world_service=world,
            character_service=SimpleNamespace(get_nearby_characters=lambda *args: []),
            memory_service=object(),
            director_service=None,
            orchestration_policy=AgentOrchestrationPolicy(
                lightweight_history_event_limit=2,
                tool_success_rate_without_tools=13,
                reasoning_disabled_text="policy reasoning disabled",
            ),
        )

        with patch("app.agent.core.game_agent", agent), patch(
            "app.agent.core.get_context_builder_service",
            return_value=SimpleNamespace(build_agent_context=lambda session_id, text: "session context"),
        ):
            result = await process_player_input("观察", context)

        self.assertEqual(world.db.limits, [2])
        self.assertEqual(len(agent.calls[0]["message_history"]), 1)
        self.assertEqual(result.tool_stats["success_rate"], 13)
        self.assertEqual(result.thought, "policy reasoning disabled")
        self.assertEqual(context.session_context, "session context")

    async def test_process_player_input_uses_policy_pipeline_event_vocabulary(self):
        from unittest.mock import patch

        class StubWorld:
            db = SimpleNamespace(get_session_events=lambda session_id, limit: [])

            async def get_current_location(self, session_id):
                return None

        class StubAgentResult:
            output = "最终回应"

            def new_messages(self):
                return []

        class StubAgent:
            async def run(self, input_text, *, deps, message_history):
                return StubAgentResult()

        context = AgentContext(
            session_id="s1",
            player_id="p1",
            world_service=StubWorld(),
            character_service=SimpleNamespace(get_nearby_characters=lambda *args: []),
            memory_service=object(),
            director_service=None,
            orchestration_policy=AgentOrchestrationPolicy(
                stage_intent="policy_intent",
                stage_director="policy_director",
                stage_domain="policy_domain",
                stage_narrative="policy_narrative",
                status_processing="busy",
                status_completed="done",
                intent_analyzing_message="policy analyzing",
                director_initial_message="policy director start",
                director_unavailable_message="policy director unavailable",
                domain_processing_message="policy domain running",
                domain_completed_message="policy domain done",
                narrative_rendered_message="policy narrative done",
            ),
        )

        with patch("app.agent.core.game_agent", StubAgent()), patch(
            "app.agent.core.get_context_builder_service",
            return_value=SimpleNamespace(build_agent_context=lambda session_id, text: "session context"),
        ):
            result = await process_player_input("观察", context)

        self.assertEqual(
            result.pipeline_events,
            [
                {"stage": "policy_intent", "status": "busy", "message": "policy analyzing"},
                {"stage": "policy_director", "status": "busy", "message": "policy director start"},
                {"stage": "policy_director", "status": "done", "message": "policy director unavailable"},
                {"stage": "policy_domain", "status": "busy", "message": "policy domain running"},
                {"stage": "policy_domain", "status": "done", "message": "policy domain done"},
                {"stage": "policy_narrative", "status": "done", "message": "policy narrative done"},
            ],
        )

    async def test_process_player_input_uses_policy_error_response(self):
        from unittest.mock import patch

        class StubWorld:
            db = SimpleNamespace(get_session_events=lambda session_id, limit: [])

            async def get_current_location(self, session_id):
                return None

        class FailingAgent:
            async def run(self, input_text, *, deps, message_history):
                raise RuntimeError("agent unavailable")

        context = AgentContext(
            session_id="s1",
            player_id="p1",
            world_service=StubWorld(),
            character_service=SimpleNamespace(get_nearby_characters=lambda *args: []),
            memory_service=object(),
            director_service=None,
            orchestration_policy=AgentOrchestrationPolicy(
                agent_error_response="Policy error response.",
                agent_error_stage="agent",
                agent_error_status="failed",
            ),
        )

        with patch("app.agent.core.game_agent", FailingAgent()), patch(
            "app.agent.core.get_context_builder_service",
            return_value=SimpleNamespace(build_agent_context=lambda session_id, text: "session context"),
        ):
            result = await process_player_input("观察", context)

        self.assertEqual(result.response, "Policy error response.")
        self.assertEqual(result.pipeline_events[0]["stage"], "agent")
        self.assertEqual(result.pipeline_events[0]["status"], "failed")
        self.assertIn("agent unavailable", result.pipeline_events[0]["message"])


@unittest.skipIf(
    _resolve_create_character_tool_metadata is None,
    f"optional dependency missing: {AGENT_CORE_IMPORT_ERROR}",
)
class AgentToolPolicyTests(unittest.TestCase):
    def test_tool_policy_controls_dynamic_creation_defaults(self):
        policy = AgentToolPolicy(
            tool_source="policy_source",
            create_character_tool_name="spawn_character",
            create_location_tool_name="spawn_location",
            default_character_archetype="scout",
            default_creation_context="policy character context",
            default_establish_relationships=False,
            default_location_context="policy location context",
        )
        context = SimpleNamespace(tool_policy=policy)

        character_metadata = _resolve_create_character_tool_metadata(
            name="Mira",
            archetype=None,
            creation_context=None,
            establish_relationships=None,
            agent_context=context,
        )
        location_metadata = _resolve_create_location_tool_metadata(
            name="Harbor Gate",
            creation_context=None,
            agent_context=context,
        )

        self.assertEqual(character_metadata["source"], "policy_source")
        self.assertEqual(character_metadata["tool"], "spawn_character")
        self.assertEqual(character_metadata["archetype"], "scout")
        self.assertEqual(character_metadata["context"], "policy character context")
        self.assertFalse(character_metadata["establish_relationships"])
        self.assertEqual(location_metadata["source"], "policy_source")
        self.assertEqual(location_metadata["tool"], "spawn_location")
        self.assertEqual(location_metadata["context"], "policy location context")

    def test_tool_policy_controls_input_templates_and_metadata(self):
        policy = AgentToolPolicy(
            tool_source="policy_source",
            move_to_input_template="go::{destination}",
            character_status_input_template="status::{character_name}",
            relationships_input_template="relations::{character_name}",
            create_character_input_template="spawn::{name}",
            create_location_input_template="place::{name}",
        )

        self.assertEqual(policy.metadata("inspect", clue="gear"), {
            "source": "policy_source",
            "tool": "inspect",
            "clue": "gear",
        })
        self.assertEqual(policy.move_to_input_text("market"), "go::market")
        self.assertEqual(policy.character_status_input_text("Elder"), "status::Elder")
        self.assertEqual(policy.relationships_input_text("Elder"), "relations::Elder")
        self.assertEqual(policy.create_character_input_text("Mira"), "spawn::Mira")
        self.assertEqual(policy.create_location_input_text("Harbor"), "place::Harbor")

    def test_explicit_tool_args_override_tool_policy_defaults(self):
        policy = AgentToolPolicy(
            default_character_archetype="scout",
            default_creation_context="policy character context",
            default_establish_relationships=False,
            default_location_context="policy location context",
        )

        character_metadata = _resolve_create_character_tool_metadata(
            name="Mira",
            archetype="guard",
            creation_context="explicit context",
            establish_relationships=True,
            policy=policy,
        )
        location_metadata = _resolve_create_location_tool_metadata(
            name="Harbor Gate",
            creation_context="explicit location context",
            policy=policy,
        )

        self.assertEqual(character_metadata["archetype"], "guard")
        self.assertEqual(character_metadata["context"], "explicit context")
        self.assertTrue(character_metadata["establish_relationships"])
        self.assertEqual(location_metadata["context"], "explicit location context")


@unittest.skipIf(_execute_tool_intent is None, f"optional dependency missing: {AGENT_CORE_IMPORT_ERROR}")
class AgentToolExecutionPolicyTests(unittest.IsolatedAsyncioTestCase):
    async def test_execute_tool_intent_uses_tool_policy_for_plan_and_unhandled_fallback(self):
        class ActionService:
            async def execute(self, **kwargs):
                return GameActionResult(
                    handled=False,
                    action="observation",
                    response="raw response",
                    response_fragment="",
                    tools_used=[],
                )

        policy = AgentToolPolicy(
            action_plan_source="policy_source",
            fallback_tool_name="policy_tool",
            unhandled_response="policy needs narration",
        )
        context = AgentContext(
            session_id="s1",
            player_id="p1",
            world_service=object(),
            character_service=object(),
            memory_service=object(),
            director_service=None,
            game_action_service=ActionService(),
            tool_policy=policy,
        )
        intent = IntentClassification(
            input_text="观察",
            action_type="tool",
            intent="observation",
            confidence=100,
            metadata={},
        )

        response = await _execute_tool_intent(context, intent)

        self.assertEqual(response, "policy needs narration")
        self.assertEqual(context.current_action_plan["constraints"]["source"], "policy_source")
        self.assertEqual(context.current_action_plan["tool_call_sequence"][0]["tool_name"], "policy_tool")


@unittest.skipIf(build_game_agent is None, f"optional dependency missing: {AGENT_CORE_IMPORT_ERROR}")
class GameAgentRuntimePolicyTests(unittest.TestCase):
    def test_build_game_agent_uses_injected_model_provider_and_factory(self):
        calls = []

        def model_provider(model_type):
            calls.append(("model", model_type))
            return "fake-model"

        def agent_factory(model, **kwargs):
            calls.append(("agent", model, kwargs["system_prompt"], kwargs["deps_type"].__name__))
            return SimpleNamespace(model=model, kwargs=kwargs)

        agent = build_game_agent(
            GameAgentRuntimePolicy(
                model_type="planner",
                system_prompt="custom prompt",
                model_provider=model_provider,
                agent_factory=agent_factory,
            )
        )

        self.assertEqual(agent.model, "fake-model")
        self.assertEqual(calls, [
            ("model", "planner"),
            ("agent", "fake-model", "custom prompt", "AgentContext"),
        ])


@unittest.skipIf(format_available_exits is None, f"optional dependency missing: {AGENT_CORE_IMPORT_ERROR}")
class AgentPromptFormattingTests(unittest.IsolatedAsyncioTestCase):
    async def test_available_exits_include_readable_name_and_tool_id(self):
        class StubWorld:
            async def get_location(self, session_id, location_id):
                if location_id == "market_gate":
                    return type("Location", (), {"id": "market_gate", "name": "Market Gate"})()
                return None

        text = await format_available_exits(StubWorld(), "s1", ["market_gate", "unknown_exit"])

        self.assertIn("Market Gate [id: market_gate]", text)
        self.assertIn("unknown_exit", text)

    async def test_available_exits_returns_none_label_without_connections(self):
        text = await format_available_exits(object(), "s1", [])

        self.assertEqual(text, "无")

    async def test_story_guidance_uses_policy_beat_limit(self):
        class Director:
            def get_outline(self, session_id):
                return SimpleNamespace(
                    theme="clock mystery",
                    current_act=1,
                    acts=[{"title": "Act One"}],
                )

            def get_current_beats(self, session_id):
                return [
                    SimpleNamespace(title="第一线索", description="调查钟楼"),
                    SimpleNamespace(title="第二线索", description="询问守望者"),
                    SimpleNamespace(title="第三线索", description="检查档案"),
                ]

        context = AgentContext(
            session_id="s1",
            player_id="p1",
            world_service=None,
            character_service=None,
            memory_service=None,
            director_service=Director(),
            orchestration_policy=AgentOrchestrationPolicy(story_guidance_beat_limit=2),
        )

        text = await _format_story_guidance(context)

        self.assertIn("第一线索", text)
        self.assertIn("第二线索", text)
        self.assertNotIn("第三线索", text)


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

    def test_conversation_history_uses_registered_projector_for_custom_event(self):
        class MemoryDB:
            def get_session_events(self, session_id, limit=100):
                return [
                    EventRow(
                        1,
                        "memory_event",
                        "守望者记得旧钟楼",
                        {"event_source": "memory", "importance": "high"},
                        ["watchman"],
                    )
                ]

        def project_memory(event):
            return {
                "id": event.id,
                "role": "memory",
                "sender": "Memory",
                "content": f"记忆：{event.description}",
                "timestamp": int(event.created_at.timestamp() * 1000),
                "metadata": {
                    "event_type": event.event_type,
                    "story_data": event.story_data,
                },
            }

        service = EventLogService(MemoryDB())
        service.register_conversation_projector("memory_event", project_memory)

        history = service.get_conversation_history("s1")

        self.assertEqual(history[0]["role"], "memory")
        self.assertEqual(history[0]["sender"], "Memory")
        self.assertEqual(history[0]["content"], "记忆：守望者记得旧钟楼")
        self.assertEqual(history[0]["metadata"]["story_data"]["importance"], "high")

    def test_replay_turns_use_registered_handler_for_custom_event(self):
        class MemoryReplayDB:
            def get_session_events(self, session_id, limit=100):
                return [
                    EventRow(
                        2,
                        "memory_event",
                        "记忆被唤起",
                        {"event_source": "memory", "memory_id": "m1"},
                        ["watchman"],
                    ),
                    EventRow(
                        1,
                        "player_action",
                        "询问旧钟楼",
                        {
                            "schema": "game_event.v1",
                            "intent": {"intent": "dialogue"},
                            "game_mode_plan": {"mode": "guided_free"},
                            "event_source": "p1",
                        },
                        ["p1"],
                    ),
                ]

        def attach_memory_event(context):
            current = context.current_turn
            self.assertIsNotNone(current)
            current.world_events.append(context.event)
            current.completed_at = context.event.created_at
            current.mode_update = {"memory_context": context.event.payload.get("memory_id")}
            return current

        service = EventLogService(MemoryReplayDB())
        service.register_replay_event_handler("memory_event", attach_memory_event)

        turns = service.get_replay_turns("s1")

        self.assertEqual(len(turns), 1)
        self.assertEqual(turns[0].intent["intent"], "dialogue")
        self.assertEqual(turns[0].world_events[0].event_type, "memory_event")
        self.assertEqual(turns[0].mode_update["memory_context"], "m1")

    def test_records_world_effect_with_registered_action_recorder(self):
        class WriteDB:
            def __init__(self):
                self.rows = []

            def save_story_event(self, **kwargs):
                self.rows.append(kwargs)
                return kwargs

        def record_weather_shift(context):
            if not context.metadata.get("visible"):
                return None
            return context.service.record_world_change(
                session_id=context.session_id,
                description=context.game_action_result.get("response", ""),
                source="weather_system",
                payload={
                    "kind": "weather_change",
                    "action": context.action,
                    "game_action_result": context.game_action_result,
                },
            )

        db = WriteDB()
        service = EventLogService(db)
        service.register_action_world_effect_recorder("weather_shift", record_weather_shift)

        service.record_action_world_effect(
            "s1",
            {
                "action": "weather_shift",
                "response": "雨势突然加重。",
                "metadata": {"visible": True, "intensity": "heavy"},
            },
        )
        service.record_action_world_effect(
            "s1",
            {
                "action": "weather_shift",
                "response": "无可见变化。",
                "metadata": {"visible": False},
            },
        )

        self.assertEqual(len(db.rows), 1)
        self.assertEqual(db.rows[0]["event_type"], "world_event")
        self.assertEqual(db.rows[0]["involved_character_ids"], ["weather_system"])
        story_data = db.rows[0]["story_data"]
        self.assertEqual(story_data["kind"], "weather_change")
        self.assertEqual(story_data["action"], "weather_shift")
        self.assertEqual(story_data["game_action_result"]["metadata"]["intensity"], "heavy")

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

    def test_database_config_policy_controls_default_url_and_environment_key(self):
        policy = DatabaseConfigPolicy(
            database_url_env_key="GAME_DATABASE_URL",
            default_data_dir_name="runtime_data",
            default_database_filename="story.db",
        )

        env_url = resolve_database_url(
            environ={"GAME_DATABASE_URL": " sqlite:///configured.db "},
            base_dir=Path("project-root"),
            policy=policy,
        )
        default_url = default_sqlite_database_url(Path("project-root"), policy=policy)

        self.assertEqual(env_url, "sqlite:///configured.db")
        self.assertTrue(default_url.endswith("/project-root/runtime_data/story.db"))

    def test_database_config_policy_controls_sqlite_prefix_memory_and_mask(self):
        from unittest.mock import patch

        policy = DatabaseConfigPolicy(
            sqlite_url_prefix="sqlite+aiosqlite:///",
            sqlite_memory_path="memory",
            password_mask="[hidden]",
        )

        with patch("app.services.database_config.Path.mkdir") as mkdir:
            ensure_sqlite_parent_dir("sqlite+aiosqlite:///memory", policy=policy)
            ensure_sqlite_parent_dir("sqlite+aiosqlite:///project-root/nested/story.db", policy=policy)

        mkdir.assert_called_once_with(parents=True, exist_ok=True)
        self.assertEqual(
            safe_database_url("postgresql://user:secret@localhost:5432/game", policy=policy),
            "postgresql://user:[hidden]@localhost:5432/game",
        )


if __name__ == "__main__":
    unittest.main()
