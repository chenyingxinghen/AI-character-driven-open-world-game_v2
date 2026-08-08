import sys
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch


V2_ROOT = Path(__file__).resolve().parents[1]
if str(V2_ROOT) not in sys.path:
    sys.path.insert(0, str(V2_ROOT))

from app.core.request_context import RequestContextPolicy
from app.core.websocket_payloads import WebSocketPayloadPolicy
from app import main


def _recap(title="Existing", summary="Earlier events."):
    return SimpleNamespace(
        id=f"recap-{title}",
        session_id="s1",
        title=title,
        summary=summary,
        key_events=[],
        character_developments=[],
        start_time=datetime(2026, 1, 1, 9, 0, 0),
        end_time=datetime(2026, 1, 1, 10, 0, 0),
        created_at=datetime(2026, 1, 1, 10, 5, 0),
    )


class SessionLifecyclePolicyTests(unittest.IsolatedAsyncioTestCase):
    def test_policy_controls_conversation_history_limit(self):
        calls = []

        class EventLog:
            def __init__(self, db):
                self.db = db

            def get_conversation_history(self, session_id, limit):
                calls.append((self.db, session_id, limit))
                return [{"id": "m1"}]

        with patch.object(main.DatabaseService, "get_instance", return_value="db"), patch(
            "app.main.EventLogService",
            side_effect=lambda db: EventLog(db),
        ):
            history = main._story_events_to_conversations(
                "s1",
                policy=main.SessionLifecyclePolicy(conversation_history_limit=7),
            )

        self.assertEqual(history, [{"id": "m1"}])
        self.assertEqual(calls, [("db", "s1", 7)])

    async def test_policy_controls_loaded_recap_defaults(self):
        sent_messages = []

        class Manager:
            async def send_message(self, ws, message_type, payload):
                sent_messages.append((ws, message_type, payload))

        class RecapService:
            def __init__(self):
                self.recent_calls = []
                self.generated_calls = []

            async def get_recent_recaps(self, session_id, limit):
                self.recent_calls.append((session_id, limit))
                return []

            async def generate_session_summary(self, session_id):
                return None

            async def generate_recap(self, session_id, title, time_range_hours):
                self.generated_calls.append((session_id, title, time_range_hours))
                return None

        recap_service = RecapService()
        policy = main.SessionLifecyclePolicy(
            loaded_recaps_limit=3,
            initial_recap_title="Policy Start",
            initial_recap_time_range_hours=2,
        )

        with patch("app.main.get_recap_service", return_value=recap_service), patch.object(
            main,
            "manager",
            Manager(),
        ):
            await main.send_loaded_session_recaps_and_summary("ws-1", "s1", policy=policy)

        self.assertEqual(recap_service.recent_calls, [("s1", 3)])
        self.assertEqual(recap_service.generated_calls, [("s1", "Policy Start", 2)])
        self.assertEqual(sent_messages[0][1], "initial_recaps_loaded")

    async def test_policy_controls_session_created_payload_keys(self):
        sent_messages = []

        class Manager:
            async def send_message(self, ws, message_type, payload):
                sent_messages.append((ws, message_type, payload))

        session = SimpleNamespace(
            player_id="hero",
            session_name="Policy Session",
            game_mode="guided",
        )
        policy = main.SessionLifecyclePolicy(
            session_created_message_type="created",
            session_created_session_id_key="sid",
            session_created_player_id_key="pid",
            session_created_session_name_key="title",
            session_created_game_mode_key="mode",
            session_created_conversations_key="history",
        )

        with patch.object(main, "manager", Manager()):
            await main.send_session_created(
                "ws-1",
                session,
                "s1",
                conversations=[{"id": "c1"}],
                policy=policy,
            )

        self.assertEqual(sent_messages, [
            (
                "ws-1",
                "created",
                {
                    "sid": "s1",
                    "pid": "hero",
                    "title": "Policy Session",
                    "mode": "guided",
                    "history": [{"id": "c1"}],
                },
            )
        ])

    async def test_policy_controls_recap_and_load_warning_message_contract(self):
        sent_messages = []

        class Manager:
            async def send_message(self, ws, message_type, payload):
                sent_messages.append((ws, message_type, payload))

        class RecapService:
            async def get_recent_recaps(self, session_id, limit):
                raise RuntimeError("recap load failed")

            async def generate_session_summary(self, session_id):
                return None

            async def generate_recap(self, session_id, title, time_range_hours):
                return None

        policy = main.SessionLifecyclePolicy(
            load_warning_message_type="load_warn",
            initial_recaps_loaded_message_type="recaps_loaded",
            recaps_payload_key="items",
            recaps_load_warning_stage="recap_stage",
            recaps_load_warning_message="recap warning",
            websocket_payload_policy=WebSocketPayloadPolicy(
                session_id_key="sid",
                warning_stage_key="phase",
                warning_message_key="detail",
            ),
        )

        with patch("app.main.get_recap_service", return_value=RecapService()), patch.object(
            main,
            "manager",
            Manager(),
        ):
            await main.send_loaded_session_recaps_and_summary("ws-1", "s1", policy=policy)

        self.assertEqual(sent_messages[0][1], "load_warn")
        self.assertEqual(sent_messages[0][2]["sid"], "s1")
        self.assertEqual(sent_messages[0][2]["phase"], "recap_stage")
        self.assertEqual(sent_messages[0][2]["detail"], "recap warning")
        self.assertEqual(sent_messages[1], ("ws-1", "recaps_loaded", {"items": []}))

    async def test_policy_controls_session_load_warning_stage_and_texts(self):
        sent_messages = []

        class Manager:
            async def send_message(self, ws, message_type, payload):
                sent_messages.append((ws, message_type, payload))

        class SummaryAndInitialRecapFailure:
            async def get_recent_recaps(self, session_id, limit):
                return []

            async def generate_session_summary(self, session_id):
                raise RuntimeError("summary failed")

            async def generate_recap(self, session_id, title, time_range_hours):
                raise RuntimeError("initial recap failed")

        class RecapPolicyFailure:
            async def get_recent_recaps(self, session_id, limit):
                return [_recap()]

            async def generate_session_summary(self, session_id):
                return None

            async def should_generate_recap(self, session_id, min_events, min_time_hours):
                raise RuntimeError("policy failed")

        class AutoRecapFailure:
            async def get_recent_recaps(self, session_id, limit):
                return [_recap()]

            async def generate_session_summary(self, session_id):
                return None

            async def should_generate_recap(self, session_id, min_events, min_time_hours):
                return True

            async def auto_generate_contextual_recap(self, session_id):
                raise RuntimeError("auto failed")

        policy = main.SessionLifecyclePolicy(
            load_warning_message_type="warn",
            summary_load_warning_stage="sum_stage",
            summary_load_warning_message="summary warning",
            initial_recap_warning_stage="initial_stage",
            initial_recap_warning_message="initial warning",
            recap_policy_warning_stage="policy_stage",
            recap_policy_warning_message="policy warning",
            auto_recap_warning_stage="auto_stage",
            auto_recap_warning_message="auto warning",
            websocket_payload_policy=WebSocketPayloadPolicy(
                warning_stage_key="phase",
                warning_message_key="detail",
            ),
        )

        with patch.object(main, "manager", Manager()):
            with patch("app.main.get_recap_service", return_value=SummaryAndInitialRecapFailure()):
                await main.send_loaded_session_recaps_and_summary("ws-1", "s1", policy=policy)
            with patch("app.main.get_recap_service", return_value=RecapPolicyFailure()):
                await main.send_loaded_session_recaps_and_summary("ws-1", "s1", policy=policy)
            with patch("app.main.get_recap_service", return_value=AutoRecapFailure()):
                await main.send_loaded_session_recaps_and_summary("ws-1", "s1", policy=policy)

        warnings = [
            payload
            for _ws, message_type, payload in sent_messages
            if message_type == "warn"
        ]
        self.assertEqual(
            [(warning["phase"], warning["detail"]) for warning in warnings],
            [
                ("sum_stage", "summary warning"),
                ("initial_stage", "initial warning"),
                ("policy_stage", "policy warning"),
                ("auto_stage", "auto warning"),
            ],
        )

    async def test_policy_controls_recap_generation_thresholds(self):
        class RecapService:
            def __init__(self):
                self.should_calls = []

            async def should_generate_recap(self, session_id, min_events, min_time_hours):
                self.should_calls.append((session_id, min_events, min_time_hours))
                return False

        recap_service = RecapService()
        callbacks = main.build_post_commit_callbacks(
            ws="ws-1",
            session_id="s1",
            world_service=object(),
            policy=main.SessionLifecyclePolicy(
                auto_recap_min_events=9,
                auto_recap_min_time_hours=4,
            ),
        )

        with patch("app.main.get_recap_service", return_value=recap_service):
            await callbacks[-1](SimpleNamespace())

        self.assertEqual(recap_service.should_calls, [("s1", 9, 4)])

    async def test_policy_controls_default_session_name(self):
        created_sessions = []

        class SceneService:
            async def generate_initial_scene(self, **kwargs):
                return SimpleNamespace(narration="start", player_guidance="go")

        def create_record(db, player_id, session_name, game_mode):
            created_sessions.append((db, player_id, session_name, game_mode))
            return "s1", SimpleNamespace(
                id="s1",
                player_id=player_id,
                session_name=session_name,
                game_mode=game_mode,
            )

        with patch("app.main.create_session_record", side_effect=create_record), patch(
            "app.main.get_initial_scene_service",
            return_value=SceneService(),
        ), patch("app.main.send_session_created", new=AsyncMock()), patch(
            "app.main.send_scene_state",
            new=AsyncMock(),
        ), patch("app.main.persist_and_send_initial_narration", new=AsyncMock()), patch(
            "app.main.generate_and_send_initial_outline",
            new=AsyncMock(),
        ):
            await main.handle_create_session(
                ws="ws-1",
                payload={"userId": "hero", "gameMode": "free"},
                db="db",
                world_service="world",
                event_log_service="event_log",
                policy=main.SessionLifecyclePolicy(default_session_name="Policy Adventure"),
            )

        self.assertEqual(created_sessions, [("db", "hero", "Policy Adventure", "free")])

    async def test_policy_controls_create_session_request_keys(self):
        created_sessions = []
        scene_calls = []

        class SceneService:
            async def generate_initial_scene(self, **kwargs):
                scene_calls.append(kwargs)
                return SimpleNamespace(narration="start", player_guidance="go")

        def create_record(db, player_id, session_name, game_mode):
            created_sessions.append((db, player_id, session_name, game_mode))
            return "s1", SimpleNamespace(
                id="s1",
                player_id=player_id,
                session_name=session_name,
                game_mode=game_mode,
            )

        policy = main.SessionLifecyclePolicy(
            request_context_policy=RequestContextPolicy(
                user_id_key="uid",
                game_mode_key="mode",
                setting_key="world",
            ),
            session_name_payload_key="title",
            inspiration_payload_key="seed",
        )

        with patch("app.main.create_session_record", side_effect=create_record), patch(
            "app.main.get_initial_scene_service",
            return_value=SceneService(),
        ), patch("app.main.send_session_created", new=AsyncMock()), patch(
            "app.main.send_scene_state",
            new=AsyncMock(),
        ), patch("app.main.persist_and_send_initial_narration", new=AsyncMock()), patch(
            "app.main.generate_and_send_initial_outline",
            new=AsyncMock(),
        ):
            await main.handle_create_session(
                ws="ws-1",
                payload={
                    "uid": "hero",
                    "mode": "free",
                    "world": "clockwork",
                    "title": "Policy Title",
                    "seed": "broken clock",
                },
                db="db",
                world_service="world",
                event_log_service="event_log",
                policy=policy,
            )

        self.assertEqual(created_sessions, [("db", "hero", "Policy Title", "free")])
        self.assertEqual(scene_calls[0]["setting"], "clockwork")
        self.assertEqual(scene_calls[0]["inspiration"], "broken clock")

    async def test_policy_controls_load_session_error_messages(self):
        sent_messages = []

        class Manager:
            async def send_message(self, ws, message_type, payload):
                sent_messages.append((ws, message_type, payload))

        class DB:
            def get_game_session(self, session_id):
                return None

        policy = main.SessionLifecyclePolicy(
            request_context_policy=RequestContextPolicy(session_id_keys=("sid",)),
            load_session_missing_message="Need a policy session id",
            load_session_not_found_message="Policy session missing",
        )

        with patch.object(main, "manager", Manager()):
            await main.handle_load_session("ws-1", {}, DB(), "world", policy=policy)
            await main.handle_load_session("ws-1", {"sid": "s1"}, DB(), "world", policy=policy)

        self.assertEqual(sent_messages, [
            ("ws-1", "error", {"message": "Need a policy session id"}),
            ("ws-1", "error", {"message": "Policy session missing"}),
        ])

    async def test_policy_controls_load_session_simulation_trigger(self):
        advance_calls = []

        class DB:
            def __init__(self):
                self.updated_sessions = []

            def get_game_session(self, session_id):
                return SimpleNamespace(
                    id=session_id,
                    player_id="hero",
                    session_name="Loaded",
                    game_mode="guided",
                    current_location_id=None,
                )

            def update_session_activity(self, session_id):
                self.updated_sessions.append(session_id)

        async def advance_simulation_and_push(*args):
            advance_calls.append(args)

        db = DB()
        with patch("app.main.send_session_created", new=AsyncMock()), patch(
            "app.main.advance_simulation_and_push",
            new=advance_simulation_and_push,
        ), patch("app.main.get_character_service", return_value="characters"), patch(
            "app.main.get_event_log_service",
            return_value="events",
        ), patch("app.main.send_loaded_session_recaps_and_summary", new=AsyncMock()), patch(
            "app.main.send_loaded_session_state",
            new=AsyncMock(),
        ):
            await main.handle_load_session(
                ws="ws-1",
                payload={"sid": "s1"},
                db=db,
                world_service="world",
                policy=main.SessionLifecyclePolicy(
                    request_context_policy=RequestContextPolicy(session_id_keys=("sid",)),
                    load_session_simulation_trigger="policy_resume",
                ),
            )

        self.assertEqual(db.updated_sessions, ["s1"])
        self.assertEqual(advance_calls[0][2], "policy_resume")
        self.assertEqual(advance_calls[0][3:], ("world", "characters", "events"))

    async def test_initial_outline_policy_controls_generation_inputs(self):
        generate_calls = []
        sent_outlines = []

        class Director:
            async def generate_story_outline(self, **kwargs):
                generate_calls.append(kwargs)
                return SimpleNamespace(id="outline-1")

        async def send_story_outline(ws, session_id):
            sent_outlines.append((ws, session_id))

        with patch.object(main, "_director_service", Director()), patch(
            "app.main.send_story_outline",
            new=send_story_outline,
        ):
            await main.generate_and_send_initial_outline(
                "ws-1",
                "s1",
                "clockwork city",
                policy=main.InitialOutlinePolicy(
                    theme_template="theme:{setting}",
                    setting_template="setting:{setting}",
                ),
            )
            await main.generate_and_send_initial_outline(
                "ws-1",
                "s2",
                "silent harbor",
                policy=main.InitialOutlinePolicy(enabled=False),
            )

        self.assertEqual(generate_calls, [{
            "session_id": "s1",
            "theme": "theme:clockwork city",
            "setting": "setting:clockwork city",
        }])
        self.assertEqual(sent_outlines, [("ws-1", "s1")])


if __name__ == "__main__":
    unittest.main()
