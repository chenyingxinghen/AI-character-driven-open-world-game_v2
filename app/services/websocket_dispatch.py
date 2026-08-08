from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, Optional

from fastapi import WebSocket
from loguru import logger

from app.core.request_context import RequestContextPolicy, resolve_request_context
from app.core.runtime_config import RuntimeConfig
from app.core.session_utils import require_existing_session
from app.core.websocket_payloads import (
    serialize_recap_list,
    serialize_session_recap,
    serialize_session_summary,
)
from app.services.database import DatabaseService
from app.services.event_log import EventLogService


@dataclass
class WebSocketMessageContext:
    ws: WebSocket
    client_id: str
    message_type: str
    payload: dict
    world_service: Any
    character_service: Any
    db: DatabaseService
    event_log_service: EventLogService
    game_action_service: Any
    turn_pipeline: Any


WebSocketMessageHandler = Callable[[WebSocketMessageContext], Awaitable[None]]


@dataclass(frozen=True)
class WebSocketDispatchPolicy:
    ping_message_type: str = "ping"
    pong_message_type: str = "pong"
    login_message_type: str = "login"
    login_success_message_type: str = "login_success"
    get_user_sessions_message_type: str = "get_user_sessions"
    user_sessions_message_type: str = "user_sessions"
    load_session_message_type: str = "load_session"
    create_session_message_type: str = "create_session"
    player_input_message_type: str = "player_input"
    request_game_state_message_type: str = "request_game_state"
    request_character_data_message_type: str = "request_character_data"
    delete_session_message_type: str = "delete_session"
    request_recaps_message_type: str = "request_recaps"
    request_summary_message_type: str = "request_summary"
    trigger_recap_generation_message_type: str = "trigger_recap_generation"
    request_replay_timeline_message_type: str = "request_replay_timeline"
    request_replay_turns_message_type: str = "request_replay_turns"
    request_context_policy: RequestContextPolicy = field(default_factory=RequestContextPolicy)
    ping_response_message_key: str = "message"
    ping_response_message_value: str = "alive"
    login_username_payload_key: str = "username"
    login_response_username_key: str = "username"
    login_response_user_id_key: str = "userId"
    user_sessions_payload_key: str = "sessions"
    payload_limit_key: str = "limit"
    player_turn_pipeline_stage: str = "turn"
    player_turn_queued_status: str = "queued"
    player_turn_queued_message: str = "Waiting for previous turn to finish"
    player_turn_processing_status: str = "processing"
    player_turn_processing_message: str = "Running player turn"
    player_turn_error_status: str = "error"
    player_turn_failed_message: str = "Player turn failed"
    player_turn_completed_status: str = "completed"
    player_turn_completed_message: str = "Player turn completed"
    default_login_username: str = "Guest"
    heartbeat_trigger: str = "heartbeat"
    advance_tick_message_type: str = "advance_tick"
    manual_tick_trigger: str = "manual_tick"
    default_recap_limit: int = 10
    default_recap_generation_title: str = "近期回顾"
    default_recap_generation_hours: int = 24
    default_replay_timeline_limit: Optional[int] = None
    default_replay_turn_limit: Optional[int] = None
    create_session_pipeline_stage: str = "narrative"
    create_session_error_status: str = "error"
    create_session_failed_message: str = "Session creation failed"
    session_not_found_message: str = "Session not found"
    session_id_payload_key: str = "sessionId"
    error_detail_key: str = "detail"
    request_game_state_missing_session_message: str = "Session ID is required for game state"
    request_character_data_missing_session_message: str = "Session ID is required for character data"
    delete_session_missing_session_message: str = "Session ID is required for deletion"
    request_recaps_missing_session_message: str = "Session ID is required for recaps"
    request_summary_missing_session_message: str = "Session ID is required for summary"
    trigger_recap_missing_session_message: str = "Session ID is required for recap generation"
    request_replay_timeline_missing_session_message: str = "Session ID is required for replay timeline"
    request_replay_turns_missing_session_message: str = "Session ID is required for replay turns"
    character_id_payload_key: str = "characterId"
    character_data_message_type: str = "character_data"
    character_not_found_message: str = "Character not found"
    delete_session_failed_message: str = "Failed to delete session"
    session_deleted_message_type: str = "session_deleted"
    session_deleted_message_key: str = "message"
    session_deleted_message_value: str = "Session deleted successfully"
    recaps_loaded_message_type: str = "initial_recaps_loaded"
    recaps_payload_key: str = "recaps"
    summary_updated_message_type: str = "session_summary_updated"
    summary_payload_key: str = "summary"
    summary_failed_message: str = "Failed to generate session summary"
    recap_generation_title_payload_key: str = "title"
    recap_generation_hours_payload_key: str = "hours"
    recap_generated_message_type: str = "session_recap_generated"
    recap_payload_key: str = "recap"
    recap_failed_message: str = "Failed to generate recap"
    replay_timeline_message_type: str = "replay_timeline"
    replay_events_payload_key: str = "events"
    replay_turns_message_type: str = "replay_turns"
    replay_turns_payload_key: str = "turns"

    def payload_limit(self, payload: dict, default_limit: Optional[int]) -> Optional[int]:
        raw_limit = payload.get(self.payload_limit_key)
        if raw_limit is None:
            return default_limit
        return int(raw_limit)


