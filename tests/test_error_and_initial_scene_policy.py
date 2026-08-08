import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch


V2_ROOT = Path(__file__).resolve().parents[1]
if str(V2_ROOT) not in sys.path:
    sys.path.insert(0, str(V2_ROOT))

from app import main
from app.core.session_utils import SessionPayloadPolicy


class Manager:
    def __init__(self):
        self.sent_messages = []

    async def send_message(self, ws, message_type, payload):
        self.sent_messages.append((ws, message_type, payload))


class ErrorAndInitialScenePolicyTests(unittest.IsolatedAsyncioTestCase):
    async def test_error_push_policy_controls_message_type_and_payload_key(self):
        manager = Manager()
        policy = main.ErrorPushPolicy(
            message_type="failure",
            session_payload_policy=SessionPayloadPolicy(error_message_key="detail"),
        )

        with patch.object(main, "manager", manager):
            await main.send_error("ws-1", "Broken session", policy=policy, code="E_SESSION")

        self.assertEqual(manager.sent_messages, [(
            "ws-1",
            "failure",
            {
                "detail": "Broken session",
                "code": "E_SESSION",
            },
        )])

    async def test_session_policy_controls_initial_scene_pipeline_update(self):
        scene_calls = []

        class SceneService:
            async def generate_initial_scene(self, **kwargs):
                scene_calls.append(kwargs)
                return SimpleNamespace(narration="start", player_guidance="go")

        def create_record(db, player_id, session_name, game_mode):
            return "s1", SimpleNamespace(
                id="s1",
                player_id=player_id,
                session_name=session_name,
                game_mode=game_mode,
            )

        send_pipeline_update = AsyncMock()

        with patch("app.main.create_session_record", side_effect=create_record), patch(
            "app.main.get_initial_scene_service",
            return_value=SceneService(),
        ), patch("app.main.send_pipeline_update", new=send_pipeline_update), patch(
            "app.main.send_session_created",
            new=AsyncMock(),
        ), patch("app.main.send_scene_state", new=AsyncMock()), patch(
            "app.main.persist_and_send_initial_narration",
            new=AsyncMock(),
        ), patch("app.main.generate_and_send_initial_outline", new=AsyncMock()):
            await main.handle_create_session(
                ws="ws-1",
                payload={"userId": "hero", "gameMode": "guided"},
                db="db",
                world_service="world",
                event_log_service="event_log",
                policy=main.SessionLifecyclePolicy(
                    initial_scene_policy=main.InitialScenePolicy(
                        pipeline_stage="opening",
                        pipeline_status="queued",
                        pipeline_message="Drafting entrypoint",
                    ),
                ),
            )

        send_pipeline_update.assert_awaited_once_with(
            "ws-1",
            "opening",
            "queued",
            "Drafting entrypoint",
        )
        self.assertEqual(scene_calls[0]["session_id"], "s1")
        self.assertEqual(scene_calls[0]["game_mode"], "guided")


if __name__ == "__main__":
    unittest.main()
