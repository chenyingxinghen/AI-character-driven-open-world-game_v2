import asyncio
import json
import os
import socket
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

try:
    import uvicorn
    import websockets
except ModuleNotFoundError as exc:
    raise unittest.SkipTest(f"optional websocket test dependency missing: {exc.name}") from exc


V2_ROOT = Path(__file__).resolve().parents[1]
if str(V2_ROOT) not in sys.path:
    sys.path.insert(0, str(V2_ROOT))

os.environ.setdefault("TEST_MODE", "true")

try:
    from app.services.database import DatabaseService
except ModuleNotFoundError as exc:
    raise unittest.SkipTest(f"optional websocket test dependency missing: {exc.name}") from exc


class StubScenePackage:
    narration = "你站在宁静的广场中央。"
    player_guidance = "先观察四周，或与守望者交谈。"


class StubResult:
    def __init__(self, response: str, thought: str = "deterministic-path"):
        self.response = response
        self.thought = thought
        self.tools_used = ["get_world_state"]
        self.debug_info = []
        self.tool_stats = {"total_executions": 1, "success_rate": 100, "tools": ["get_world_state"]}
        self.director_intervention = None
        self.pipeline_events = [
            {"stage": "domain", "status": "completed", "message": "Handled by stubbed game action"},
            {"stage": "narrative", "status": "completed", "message": "Narrative rendered"},
        ]
        self.game_action_result = {
            "action": "observation",
            "handled": True,
            "response": response,
            "metadata": {"source": "test"},
        }


