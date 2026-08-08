import asyncio
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


V2_ROOT = Path(__file__).resolve().parents[1]
if str(V2_ROOT) not in sys.path:
    sys.path.insert(0, str(V2_ROOT))

from app.core.request_context import RequestContextPolicy
from app.main import get_websocket_message_handlers, handle_message
from app.services.websocket_dispatch import (
    WebSocketDispatchDependencies,
    WebSocketDispatchPolicy,
    WebSocketMessageContext,
    WebSocketMessageDispatcher,
)


class WebSocketDispatchTests(unittest.IsolatedAsyncioTestCase):
    def _build_dependencies(self, sent_messages):
        async def send_message(ws, message_type, payload):
            sent_messages.append((ws, message_type, payload))

        async def async_noop(*args, **kwargs):
            return None

        return WebSocketDispatchDependencies(
            send_message=send_message,
            send_error=async_noop,
            send_pipeline_update=async_noop,
            send_game_state_update=async_noop,
            advance_simulation_and_push=async_noop,
            handle_load_session=async_noop,
            handle_create_session=async_noop,
            handle_player_input_turn=async_noop,
            get_session_turn_lock=lambda _session_id: asyncio.Lock(),
            get_recap_service=lambda: object(),
        )

    def test_default_registry_exposes_supported_message_types(self):
        handlers = get_websocket_message_handlers()

        self.assertIn("ping", handlers)
        self.assertIn("advance_tick", handlers)
        self.assertIn("player_input", handlers)
        self.assertIn("request_replay_turns", handlers)
        self.assertTrue(callable(handlers["create_session"]))

    async def test_dispatch_policy_controls_registry_ping_and_login_protocol(self):
        sent_messages = []
        calls = []

        async def advance_simulation_and_push(*args):
            calls.append(args)

        class DB:
            def get_game_session(self, session_id):
                return object()

        dependencies = self._build_dependencies(sent_messages)
        dependencies = WebSocketDispatchDependencies(
            **{
                **dependencies.__dict__,
                "advance_simulation_and_push": advance_simulation_and_push,
            }
        )
        policy = WebSocketDispatchPolicy(
            ping_message_type="heartbeat_ping",
            pong_message_type="heartbeat_pong",
            login_message_type="signin",
            login_success_message_type="signed_in",
            request_context_policy=RequestContextPolicy(session_id_keys=("sid",)),
            ping_response_message_key="status",
            ping_response_message_value="ok",
            login_username_payload_key="name",
            login_response_username_key="name",
            login_response_user_id_key="uid",
            heartbeat_trigger="policy_tick",
        )
        dispatcher = WebSocketMessageDispatcher(dependencies, policy=policy)
        handlers = dispatcher.get_handlers()

        self.assertIn("heartbeat_ping", handlers)
        self.assertIn("signin", handlers)
        self.assertNotIn("ping", handlers)

        await handlers["heartbeat_ping"](
            WebSocketMessageContext(
                ws="ws-1",
                client_id="client-1",
                message_type="heartbeat_ping",
                payload={"sid": "s1"},
                world_service="world",
                character_service="characters",
                db=DB(),
                event_log_service="event_log",
                game_action_service=object(),
                turn_pipeline=object(),
            )
        )
        await handlers["signin"](
            WebSocketMessageContext(
                ws="ws-1",
                client_id="client-1",
                message_type="signin",
                payload={"name": "Alice"},
                world_service=object(),
                character_service=object(),
                db=object(),
                event_log_service=object(),
                game_action_service=object(),
                turn_pipeline=object(),
            )
        )

        self.assertEqual(sent_messages[0], ("ws-1", "heartbeat_pong", {"status": "ok"}))
        self.assertEqual(sent_messages[1], ("ws-1", "signed_in", {"name": "Alice", "uid": "alice"}))
        self.assertEqual(calls[0][1:3], ("s1", "policy_tick"))

    async def test_dispatch_policy_controls_user_sessions_protocol(self):
        sent_messages = []

        class DB:
            def __init__(self):
                self.player_ids = []

            def get_player_sessions(self, player_id):
                self.player_ids.append(player_id)
                return [
                    SimpleNamespace(
                        id="s1",
                        session_name="Policy Session",
                        game_mode="guided",
                        last_activity=None,
                    )
                ]

        db = DB()
        dispatcher = WebSocketMessageDispatcher(
            self._build_dependencies(sent_messages),
            policy=WebSocketDispatchPolicy(
                get_user_sessions_message_type="list_sessions",
                user_sessions_message_type="sessions_list",
                user_sessions_payload_key="items",
                request_context_policy=RequestContextPolicy(user_id_key="uid"),
            ),
        )
        context = WebSocketMessageContext(
            ws="ws-1",
            client_id="client-1",
            message_type="list_sessions",
            payload={"uid": "player-1"},
            world_service=object(),
            character_service=object(),
            db=db,
            event_log_service=object(),
            game_action_service=object(),
            turn_pipeline=object(),
        )

        await dispatcher.get_handlers()["list_sessions"](context)

        self.assertEqual(db.player_ids, ["player-1"])
        self.assertEqual(sent_messages[0][1], "sessions_list")
        self.assertEqual(sent_messages[0][2]["items"][0]["session_name"], "Policy Session")

    async def test_dispatcher_handlers_use_injected_send_message(self):
        sent_messages = []
        dispatcher = WebSocketMessageDispatcher(self._build_dependencies(sent_messages))
        context = WebSocketMessageContext(
            ws="ws-1",
            client_id="client-1",
            message_type="login",
            payload={"username": "Alice"},
            world_service=object(),
            character_service=object(),
            db=object(),
            event_log_service=object(),
            game_action_service=object(),
            turn_pipeline=object(),
        )

        await dispatcher.get_handlers()["login"](context)

        self.assertEqual(
            sent_messages,
            [("ws-1", "login_success", {"username": "Alice", "userId": "alice"})],
        )

    async def test_dispatch_policy_controls_default_login_username(self):
        sent_messages = []
        dispatcher = WebSocketMessageDispatcher(
            self._build_dependencies(sent_messages),
            policy=WebSocketDispatchPolicy(default_login_username="Traveler"),
        )
        context = WebSocketMessageContext(
            ws="ws-1",
            client_id="client-1",
            message_type="login",
            payload={},
            world_service=object(),
            character_service=object(),
            db=object(),
            event_log_service=object(),
            game_action_service=object(),
            turn_pipeline=object(),
        )

        await dispatcher.get_handlers()["login"](context)

        self.assertEqual(
            sent_messages,
            [("ws-1", "login_success", {"username": "Traveler", "userId": "traveler"})],
        )

    async def test_dispatch_policy_controls_heartbeat_trigger(self):
        calls = []

        async def advance_simulation_and_push(*args):
            calls.append(args)

        dependencies = self._build_dependencies([])
        dependencies = WebSocketDispatchDependencies(
            **{
                **dependencies.__dict__,
                "advance_simulation_and_push": advance_simulation_and_push,
            }
        )

        class DB:
            def get_game_session(self, session_id):
                return object()

        dispatcher = WebSocketMessageDispatcher(
            dependencies,
            policy=WebSocketDispatchPolicy(heartbeat_trigger="policy_heartbeat"),
        )
        context = WebSocketMessageContext(
            ws="ws-1",
            client_id="client-1",
            message_type="ping",
            payload={"sessionId": "s1"},
            world_service="world",
            character_service="characters",
            db=DB(),
            event_log_service="event_log",
            game_action_service=object(),
            turn_pipeline=object(),
        )

        await dispatcher.get_handlers()["ping"](context)

        self.assertEqual(calls[0][2], "policy_heartbeat")

    async def test_advance_tick_message_uses_manual_trigger(self):
        calls = []

        async def advance_simulation_and_push(*args):
            calls.append(args)

        dependencies = self._build_dependencies([])
        dependencies = WebSocketDispatchDependencies(
            **{
                **dependencies.__dict__,
                "advance_simulation_and_push": advance_simulation_and_push,
            }
        )

        class DB:
            def get_game_session(self, session_id):
                return object()

        dispatcher = WebSocketMessageDispatcher(
            dependencies,
            policy=WebSocketDispatchPolicy(manual_tick_trigger="policy_manual"),
        )
        context = WebSocketMessageContext(
            ws="ws-1",
            client_id="client-1",
            message_type="advance_tick",
            payload={"sessionId": "s1"},
            world_service="world",
            character_service="characters",
            db=DB(),
            event_log_service="event_log",
            game_action_service=object(),
            turn_pipeline=object(),
        )

        await dispatcher.get_handlers()["advance_tick"](context)

        self.assertEqual(calls[0][1], "s1")
        self.assertEqual(calls[0][2], "policy_manual")

    async def test_advance_tick_skips_unknown_session(self):
        calls = []

        async def advance_simulation_and_push(*args):
            calls.append(args)

        dependencies = self._build_dependencies([])
        dependencies = WebSocketDispatchDependencies(
            **{
                **dependencies.__dict__,
                "advance_simulation_and_push": advance_simulation_and_push,
            }
        )

        class DB:
            def get_game_session(self, session_id):
                return None

        dispatcher = WebSocketMessageDispatcher(dependencies)
        context = WebSocketMessageContext(
            ws="ws-1",
            client_id="client-1",
            message_type="advance_tick",
            payload={"sessionId": "missing"},
            world_service="world",
            character_service="characters",
            db=DB(),
            event_log_service="event_log",
            game_action_service=object(),
            turn_pipeline=object(),
        )

        await dispatcher.get_handlers()["advance_tick"](context)

        self.assertEqual(calls, [])

    async def test_dispatch_policy_controls_player_turn_pipeline_messages(self):
        pipeline_updates = []
        errors = []

        async def send_pipeline_update(*args):
            pipeline_updates.append(args)

        async def send_error(*args, **kwargs):
            errors.append((args, kwargs))

        async def successful_turn(*args):
            return True

        async def failed_turn(*args):
            raise RuntimeError("policy explosion")

        class DB:
            def get_game_session(self, session_id):
                return object()

        policy = WebSocketDispatchPolicy(
            player_turn_pipeline_stage="phase",
            player_turn_processing_status="working",
            player_turn_processing_message="Policy turn running",
            player_turn_error_status="failed",
            player_turn_failed_message="Policy turn failed",
            player_turn_completed_status="done",
            player_turn_completed_message="Policy turn done",
        )
        base_dependencies = self._build_dependencies([])
        success_dependencies = WebSocketDispatchDependencies(
            **{
                **base_dependencies.__dict__,
                "send_pipeline_update": send_pipeline_update,
                "send_error": send_error,
                "handle_player_input_turn": successful_turn,
            }
        )
        failure_dependencies = WebSocketDispatchDependencies(
            **{
                **base_dependencies.__dict__,
                "send_pipeline_update": send_pipeline_update,
                "send_error": send_error,
                "handle_player_input_turn": failed_turn,
            }
        )
        context = WebSocketMessageContext(
            ws="ws-1",
            client_id="client-1",
            message_type="player_input",
            payload={"sessionId": "s1"},
            world_service=object(),
            character_service=object(),
            db=DB(),
            event_log_service=object(),
            game_action_service=object(),
            turn_pipeline=object(),
        )

        await WebSocketMessageDispatcher(
            success_dependencies,
            policy=policy,
        ).get_handlers()["player_input"](context)
        await WebSocketMessageDispatcher(
            failure_dependencies,
            policy=policy,
        ).get_handlers()["player_input"](context)

        self.assertEqual(
            pipeline_updates[:2],
            [
                ("ws-1", "phase", "working", "Policy turn running"),
                ("ws-1", "phase", "done", "Policy turn done"),
            ],
        )
        self.assertEqual(pipeline_updates[2], ("ws-1", "phase", "working", "Policy turn running"))
        self.assertEqual(pipeline_updates[3], ("ws-1", "phase", "failed", "policy explosion"))
        self.assertEqual(errors[0][0], ("ws-1", "Policy turn failed"))
        self.assertEqual(errors[0][1]["sessionId"], "s1")

    async def test_dispatch_policy_controls_create_session_failure_contract(self):
        pipeline_updates = []
        errors = []

        async def send_pipeline_update(*args):
            pipeline_updates.append(args)

        async def send_error(*args, **kwargs):
            errors.append((args, kwargs))

        async def fail_create_session(*args):
            raise RuntimeError("creation exploded")

        dependencies = self._build_dependencies([])
        dependencies = WebSocketDispatchDependencies(
            **{
                **dependencies.__dict__,
                "send_pipeline_update": send_pipeline_update,
                "send_error": send_error,
                "handle_create_session": fail_create_session,
            }
        )
        dispatcher = WebSocketMessageDispatcher(
            dependencies,
            policy=WebSocketDispatchPolicy(
                create_session_pipeline_stage="setup",
                create_session_error_status="failed",
                create_session_failed_message="Policy create failed",
                error_detail_key="why",
            ),
        )

        await dispatcher.get_handlers()["create_session"](
            WebSocketMessageContext(
                ws="ws-1",
                client_id="client-1",
                message_type="create_session",
                payload={},
                world_service="world",
                character_service=object(),
                db="db",
                event_log_service="event_log",
                game_action_service=object(),
                turn_pipeline=object(),
            )
        )

        self.assertEqual(pipeline_updates, [("ws-1", "setup", "failed", "creation exploded")])
        self.assertEqual(errors, [(("ws-1", "Policy create failed"), {"why": "creation exploded"})])

    async def test_dispatch_policy_controls_character_and_delete_contracts(self):
        sent_messages = []
        errors = []

        async def send_error(*args, **kwargs):
            errors.append((args, kwargs))

        class DB:
            def get_game_session(self, session_id):
                return object()

            def delete_session(self, session_id):
                return True

            def get_player_sessions(self, user_id):
                return []

        class CharacterService:
            def get_character(self, character_id, session_id=None):
                return SimpleNamespace(
                    model_dump=lambda: {"character": character_id, "session": session_id},
                )

        dependencies = self._build_dependencies(sent_messages)
        dependencies = WebSocketDispatchDependencies(
            **{
                **dependencies.__dict__,
                "send_error": send_error,
            }
        )
        dispatcher = WebSocketMessageDispatcher(
            dependencies,
            policy=WebSocketDispatchPolicy(
                request_context_policy=RequestContextPolicy(
                    session_id_keys=("sid",),
                    user_id_key="uid",
                ),
                session_id_payload_key="sid",
                character_id_payload_key="cid",
                character_data_message_type="character_payload",
                session_deleted_message_type="deleted",
                session_deleted_message_key="detail",
                session_deleted_message_value="Policy deleted",
                user_sessions_message_type="sessions_refreshed",
                user_sessions_payload_key="items",
            ),
        )
        context = WebSocketMessageContext(
            ws="ws-1",
            client_id="client-1",
            message_type="request_character_data",
            payload={"sid": "s1", "uid": "hero", "cid": "guide"},
            world_service=object(),
            character_service=CharacterService(),
            db=DB(),
            event_log_service=object(),
            game_action_service=object(),
            turn_pipeline=object(),
        )

        await dispatcher.get_handlers()["request_character_data"](context)
        await dispatcher.get_handlers()["delete_session"](context)

        self.assertEqual(sent_messages[0], (
            "ws-1",
            "character_payload",
            {"character": "guide", "session": "s1"},
        ))
        self.assertEqual(sent_messages[1], (
            "ws-1",
            "deleted",
            {"sid": "s1", "detail": "Policy deleted"},
        ))
        self.assertEqual(sent_messages[2], ("ws-1", "sessions_refreshed", {"items": []}))
        self.assertEqual(errors, [])

    async def test_dispatch_policy_controls_recap_and_replay_payload_contracts(self):
        sent_messages = []
        errors = []

        async def send_error(*args, **kwargs):
            errors.append((args, kwargs))

        class DB:
            def get_game_session(self, session_id):
                return object()

        class RecapService:
            def __init__(self):
                self.generation_calls = []

            async def get_recent_recaps(self, session_id, limit):
                return []

            async def generate_recap(self, session_id, title, time_range_hours):
                self.generation_calls.append((session_id, title, time_range_hours))
                return None

        class EventLog:
            def get_replay_timeline(self, session_id, limit=None):
                return [SimpleNamespace(model_dump=lambda: {"event": session_id, "limit": limit})]

            def get_replay_turns(self, session_id, limit=None):
                return [SimpleNamespace(model_dump=lambda: {"turn": session_id, "limit": limit})]

        recap_service = RecapService()
        dependencies = self._build_dependencies(sent_messages)
        dependencies = WebSocketDispatchDependencies(
            **{
                **dependencies.__dict__,
                "send_error": send_error,
                "get_recap_service": lambda: recap_service,
            }
        )
        dispatcher = WebSocketMessageDispatcher(
            dependencies,
            policy=WebSocketDispatchPolicy(
                request_context_policy=RequestContextPolicy(session_id_keys=("sid",)),
                session_id_payload_key="sid",
                recaps_loaded_message_type="recaps_ready",
                recaps_payload_key="items",
                recap_generation_title_payload_key="caption",
                recap_generation_hours_payload_key="window",
                recap_failed_message="Policy recap failed",
                replay_timeline_message_type="timeline",
                replay_events_payload_key="timeline_items",
                replay_turns_message_type="turn_history",
                replay_turns_payload_key="turn_items",
                default_replay_timeline_limit=5,
                default_replay_turn_limit=6,
            ),
        )
        context = WebSocketMessageContext(
            ws="ws-1",
            client_id="client-1",
            message_type="request_recaps",
            payload={"sid": "s1", "caption": "Policy Title", "window": 8},
            world_service=object(),
            character_service=object(),
            db=DB(),
            event_log_service=EventLog(),
            game_action_service=object(),
            turn_pipeline=object(),
        )

        await dispatcher.get_handlers()["request_recaps"](context)
        await dispatcher.get_handlers()["trigger_recap_generation"](context)
        await dispatcher.get_handlers()["request_replay_timeline"](context)
        await dispatcher.get_handlers()["request_replay_turns"](context)

        self.assertEqual(sent_messages[0], ("ws-1", "recaps_ready", {"items": []}))
        self.assertEqual(recap_service.generation_calls, [("s1", "Policy Title", 8)])
        self.assertEqual(errors, [(("ws-1", "Policy recap failed"), {"sid": "s1"})])
        self.assertEqual(sent_messages[1], (
            "ws-1",
            "timeline",
            {"sid": "s1", "timeline_items": [{"event": "s1", "limit": 5}]},
        ))
        self.assertEqual(sent_messages[2], (
            "ws-1",
            "turn_history",
            {"sid": "s1", "turn_items": [{"turn": "s1", "limit": 6}]},
        ))

    async def test_dispatch_policy_controls_recap_defaults(self):
        sent_messages = []
        errors = []

        async def send_error(*args, **kwargs):
            errors.append((args, kwargs))

        class RecapService:
            def __init__(self):
                self.recent_calls = []
                self.generation_calls = []

            async def get_recent_recaps(self, session_id, limit):
                self.recent_calls.append((session_id, limit))
                return []

            async def generate_recap(self, session_id, title, time_range_hours):
                self.generation_calls.append((session_id, title, time_range_hours))
                return None

        class DB:
            def get_game_session(self, session_id):
                return object()

        recap_service = RecapService()
        dependencies = self._build_dependencies(sent_messages)
        dependencies = WebSocketDispatchDependencies(
            **{
                **dependencies.__dict__,
                "send_error": send_error,
                "get_recap_service": lambda: recap_service,
            }
        )
        dispatcher = WebSocketMessageDispatcher(
            dependencies,
            policy=WebSocketDispatchPolicy(
                default_recap_limit=4,
                default_recap_generation_title="Policy Recap",
                default_recap_generation_hours=6,
            ),
        )
        context = WebSocketMessageContext(
            ws="ws-1",
            client_id="client-1",
            message_type="request_recaps",
            payload={"sessionId": "s1"},
            world_service=object(),
            character_service=object(),
            db=DB(),
            event_log_service=object(),
            game_action_service=object(),
            turn_pipeline=object(),
        )

        await dispatcher.get_handlers()["request_recaps"](context)
        await dispatcher.get_handlers()["trigger_recap_generation"](context)

        self.assertEqual(recap_service.recent_calls, [("s1", 4)])
        self.assertEqual(recap_service.generation_calls, [("s1", "Policy Recap", 6)])
        self.assertEqual(errors[0][1]["sessionId"], "s1")

    async def test_dispatch_policy_controls_replay_limits(self):
        sent_messages = []

        class DB:
            def get_game_session(self, session_id):
                return object()

        class EventLog:
            def __init__(self):
                self.timeline_limits = []
                self.turn_limits = []

            def get_replay_timeline(self, session_id, limit=None):
                self.timeline_limits.append((session_id, limit))
                return []

            def get_replay_turns(self, session_id, limit=None):
                self.turn_limits.append((session_id, limit))
                return []

        event_log = EventLog()
        dispatcher = WebSocketMessageDispatcher(
            self._build_dependencies(sent_messages),
            policy=WebSocketDispatchPolicy(
                default_replay_timeline_limit=12,
                default_replay_turn_limit=13,
                payload_limit_key="max",
            ),
        )
        context = WebSocketMessageContext(
            ws="ws-1",
            client_id="client-1",
            message_type="request_replay_timeline",
            payload={"sessionId": "s1"},
            world_service=object(),
            character_service=object(),
            db=DB(),
            event_log_service=event_log,
            game_action_service=object(),
            turn_pipeline=object(),
        )

        await dispatcher.get_handlers()["request_replay_timeline"](context)
        await dispatcher.get_handlers()["request_replay_turns"](context)
        context.payload["max"] = "3"
        await dispatcher.get_handlers()["request_replay_timeline"](context)

        self.assertEqual(event_log.timeline_limits, [("s1", 12), ("s1", 3)])
        self.assertEqual(event_log.turn_limits, [("s1", 13)])

    async def test_handle_message_dispatches_registered_handler_with_context(self):
        calls = []

        async def custom_handler(context):
            calls.append((context.client_id, context.message_type, context.payload, context.db))

        fake_db = object()
        with patch("app.main.get_websocket_message_handlers", return_value={"custom": custom_handler}), patch(
            "app.main.get_world_service", return_value=object()
        ), patch("app.main.get_character_service", return_value=object()), patch(
            "app.main.DatabaseService.get_instance", return_value=fake_db
        ), patch("app.main.get_event_log_service", return_value=object()), patch(
            "app.main.get_game_action_service", return_value=object()
        ), patch("app.main.get_turn_pipeline", return_value=object()):
            await handle_message(
                ws=object(),
                client_id="client-1",
                message={"type": "custom", "payload": {"value": 1}},
            )

        self.assertEqual(calls, [("client-1", "custom", {"value": 1}, fake_db)])


if __name__ == "__main__":
    unittest.main()
