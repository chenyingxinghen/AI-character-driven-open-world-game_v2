import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path


V2_ROOT = Path(__file__).resolve().parents[1]
if str(V2_ROOT) not in sys.path:
    sys.path.insert(0, str(V2_ROOT))

from app.services.event_log import EventLogService
from app.services.game_action import GameActionService
from app.services.game_mode import GameModeService
from app.services.intent import IntentClassification, IntentService
from app.services.database_config import (
    default_sqlite_database_url,
    ensure_sqlite_parent_dir,
    resolve_database_url,
    safe_database_url,
)


class StubLocation:
    id = "town_square"
    name = "Town Square"
    description = "A central plaza."
    connections = ["market"]
    atmosphere = "calm"


class StubWorld:
    def __init__(self):
        self.moved_to = None

    async def get_current_location(self, session_id):
        return StubLocation()

    async def get_location(self, session_id, location_id):
        return type("Location", (), {"id": location_id, "name": location_id, "description": "A connected place."})()

    async def generate_location(self, session_id, location_name_or_id):
        location_id = location_name_or_id.lower().replace(" ", "_")
        return type("Location", (), {"id": location_id, "name": location_name_or_id, "description": "Generated."})()

    def move_player(self, session_id, location_id):
        self.moved_to = location_id
        return True


class StubCharacterDB:
    def get_session_characters(self, session_id):
        return []


class StubCharacterService:
    db = StubCharacterDB()

    def __init__(self):
        self.last_response_request = None

    def get_nearby_characters(self, location_id, session_id):
        return [type("Character", (), {"id": "elder", "name": "Elder"})()]

    def get_character(self, character_id):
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
        character_id = name.lower().replace(" ", "_")
        return type("Character", (), {
            "id": character_id,
            "name": name,
            "description": f"{archetype} generated at {location_id}",
        })()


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

    async def test_executes_movement_and_updates_world(self):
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
        self.assertEqual(world.moved_to, "market")
        self.assertIn("A connected place", result.response)
        self.assertTrue(result.metadata["success"])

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
        self.assertIn("新角色已创建", result.response)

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
        self.assertIn("新地点已创建", result.response)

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

    async def test_executes_relationship_query_without_llm(self):
        service = GameActionService()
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
            character_service=StubCharacterService(),
            memory_service=StubMemoryService(),
        )

        self.assertTrue(result.handled)
        self.assertEqual(result.action, "relationship_query")
        self.assertIn("Merchant", result.response)
        self.assertEqual(result.metadata["relationship_count"], 1)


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
        self.assertEqual(npc_data["game_action_result"]["action"], "observation")

    def test_replay_turns_group_player_response_and_world_events(self):
        turns = EventLogService(ReplayDB()).get_replay_turns("s1")

        self.assertEqual(len(turns), 1)
        self.assertEqual(turns[0].intent["intent"], "observation")
        self.assertEqual(turns[0].game_mode_plan["mode"], "free")
        self.assertEqual(turns[0].response_event.summary, "你观察四周")
        self.assertEqual(len(turns[0].world_events), 1)
        self.assertEqual(turns[0].mode_update["mode"], "free")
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