class StubBeat:
    def __init__(self, beat_id: str, title: str, description: str, completion_conditions: list[str]):
        self.id = beat_id
        self.title = title
        self.description = description
        self.completion_conditions = completion_conditions
        self.is_completed = False


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class WebSocketSessionFlowTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        fd, temp_path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        cls.temp_db_path = temp_path
        cls.db_url = f"sqlite:///{Path(temp_path).as_posix()}"
        os.environ["DATABASE_URL"] = cls.db_url
        DatabaseService._instance = None

        db = DatabaseService.get_instance(cls.db_url)

        class StubWorldService:
            def __init__(self, database):
                self.db = database

            async def get_current_location(self, session_id):
                return self.db.get_location("town_square")

            async def get_location(self, session_id, location_id):
                return self.db.get_location(location_id)

            async def generate_location(self, session_id, location_name_or_id):
                location_id = location_name_or_id.lower().replace(" ", "_")
                existing = self.db.get_location(location_id)
                if existing:
                    return existing
                return self.db.save_location(
                    session_id=session_id,
                    location_id=location_id,
                    name=location_name_or_id,
                    description=f"{location_name_or_id} generated for integration test.",
                    region="generated_region",
                    atmosphere="neutral",
                    connections=[],
                )

            def get_world_state_snapshot(self, session_id):
                game_time = SimpleNamespace(
                    day=1,
                    hour=9,
                    minute=0,
                    year=1,
                    season=SimpleNamespace(value="spring"),
                    format_time=lambda: "Day 1, 09:00",
                )
                return SimpleNamespace(
                    weather=SimpleNamespace(value="clear"),
                    atmosphere="calm",
                    game_time=game_time,
                )

        class StubCharacterService:
            def __init__(self):
                self.memory_service = object()
                self.db = SimpleNamespace(
                    get_session_characters=lambda session_id: [
                        SimpleNamespace(id="elder", name="Elder"),
                        SimpleNamespace(id="guide", name="Guide"),
                    ]
                )

            def get_character(self, character_id, session_id=None):
                return None

            def get_nearby_characters(self, location_id, session_id):
                return [
                    SimpleNamespace(id="elder", name="Elder"),
                    SimpleNamespace(id="guide", name="Guide"),
                ]

        class StubInitialSceneService:
            async def generate_initial_scene(self, **kwargs):
                db.save_location(
                    session_id=kwargs["session_id"],
                    location_id="town_square",
                    name="Town Square",
                    description="A calm square at the center of town.",
                    region="starter_region",
                    atmosphere="calm",
                    connections=["market"],
                )
                db.update_session_location(kwargs["session_id"], "town_square")
                return StubScenePackage()

        class StubRecapService:
            async def get_recent_recaps(self, session_id, limit=5):
                return []

            async def generate_session_summary(self, session_id):
                return None

            async def generate_recap(self, session_id, title="冒险开始", time_range_hours=1):
                return None

            async def should_generate_recap(self, session_id, min_events=5, min_time_hours=1):
                return False

            async def auto_generate_contextual_recap(self, session_id):
                return None

        class StubDirectorService:
            def __init__(self):
                self.beats_by_session = {}
                self.outlines_by_session = {}

            async def generate_story_outline(self, **kwargs):
                session_id = kwargs["session_id"]
                outline = SimpleNamespace(
                    id=f"outline_{session_id}",
                    session_id=session_id,
                    title="Test Outline",
                    theme=kwargs.get("theme", "fantasy"),
                    setting=kwargs.get("setting", "fantasy"),
                    main_conflict="A test conflict",
                    acts=[
                        {"id": "act_1", "title": "Opening", "description": "Meet the world", "objectives": [], "key_scenes": []},
                        {"id": "act_2", "title": "Pressure", "description": "Escalate tension", "objectives": [], "key_scenes": []},
                    ],
                    key_characters=["Guide"],
                    story_beats=[],
                    current_act=1,
                    created_at=None,
                    updated_at=None,
                    dict=lambda: {
                        "id": f"outline_{session_id}",
                        "session_id": session_id,
                        "title": "Test Outline",
                        "theme": kwargs.get("theme", "fantasy"),
                        "setting": kwargs.get("setting", "fantasy"),
                        "main_conflict": "A test conflict",
                        "acts": [
                            {"id": "act_1", "title": "Opening", "description": "Meet the world", "objectives": [], "key_scenes": []},
                            {"id": "act_2", "title": "Pressure", "description": "Escalate tension", "objectives": [], "key_scenes": []},
                        ],
                        "key_characters": ["Guide"],
                        "story_beats": [],
                        "current_act": 1,
                        "created_at": None,
                        "updated_at": None,
                    },
                )
                self.outlines_by_session[session_id] = outline
                self.beats_by_session[session_id] = [
                    StubBeat("beat_first_contact", "First Contact", "Talk to the guide.", ["talk_to_npc"]),
                    StubBeat("beat_accept_call", "The Call", "Accept the mission.", ["receive_quest"]),
                ]
                return outline

            def get_outline(self, session_id):
                return self.outlines_by_session.get(session_id)

            def get_current_beats(self, session_id):
                return [beat for beat in self.beats_by_session.get(session_id, []) if not beat.is_completed]

            def complete_beat(self, session_id, beat_id):
                for beat in self.beats_by_session.get(session_id, []):
                    if beat.id == beat_id:
                        beat.is_completed = True
                        return beat
                return None

        director_service = StubDirectorService()

        async def stub_process_player_input(input_text, context):
            action = context.intent.intent if context.intent else "unknown"
            normalized = input_text.lower()
            if "你好" in input_text or "elder" in normalized or "guide" in normalized:
                response = "你与向导完成了一次简短交谈。"
                action = "dialogue"
            elif "任务" in input_text or "quest" in normalized:
                response = "你表示愿意接受当前任务。"
                action = "guidance_request"
            elif "创建" in input_text:
                response = "世界接纳了你的新设定。"
                action = "creation"
            else:
                response = "你仔细观察了广场，风声很轻。"
                action = "observation"

            result = StubResult(response)
            result.game_action_result["action"] = action
            result.game_action_result["response"] = response
            return result

        cls.patches = [
            patch("app.main.get_world_service", return_value=StubWorldService(db)),
            patch("app.main.get_character_service", return_value=StubCharacterService()),
            patch("app.main.get_initial_scene_service", return_value=StubInitialSceneService()),
            patch("app.main.get_recap_service", return_value=StubRecapService()),
            patch("app.main.process_player_input", new=AsyncMock(side_effect=stub_process_player_input)),
            patch("app.main._director_service", director_service),
        ]
        for active_patch in cls.patches:
            active_patch.start()

        from app.main import app

        cls.port = _find_free_port()
        cls.server = uvicorn.Server(
            uvicorn.Config(app, host="127.0.0.1", port=cls.port, log_level="warning")
        )
        cls.server_thread = threading.Thread(target=cls.server.run, daemon=True)
        cls.server_thread.start()

        deadline = time.time() + 10
        while time.time() < deadline:
            if cls.server.started:
                break
            time.sleep(0.1)
        else:
            raise RuntimeError("Timed out waiting for test server to start")

    @classmethod
    def tearDownClass(cls):
        cls.server.should_exit = True
        cls.server_thread.join(timeout=10)
        if DatabaseService._instance is not None:
            DatabaseService._instance.engine.dispose()

        for active_patch in reversed(cls.patches):
            active_patch.stop()

        DatabaseService._instance = None
        os.environ.pop("DATABASE_URL", None)
        try:
            os.remove(cls.temp_db_path)
        except FileNotFoundError:
            pass

        super().tearDownClass()

    async def _receive_until(self, websocket, message_type, limit=20):
        for _ in range(limit):
            raw_payload = await asyncio.wait_for(websocket.recv(), timeout=5)
            payload = json.loads(raw_payload)
            if payload["type"] == message_type:
                return payload
        self.fail(f"Did not receive message type {message_type}")

    async def _create_session(self, websocket, game_mode: str, session_name: str):
        await websocket.send(json.dumps({
            "type": "create_session",
            "payload": {
                "userId": "tester",
                "sessionName": session_name,
                "gameMode": game_mode,
                "setting": "fantasy",
            },
        }))
        created = await self._receive_until(websocket, "session_created")
        scene = await self._receive_until(websocket, "scene_update")
        narration = await self._receive_until(websocket, "character_response")
        outline = await self._receive_until(websocket, "story_outline_updated")
        return created, scene, narration, outline

    async def _send_player_input(self, websocket, session_id: str, input_text: str):
        await websocket.send(json.dumps({
            "type": "player_input",
            "payload": {
                "sessionId": session_id,
                "playerId": "tester",
                "input": input_text,
            },
        }))
        return await self._receive_until(websocket, "character_response")

    async def test_create_play_reload_and_replay_session_over_websocket(self):
        uri = f"ws://127.0.0.1:{self.port}/ws"
        async with websockets.connect(uri) as websocket:
            connection = json.loads(await websocket.recv())
            self.assertEqual(connection["type"], "connection_status")

            created, scene, narration, outline = await self._create_session(websocket, "guided", "Integration Flow")
            session_id = created["payload"]["sessionId"]
            self.assertEqual(created["payload"]["sessionName"], "Integration Flow")
            self.assertEqual(created["payload"]["conversations"], [])
            self.assertEqual(scene["payload"]["title"], "Town Square")
            self.assertIn("宁静的广场", narration["payload"]["content"])
            self.assertEqual(outline["payload"]["outline"]["title"], "Test Outline")
            response = await self._send_player_input(websocket, session_id, "观察周围")
            self.assertIn("仔细观察了广场", response["payload"]["content"])

            await websocket.send(json.dumps({
                "type": "request_replay_turns",
                "payload": {"sessionId": session_id, "limit": 20},
            }))
            replay_turns = await self._receive_until(websocket, "replay_turns")
            self.assertGreaterEqual(len(replay_turns["payload"]["turns"]), 1)
            self.assertIn("宁静的广场", replay_turns["payload"]["turns"][0]["world_events"][0]["summary"])

            await websocket.send(json.dumps({
                "type": "request_replay_timeline",
                "payload": {"sessionId": session_id, "limit": 20},
            }))
            replay_timeline = await self._receive_until(websocket, "replay_timeline")
            self.assertGreaterEqual(len(replay_timeline["payload"]["events"]), 3)
            self.assertEqual(replay_timeline["payload"]["events"][0]["payload"]["kind"], "initial_scene")

            await websocket.send(json.dumps({
                "type": "load_session",
                "payload": {"sessionId": session_id},
            }))
            loaded = await self._receive_until(websocket, "session_created")
            self.assertEqual(loaded["payload"]["sessionId"], session_id)
            self.assertGreaterEqual(len(loaded["payload"]["conversations"]), 3)
            self.assertIn("宁静的广场", loaded["payload"]["conversations"][0]["content"])

    async def test_free_mode_adds_exploration_suffix_after_observation_turn(self):
        uri = f"ws://127.0.0.1:{self.port}/ws"
        async with websockets.connect(uri) as websocket:
            _ = json.loads(await websocket.recv())
            created, _, _, _ = await self._create_session(websocket, "free", "Free Mode Session")
            session_id = created["payload"]["sessionId"]

            response = await self._send_player_input(websocket, session_id, "观察周围")
            content = response["payload"]["content"]
            self.assertIn("仔细观察了广场", content)
            self.assertIn("[探索建议]", content)
            self.assertIn("[创意活跃度]", content)

    async def test_guided_mode_returns_light_guidance_for_guidance_request(self):
        uri = f"ws://127.0.0.1:{self.port}/ws"
        async with websockets.connect(uri) as websocket:
            _ = json.loads(await websocket.recv())
            created, _, _, _ = await self._create_session(websocket, "guided", "Guided Mode Session")
            session_id = created["payload"]["sessionId"]

            response = await self._send_player_input(websocket, session_id, "我现在该做什么？")
            content = response["payload"]["content"]
            self.assertIn("[轻量指引]", content)
            self.assertIn("First Contact", content)

    async def test_player_input_reports_turn_pipeline_lifecycle(self):
        uri = f"ws://127.0.0.1:{self.port}/ws"
        async with websockets.connect(uri) as websocket:
            _ = json.loads(await websocket.recv())
            created, _, _, _ = await self._create_session(websocket, "guided", "Turn Pipeline Session")
            session_id = created["payload"]["sessionId"]

            await websocket.send(json.dumps({
                "type": "player_input",
                "payload": {
                    "sessionId": session_id,
                    "playerId": "tester",
                    "input": "观察周围",
                },
            }))

            turn_processing = await self._receive_until(websocket, "pipeline_update")
            self.assertEqual(turn_processing["payload"]["stage"], "turn")
            self.assertEqual(turn_processing["payload"]["status"], "processing")

            response = await self._receive_until(websocket, "character_response")
            self.assertIn("仔细观察了广场", response["payload"]["content"])

            turn_completed = None
            for _ in range(10):
                raw_payload = await asyncio.wait_for(websocket.recv(), timeout=5)
                payload = json.loads(raw_payload)
                if (
                    payload["type"] == "pipeline_update"
                    and payload["payload"].get("stage") == "turn"
                    and payload["payload"].get("status") == "completed"
                ):
                    turn_completed = payload
                    break

            self.assertIsNotNone(turn_completed)

    async def test_script_mode_completes_story_beat_on_dialogue_turn(self):
        uri = f"ws://127.0.0.1:{self.port}/ws"
        async with websockets.connect(uri) as websocket:
            _ = json.loads(await websocket.recv())
            created, _, _, _ = await self._create_session(websocket, "script", "Script Mode Session")
            session_id = created["payload"]["sessionId"]

            response = await self._send_player_input(websocket, session_id, "和 Elder 说你好")
            content = response["payload"]["content"]
            self.assertIn("[剧情推进]", content)
            self.assertIn("First Contact", content)

            await websocket.send(json.dumps({
                "type": "request_replay_timeline",
                "payload": {"sessionId": session_id, "limit": 20},
            }))
            replay_timeline = await self._receive_until(websocket, "replay_timeline")
            summaries = [event["summary"] for event in replay_timeline["payload"]["events"]]
            self.assertIn("剧情节点完成：First Contact", summaries)

    async def test_load_session_returns_error_for_missing_session(self):
        uri = f"ws://127.0.0.1:{self.port}/ws"
        async with websockets.connect(uri) as websocket:
            _ = json.loads(await websocket.recv())

            await websocket.send(json.dumps({
                "type": "load_session",
                "payload": {"sessionId": "missing-session"},
            }))
            error = await self._receive_until(websocket, "error")

            self.assertEqual(error["payload"]["message"], "Session not found")

    async def test_player_input_returns_error_for_missing_session(self):
        uri = f"ws://127.0.0.1:{self.port}/ws"
        async with websockets.connect(uri) as websocket:
            _ = json.loads(await websocket.recv())

            await websocket.send(json.dumps({
                "type": "player_input",
                "payload": {
                    "sessionId": "missing-session",
                    "playerId": "tester",
                    "input": "观察周围",
                },
            }))
            error = await self._receive_until(websocket, "error")

            self.assertEqual(error["payload"]["message"], "Session not found")
            self.assertEqual(error["payload"]["sessionId"], "missing-session")

            turn_update = None
            try:
                for _ in range(3):
                    raw_payload = await asyncio.wait_for(websocket.recv(), timeout=0.2)
                    payload = json.loads(raw_payload)
                    if (
                        payload["type"] == "pipeline_update"
                        and payload["payload"].get("stage") == "turn"
                    ):
                        turn_update = payload
                        break
            except asyncio.TimeoutError:
                pass

            self.assertIsNone(turn_update)

    async def test_create_session_failure_keeps_websocket_usable(self):
        uri = f"ws://127.0.0.1:{self.port}/ws"
        async with websockets.connect(uri) as websocket:
            _ = json.loads(await websocket.recv())

            with patch("app.main.handle_create_session", new=AsyncMock(side_effect=RuntimeError("creation boom"))):
                await websocket.send(json.dumps({
                    "type": "create_session",
                    "payload": {
                        "userId": "tester",
                        "sessionName": "Broken Creation",
                        "gameMode": "guided",
                        "setting": "fantasy",
                    },
                }))

                creation_error = None
                error = None
                for _ in range(10):
                    raw_payload = await asyncio.wait_for(websocket.recv(), timeout=5)
                    payload = json.loads(raw_payload)
                    if (
                        payload["type"] == "pipeline_update"
                        and payload["payload"].get("stage") == "narrative"
                        and payload["payload"].get("status") == "error"
                    ):
                        creation_error = payload
                    if payload["type"] == "error":
                        error = payload
                    if creation_error and error:
                        break

                self.assertIsNotNone(creation_error)
                self.assertEqual(error["payload"]["message"], "Session creation failed")
                self.assertIn("creation boom", error["payload"]["detail"])

                await websocket.send(json.dumps({"type": "ping", "payload": {}}))
                pong = await self._receive_until(websocket, "pong")
                self.assertEqual(pong["type"], "pong")

    async def test_player_turn_failure_keeps_websocket_usable(self):
        uri = f"ws://127.0.0.1:{self.port}/ws"
        async with websockets.connect(uri) as websocket:
            _ = json.loads(await websocket.recv())
            created, _, _, _ = await self._create_session(websocket, "guided", "Recoverable Turn Error")
            session_id = created["payload"]["sessionId"]

            with patch("app.main.handle_player_input_turn", new=AsyncMock(side_effect=RuntimeError("boom"))):
                await websocket.send(json.dumps({
                    "type": "player_input",
                    "payload": {
                        "sessionId": session_id,
                        "playerId": "tester",
                        "input": "观察周围",
                    },
                }))

                turn_error = None
                error = None
                for _ in range(10):
                    raw_payload = await asyncio.wait_for(websocket.recv(), timeout=5)
                    payload = json.loads(raw_payload)
                    if (
                        payload["type"] == "pipeline_update"
                        and payload["payload"].get("stage") == "turn"
                        and payload["payload"].get("status") == "error"
                    ):
                        turn_error = payload
                    if payload["type"] == "error":
                        error = payload
                    if turn_error and error:
                        break

                self.assertIsNotNone(turn_error)
                self.assertEqual(error["payload"]["message"], "Player turn failed")
                self.assertEqual(error["payload"]["sessionId"], session_id)

                await websocket.send(json.dumps({"type": "ping", "payload": {}}))
                pong = await self._receive_until(websocket, "pong")
                self.assertEqual(pong["type"], "pong")

    async def test_request_game_state_returns_error_for_missing_session(self):
        uri = f"ws://127.0.0.1:{self.port}/ws"
        async with websockets.connect(uri) as websocket:
            _ = json.loads(await websocket.recv())

            await websocket.send(json.dumps({
                "type": "request_game_state",
                "payload": {"sessionId": "missing-session"},
            }))
            error = await self._receive_until(websocket, "error")

            self.assertEqual(error["payload"]["message"], "Session not found")

    async def test_request_character_data_requires_existing_session(self):
        uri = f"ws://127.0.0.1:{self.port}/ws"
        async with websockets.connect(uri) as websocket:
            _ = json.loads(await websocket.recv())

            await websocket.send(json.dumps({
                "type": "request_character_data",
                "payload": {"characterId": "ghost"},
            }))
            error = await self._receive_until(websocket, "error")

            self.assertEqual(error["payload"]["message"], "Session ID is required for character data")

    async def test_request_character_data_returns_error_for_missing_character(self):
        uri = f"ws://127.0.0.1:{self.port}/ws"
        async with websockets.connect(uri) as websocket:
            _ = json.loads(await websocket.recv())
            created, _, _, _ = await self._create_session(websocket, "guided", "Character Data Error")
            session_id = created["payload"]["sessionId"]

            await websocket.send(json.dumps({
                "type": "request_character_data",
                "payload": {"sessionId": session_id, "characterId": "ghost"},
            }))
            error = await self._receive_until(websocket, "error")

            self.assertEqual(error["payload"]["message"], "Character not found")
            self.assertEqual(error["payload"]["characterId"], "ghost")