@dataclass(frozen=True)
class WebSocketDispatchDependencies:
    send_message: Callable[[WebSocket, str, dict], Awaitable[None]]
    send_error: Callable[..., Awaitable[None]]
    send_pipeline_update: Callable[..., Awaitable[None]]
    send_game_state_update: Callable[..., Awaitable[bool]]
    advance_simulation_and_push: Callable[..., Awaitable[Any]]
    handle_load_session: Callable[..., Awaitable[None]]
    handle_create_session: Callable[..., Awaitable[None]]
    handle_player_input_turn: Callable[..., Awaitable[bool]]
    get_session_turn_lock: Callable[[str], asyncio.Lock]
    get_recap_service: Callable[[], Any]


def serialize_user_sessions(sessions) -> list[dict]:
    return [
        {
            "id": session.id,
            "session_name": session.session_name,
            "game_mode": session.game_mode,
            "last_activity": session.last_activity.isoformat() if session.last_activity else None,
        }
        for session in sessions
    ]


class WebSocketMessageDispatcher:
    def __init__(
        self,
        dependencies: WebSocketDispatchDependencies,
        policy: Optional[WebSocketDispatchPolicy] = None,
    ):
        self.dependencies = dependencies
        self.policy = policy or WebSocketDispatchPolicy()

    def get_handlers(self) -> Dict[str, WebSocketMessageHandler]:
        return {
            self.policy.ping_message_type: self.handle_ping_message,
            self.policy.advance_tick_message_type: self.handle_advance_tick_message,
            self.policy.login_message_type: self.handle_login_message,
            self.policy.get_user_sessions_message_type: self.handle_get_user_sessions_message,
            self.policy.load_session_message_type: self.handle_load_session_message,
            self.policy.create_session_message_type: self.handle_create_session_message,
            self.policy.player_input_message_type: self.handle_player_input_message,
            self.policy.request_game_state_message_type: self.handle_request_game_state_message,
            self.policy.request_character_data_message_type: self.handle_request_character_data_message,
            self.policy.delete_session_message_type: self.handle_delete_session_message,
            self.policy.request_recaps_message_type: self.handle_request_recaps_message,
            self.policy.request_summary_message_type: self.handle_request_summary_message,
            self.policy.trigger_recap_generation_message_type: self.handle_trigger_recap_generation_message,
            self.policy.request_replay_timeline_message_type: self.handle_request_replay_timeline_message,
            self.policy.request_replay_turns_message_type: self.handle_request_replay_turns_message,
        }

    async def handle_ping_message(self, context: WebSocketMessageContext):
        await self.dependencies.send_message(
            context.ws,
            self.policy.pong_message_type,
            {self.policy.ping_response_message_key: self.policy.ping_response_message_value},
        )
        session_id = resolve_request_context(
            context.payload,
            policy=self.policy.request_context_policy,
        ).session_id
        await self._advance_simulation_if_idle(context, session_id, self.policy.heartbeat_trigger)

    async def handle_advance_tick_message(self, context: WebSocketMessageContext):
        """Manually advance due simulation ticks, e.g. from a debug control."""
        session_id = resolve_request_context(
            context.payload,
            policy=self.policy.request_context_policy,
        ).session_id
        await self._advance_simulation_if_idle(context, session_id, self.policy.manual_tick_trigger)

    async def _advance_simulation_if_idle(
        self,
        context: WebSocketMessageContext,
        session_id: Optional[str],
        trigger: str,
    ):
        if not session_id or not context.db.get_game_session(session_id):
            return
        lock = self.dependencies.get_session_turn_lock(session_id)
        if lock.locked():
            return
        async with lock:
            await self.dependencies.advance_simulation_and_push(
                context.ws,
                session_id,
                trigger,
                context.world_service,
                context.character_service,
                context.event_log_service,
            )

    async def handle_login_message(self, context: WebSocketMessageContext):
        username = context.payload.get(
            self.policy.login_username_payload_key,
            self.policy.default_login_username,
        )
        user_id = username.lower()
        await self.dependencies.send_message(context.ws, self.policy.login_success_message_type, {
            self.policy.login_response_username_key: username,
            self.policy.login_response_user_id_key: user_id,
        })

    async def handle_get_user_sessions_message(self, context: WebSocketMessageContext):
        request_context = resolve_request_context(
            context.payload,
            policy=self.policy.request_context_policy,
        )
        sessions = context.db.get_player_sessions(request_context.user_id)
        await self.dependencies.send_message(context.ws, self.policy.user_sessions_message_type, {
            self.policy.user_sessions_payload_key: serialize_user_sessions(sessions),
        })

    async def handle_load_session_message(self, context: WebSocketMessageContext):
        await self.dependencies.handle_load_session(
            context.ws,
            context.payload,
            context.db,
            context.world_service,
        )

    async def handle_create_session_message(self, context: WebSocketMessageContext):
        try:
            await self.dependencies.handle_create_session(
                context.ws,
                context.payload,
                context.db,
                context.world_service,
                context.event_log_service,
            )
        except Exception as exc:
            logger.exception(f"Session creation failed: {exc}")
            await self.dependencies.send_pipeline_update(
                context.ws,
                self.policy.create_session_pipeline_stage,
                self.policy.create_session_error_status,
                str(exc),
            )
            await self.dependencies.send_error(
                context.ws,
                self.policy.create_session_failed_message,
                **{self.policy.error_detail_key: str(exc)},
            )

    async def handle_player_input_message(self, context: WebSocketMessageContext):
        request_context = resolve_request_context(
            context.payload,
            policy=self.policy.request_context_policy,
        )
        session_id = request_context.session_id or RuntimeConfig.get_default_session_id()
        if not context.db.get_game_session(session_id):
            await self.dependencies.send_error(
                context.ws,
                self.policy.session_not_found_message,
                **{self.policy.session_id_payload_key: session_id},
            )
            return

        lock = self.dependencies.get_session_turn_lock(session_id)
        if lock.locked():
            await self.dependencies.send_pipeline_update(
                context.ws,
                self.policy.player_turn_pipeline_stage,
                self.policy.player_turn_queued_status,
                self.policy.player_turn_queued_message,
            )

        async with lock:
            await self.dependencies.send_pipeline_update(
                context.ws,
                self.policy.player_turn_pipeline_stage,
                self.policy.player_turn_processing_status,
                self.policy.player_turn_processing_message,
            )
            turn_completed = False
            try:
                turn_completed = await self.dependencies.handle_player_input_turn(
                    context.ws,
                    context.payload,
                    context.db,
                    context.world_service,
                    context.character_service,
                    context.game_action_service,
                    context.event_log_service,
                    context.turn_pipeline,
                )
            except Exception as exc:
                logger.exception(f"Player turn failed for session {session_id}: {exc}")
                await self.dependencies.send_pipeline_update(
                    context.ws,
                    self.policy.player_turn_pipeline_stage,
                    self.policy.player_turn_error_status,
                    str(exc),
                )
                await self.dependencies.send_error(
                    context.ws,
                    self.policy.player_turn_failed_message,
                    **{
                        self.policy.session_id_payload_key: session_id,
                        self.policy.error_detail_key: str(exc),
                    },
                )

            if turn_completed:
                await self.dependencies.send_pipeline_update(
                    context.ws,
                    self.policy.player_turn_pipeline_stage,
                    self.policy.player_turn_completed_status,
                    self.policy.player_turn_completed_message,
                )

    async def handle_request_game_state_message(self, context: WebSocketMessageContext):
        session_check = require_existing_session(
            context.db,
            context.payload,
            missing_message=self.policy.request_game_state_missing_session_message,
            not_found_message=self.policy.session_not_found_message,
            request_policy=self.policy.request_context_policy,
        )
        if not session_check.exists:
            await self.dependencies.send_error(
                context.ws,
                session_check.error_message or self.policy.request_game_state_missing_session_message,
            )
            return

        session_id = session_check.session_id
        session = context.db.get_game_session(session_id)
        await self.dependencies.send_game_state_update(
            context.ws,
            session_id,
            context.world_service,
            current_location_id=session.current_location_id if session else None,
        )

    async def handle_request_character_data_message(self, context: WebSocketMessageContext):
        char_id = context.payload.get(self.policy.character_id_payload_key)
        session_check = require_existing_session(
            context.db,
            context.payload,
            missing_message=self.policy.request_character_data_missing_session_message,
            not_found_message=self.policy.session_not_found_message,
            request_policy=self.policy.request_context_policy,
        )
        if not session_check.exists:
            await self.dependencies.send_error(
                context.ws,
                session_check.error_message or self.policy.request_character_data_missing_session_message,
            )
            return

        char = context.character_service.get_character(char_id, session_id=session_check.session_id)
        if char:
            await self.dependencies.send_message(
                context.ws,
                self.policy.character_data_message_type,
                char.model_dump(),
            )
        else:
            await self.dependencies.send_error(
                context.ws,
                self.policy.character_not_found_message,
                **{self.policy.character_id_payload_key: char_id},
            )

    async def handle_delete_session_message(self, context: WebSocketMessageContext):
        session_check = require_existing_session(
            context.db,
            context.payload,
            missing_message=self.policy.delete_session_missing_session_message,
            not_found_message=self.policy.session_not_found_message,
            request_policy=self.policy.request_context_policy,
        )
        if not session_check.exists:
            await self.dependencies.send_error(
                context.ws,
                session_check.error_message or self.policy.delete_session_missing_session_message,
            )
            return

        session_id = session_check.session_id
        success = context.db.delete_session(session_id)
        if not success:
            await self.dependencies.send_error(
                context.ws,
                self.policy.delete_session_failed_message,
                **{self.policy.session_id_payload_key: session_id},
            )
            return

        await self.dependencies.send_message(context.ws, self.policy.session_deleted_message_type, {
            self.policy.session_id_payload_key: session_id,
            self.policy.session_deleted_message_key: self.policy.session_deleted_message_value,
        })
        user_id = resolve_request_context(
            context.payload,
            policy=self.policy.request_context_policy,
        ).user_id
        sessions = context.db.get_player_sessions(user_id)
        await self.dependencies.send_message(context.ws, self.policy.user_sessions_message_type, {
            self.policy.user_sessions_payload_key: serialize_user_sessions(sessions),
        })

    async def handle_request_recaps_message(self, context: WebSocketMessageContext):
        session_check = require_existing_session(
            context.db,
            context.payload,
            missing_message=self.policy.request_recaps_missing_session_message,
            not_found_message=self.policy.session_not_found_message,
            request_policy=self.policy.request_context_policy,
        )
        if not session_check.exists:
            await self.dependencies.send_error(
                context.ws,
                session_check.error_message or self.policy.request_recaps_missing_session_message,
            )
            return

        recap_service = self.dependencies.get_recap_service()
        recaps = await recap_service.get_recent_recaps(
            session_check.session_id,
            limit=self.policy.default_recap_limit,
        )
        await self.dependencies.send_message(context.ws, self.policy.recaps_loaded_message_type, {
            self.policy.recaps_payload_key: serialize_recap_list(recaps),
        })

    async def handle_request_summary_message(self, context: WebSocketMessageContext):
        session_check = require_existing_session(
            context.db,
            context.payload,
            missing_message=self.policy.request_summary_missing_session_message,
            not_found_message=self.policy.session_not_found_message,
            request_policy=self.policy.request_context_policy,
        )
        if not session_check.exists:
            await self.dependencies.send_error(
                context.ws,
                session_check.error_message or self.policy.request_summary_missing_session_message,
            )
            return

        recap_service = self.dependencies.get_recap_service()
        summary = await recap_service.generate_session_summary(session_check.session_id)
        if summary:
            await self.dependencies.send_message(context.ws, self.policy.summary_updated_message_type, {
                self.policy.summary_payload_key: serialize_session_summary(summary),
            })
        else:
            await self.dependencies.send_error(
                context.ws,
                self.policy.summary_failed_message,
                **{self.policy.session_id_payload_key: session_check.session_id},
            )

    async def handle_trigger_recap_generation_message(self, context: WebSocketMessageContext):
        session_check = require_existing_session(
            context.db,
            context.payload,
            missing_message=self.policy.trigger_recap_missing_session_message,
            not_found_message=self.policy.session_not_found_message,
            request_policy=self.policy.request_context_policy,
        )
        title = context.payload.get(
            self.policy.recap_generation_title_payload_key,
            self.policy.default_recap_generation_title,
        )
        hours = context.payload.get(
            self.policy.recap_generation_hours_payload_key,
            self.policy.default_recap_generation_hours,
        )

        if not session_check.exists:
            await self.dependencies.send_error(
                context.ws,
                session_check.error_message or self.policy.trigger_recap_missing_session_message,
            )
            return

        recap_service = self.dependencies.get_recap_service()
        recap = await recap_service.generate_recap(
            session_check.session_id,
            title=title,
            time_range_hours=hours,
        )
        if recap:
            await self.dependencies.send_message(context.ws, self.policy.recap_generated_message_type, {
                self.policy.recap_payload_key: serialize_session_recap(recap),
            })
        else:
            await self.dependencies.send_error(
                context.ws,
                self.policy.recap_failed_message,
                **{self.policy.session_id_payload_key: session_check.session_id},
            )

    async def handle_request_replay_timeline_message(self, context: WebSocketMessageContext):
        session_check = require_existing_session(
            context.db,
            context.payload,
            missing_message=self.policy.request_replay_timeline_missing_session_message,
            not_found_message=self.policy.session_not_found_message,
            request_policy=self.policy.request_context_policy,
        )
        limit = self.policy.payload_limit(context.payload, self.policy.default_replay_timeline_limit)
        if not session_check.exists:
            await self.dependencies.send_error(
                context.ws,
                session_check.error_message or self.policy.request_replay_timeline_missing_session_message,
            )
            return

        timeline = context.event_log_service.get_replay_timeline(session_check.session_id, limit=limit)
        await self.dependencies.send_message(context.ws, self.policy.replay_timeline_message_type, {
            self.policy.session_id_payload_key: session_check.session_id,
            self.policy.replay_events_payload_key: [event.model_dump() for event in timeline],
        })

    async def handle_request_replay_turns_message(self, context: WebSocketMessageContext):
        session_check = require_existing_session(
            context.db,
            context.payload,
            missing_message=self.policy.request_replay_turns_missing_session_message,
            not_found_message=self.policy.session_not_found_message,
            request_policy=self.policy.request_context_policy,
        )
        limit = self.policy.payload_limit(context.payload, self.policy.default_replay_turn_limit)
        if not session_check.exists:
            await self.dependencies.send_error(
                context.ws,
                session_check.error_message or self.policy.request_replay_turns_missing_session_message,
            )
            return

        turns = context.event_log_service.get_replay_turns(session_check.session_id, limit=limit)
        await self.dependencies.send_message(context.ws, self.policy.replay_turns_message_type, {
            self.policy.session_id_payload_key: session_check.session_id,
            self.policy.replay_turns_payload_key: [turn.model_dump() for turn in turns],
        })


def get_websocket_message_handlers(
    dependencies: WebSocketDispatchDependencies,
    policy: Optional[WebSocketDispatchPolicy] = None,
) -> Dict[str, WebSocketMessageHandler]:
    return WebSocketMessageDispatcher(dependencies, policy=policy).get_handlers()
