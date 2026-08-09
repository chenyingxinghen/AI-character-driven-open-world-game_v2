import json
import os
import sys
import uuid
import asyncio
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable, Dict, Optional
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from loguru import logger
from dotenv import load_dotenv
from fastapi.middleware.cors import CORSMiddleware

# 将项目根目录添加到 sys.path
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))




load_dotenv()

from app.core.runtime_config import RuntimeConfig
from app.core.actors import NARRATOR_ID, NARRATOR_NAME, SYSTEM_ID, SYSTEM_NAME
from app.core.request_context import RequestContextPolicy, resolve_request_context
from app.core.serialization import dump_model
from app.core.session_utils import SessionPayloadPolicy, error_payload, require_existing_session
from app.core.websocket_payloads import (
    WebSocketPayloadPolicy,
    serialize_agent_response,
    serialize_game_state,
    serialize_partial_game_state,
    serialize_recap_list,
    serialize_scene_characters,
    serialize_scene_state,
    serialize_session_recap,
    serialize_session_load_warning,
    serialize_session_summary,
)

app = FastAPI(title="AI Character Driven Open World Game V2")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@dataclass(frozen=True)
class ConnectionManagerPolicy:
    connection_status_message_type: str = "connection_status"
    connection_status_key: str = "connected"
    connected_value: bool = True
    message_type_key: str = "type"
    payload_key: str = "payload"
    timestamp_key: str = "timestamp"
    timestamp_factory: Callable[[], datetime] = datetime.now

    def build_message(self, message_type: str, payload: dict) -> dict:
        return {
            self.message_type_key: message_type,
            self.payload_key: payload,
            self.timestamp_key: self.timestamp_factory().isoformat(),
        }


# In-memory storage for active connections and sessions
class ConnectionManager:
    def __init__(self, policy: Optional[ConnectionManagerPolicy] = None):
        self.policy = policy or ConnectionManagerPolicy()
        self.active_connections: Dict[str, WebSocket] = {}

    async def connect(self, ws: WebSocket, client_id: str):
        await ws.accept()
        self.active_connections[client_id] = ws
        logger.info(f"Client {client_id} connected")
        await self.send_message(
            ws,
            self.policy.connection_status_message_type,
            {self.policy.connection_status_key: self.policy.connected_value},
        )

    def disconnect(self, client_id: str):
        if client_id in self.active_connections:
            del self.active_connections[client_id]
            logger.info(f"Client {client_id} disconnected")

    async def send_message(self, ws: WebSocket, message_type: str, payload: dict):
        try:
            from fastapi.encoders import jsonable_encoder
            message = self.policy.build_message(message_type, payload)
            # Use jsonable_encoder to safely handle datetimes, Pydantic models, etc.
            content = jsonable_encoder(message)
            await ws.send_text(json.dumps(content))
        except Exception as e:
            logger.error(f"Error sending message to {ws}: {e}")

manager = ConnectionManager()
_session_turn_locks: Dict[str, asyncio.Lock] = {}


@dataclass(frozen=True)
class InitialScenePolicy:
    pipeline_stage: str = "narrative"
    pipeline_status: str = "processing"
    pipeline_message: str = "Setting the stage"


_initial_scene_policy = InitialScenePolicy()


@dataclass(frozen=True)
class ErrorPushPolicy:
    message_type: str = "error"
    session_payload_policy: SessionPayloadPolicy = field(default_factory=SessionPayloadPolicy)


_error_push_policy = ErrorPushPolicy()


@dataclass(frozen=True)
class InitialOutlinePolicy:
    enabled: bool = True
    theme_template: str = "{setting}"
    setting_template: str = "{setting}"

    def theme(self, setting: str) -> str:
        return self.theme_template.format(setting=setting)

    def setting(self, setting: str) -> str:
        return self.setting_template.format(setting=setting)


_initial_outline_policy = InitialOutlinePolicy()


@dataclass(frozen=True)
class SessionLifecyclePolicy:
    request_context_policy: RequestContextPolicy = field(default_factory=RequestContextPolicy)
    websocket_payload_policy: WebSocketPayloadPolicy = field(default_factory=WebSocketPayloadPolicy)
    initial_scene_policy: InitialScenePolicy = field(default_factory=InitialScenePolicy)
    initial_outline_policy: InitialOutlinePolicy = field(default_factory=InitialOutlinePolicy)
    session_name_payload_key: str = "sessionName"
    inspiration_payload_key: str = "inspiration"
    session_created_message_type: str = "session_created"
    session_created_session_id_key: str = "sessionId"
    session_created_player_id_key: str = "playerId"
    session_created_session_name_key: str = "sessionName"
    session_created_game_mode_key: str = "gameMode"
    session_created_conversations_key: str = "conversations"
    load_warning_message_type: str = "session_load_warning"
    initial_recaps_loaded_message_type: str = "initial_recaps_loaded"
    recaps_payload_key: str = "recaps"
    session_summary_updated_message_type: str = "session_summary_updated"
    summary_payload_key: str = "summary"
    session_recap_generated_message_type: str = "session_recap_generated"
    recap_payload_key: str = "recap"
    conversation_history_limit: int = 100
    loaded_recaps_limit: int = 5
    initial_recap_title: str = "冒险开始"
    initial_recap_time_range_hours: int = 1
    auto_recap_min_events: int = 5
    auto_recap_min_time_hours: int = 1
    default_session_name: str = "New Adventure"
    recaps_load_warning_stage: str = "recaps"
    recaps_load_warning_message: str = "Failed to load recaps; continuing with empty recap list."
    summary_load_warning_stage: str = "summary"
    summary_load_warning_message: str = "Failed to generate session summary; world state will still load."
    initial_recap_warning_stage: str = "recap_generation"
    initial_recap_warning_message: str = "Failed to generate initial recap."
    recap_policy_warning_stage: str = "recap_policy"
    recap_policy_warning_message: str = "Failed to evaluate auto recap policy."
    auto_recap_warning_stage: str = "recap_generation"
    auto_recap_warning_message: str = "Failed to auto-generate contextual recap."
    load_session_missing_message: str = "Session ID is required for loading"
    load_session_not_found_message: str = "Session not found"
    load_session_simulation_trigger: str = "reconnect"


_session_lifecycle_policy = SessionLifecyclePolicy()


@dataclass(frozen=True)
class PlayerTurnPolicy:
    request_context_policy: RequestContextPolicy = field(default_factory=RequestContextPolicy)
    websocket_payload_policy: WebSocketPayloadPolicy = field(default_factory=WebSocketPayloadPolicy)
    input_payload_key: str = "input"
    default_input_text: str = ""
    intent_pipeline_stage: str = "intent"
    pipeline_processing_status: str = "processing"
    pipeline_completed_status: str = "completed"
    intent_analyzing_message: str = "Analyzing player input"
    intent_classified_message_template: str = "Intent: {intent} ({confidence}%), mode: {mode}"
    default_result_pipeline_stage: str = "domain"
    default_result_pipeline_status: str = "completed"
    default_result_pipeline_message: str = ""
    character_response_message_type: str = "character_response"
    mode_update_effect_type: str = "apply_mode_update"
    mode_update_effect_game_mode_service_key: str = "game_mode_service"
    mode_update_effect_plan_key: str = "plan"
    mode_update_effect_intent_key: str = "intent"
    mode_update_effect_input_text_key: str = "input_text"
    mode_update_effect_director_service_key: str = "director_service"
    mode_update_effect_db_key: str = "db"
    session_not_found_message: str = "Session not found"

    def intent_classified_message(self, intent, game_mode_plan) -> str:
        return self.intent_classified_message_template.format(
            intent=intent.intent,
            confidence=intent.confidence,
            mode=game_mode_plan.mode,
        )

    def mode_update_effect(
        self,
        game_mode_service: Any,
        game_mode_plan: Any,
        intent: Any,
        input_text: str,
        director_service: Any,
        db: Any,
    ) -> dict:
        return {
            "type": self.mode_update_effect_type,
            self.mode_update_effect_game_mode_service_key: game_mode_service,
            self.mode_update_effect_plan_key: game_mode_plan,
            self.mode_update_effect_intent_key: intent,
            self.mode_update_effect_input_text_key: input_text,
            self.mode_update_effect_director_service_key: director_service,
            self.mode_update_effect_db_key: db,
        }


_player_turn_policy = PlayerTurnPolicy()


@dataclass(frozen=True)
class PipelineUpdatePolicy:
    message_type: str = "pipeline_update"
    stage_key: str = "stage"
    status_key: str = "status"
    message_key: str = "message"
    default_message: str = ""


_pipeline_update_policy = PipelineUpdatePolicy()


@dataclass(frozen=True)
class StatePushPolicy:
    scene_update_message_type: str = "scene_update"
    game_state_update_message_type: str = "game_state_update"
    websocket_payload_policy: WebSocketPayloadPolicy = field(default_factory=WebSocketPayloadPolicy)


_state_push_policy = StatePushPolicy()


@dataclass(frozen=True)
class WorldEventPushPolicy:
    message_type: str = "world_event"
    description_key: str = "description"
    payload_key: str = "payload"
    effect_type_key: str = "type"
    direct_effect_types: tuple[str, ...] = ("record_action_world_effect", "record_world_change")
    advance_time_effect_type: str = "advance_world_time"
    recorded_event_key: str = "recorded_event"
    recorded_events_key: str = "recorded_events"
    effect_description_key: str = "description"
    effect_payload_key: str = "payload"
    default_payload: dict = field(default_factory=dict)
    time_event_payload_kind_key: str = "kind"
    time_event_payload_kind: str = "world_time_triggered_event"


_world_event_push_policy = WorldEventPushPolicy()


@dataclass(frozen=True)
class WebSocketInboundPolicy:
    message_type_key: str = "type"
    payload_key: str = "payload"
    default_payload: dict = field(default_factory=dict)
    quiet_message_types: tuple[str, ...] = ("ping",)
    unhandled_message_template: str = "Unhandled message type: {message_type}"

    def message_type(self, message: dict) -> Optional[str]:
        return message.get(self.message_type_key)

    def payload(self, message: dict) -> dict:
        return message.get(self.payload_key, dict(self.default_payload))

    def should_log_message(self, message_type: Optional[str]) -> bool:
        return message_type not in self.quiet_message_types

    def unhandled_message(self, message_type: Optional[str]) -> str:
        return self.unhandled_message_template.format(message_type=message_type)


_websocket_inbound_policy = WebSocketInboundPolicy()


@dataclass(frozen=True)
class RootStatusPolicy:
    status_key: str = "status"
    version_key: str = "version"
    status_value: str = "V2 Backend Running"
    version_value: str = "2.0.0-alpha"

    def payload(self) -> dict:
        return {
            self.status_key: self.status_value,
            self.version_key: self.version_value,
        }


_root_status_policy = RootStatusPolicy()


@dataclass(frozen=True)
class StoryOutlinePushPolicy:
    message_type: str = "story_outline_updated"
    payload_key: str = "outline"
    source_beats_key: str = "story_beats"
    beats_key: str = "story_beats"
    timestamp_fields: tuple[str, ...] = ("created_at", "updated_at")
    beat_timestamp_fields: tuple[str, ...] = ("triggered_at",)

    def serialize_outline(self, outline: Any) -> dict:
        outline_dict = self._copy_mapping(dump_model(outline))
        self._isoformat_fields(outline_dict, self.timestamp_fields)
        beats = outline_dict.pop(
            self.source_beats_key,
            outline_dict.get(self.beats_key, []),
        )
        outline_dict[self.beats_key] = [
            self.serialize_beat(beat)
            for beat in beats or []
        ]
        return outline_dict

    def serialize_beat(self, beat: Any) -> dict:
        beat_dict = self._copy_mapping(dump_model(beat))
        self._isoformat_fields(beat_dict, self.beat_timestamp_fields)
        return beat_dict

    @staticmethod
    def _copy_mapping(value: Any) -> dict:
        return dict(value) if isinstance(value, dict) else {}

    @staticmethod
    def _isoformat_fields(payload: dict, fields: tuple[str, ...]) -> None:
        for field_name in fields:
            value = payload.get(field_name)
            if value and hasattr(value, "isoformat"):
                payload[field_name] = value.isoformat()


_story_outline_push_policy = StoryOutlinePushPolicy()


@dataclass(frozen=True)
class CharacterResponsePushPolicy:
    message_type: str = "character_response"
    websocket_payload_policy: WebSocketPayloadPolicy = field(default_factory=WebSocketPayloadPolicy)
    response_type: str = "narration"
    system_character_id: str = SYSTEM_ID
    system_character_name: str = SYSTEM_NAME
    narrator_character_id: str = NARRATOR_ID
    narrator_character_name: str = NARRATOR_NAME
    initial_recap_template: str = "📖 欢迎来到这个世界！\n\n{summary}"
    generated_recap_template: str = "📖 已生成新的前情提要: \"{title}\"\n\n{summary}"
    initial_scene_content_template: str = "{narration}\n\n{player_guidance}"
    initial_scene_event_payload_kind_key: str = "kind"
    initial_scene_event_payload_kind: str = "initial_scene"

    def build_payload(
        self,
        character_id: str,
        character_name: str,
        content: str,
        response_type: Optional[str] = None,
    ) -> dict:
        payload_policy = self.websocket_payload_policy
        return {
            payload_policy.agent_character_id_key: character_id,
            payload_policy.agent_character_name_key: character_name,
            payload_policy.agent_content_key: content,
            payload_policy.agent_response_type_key: response_type or self.response_type,
        }

    def build_system_payload(self, content: str) -> dict:
        return self.build_payload(
            character_id=self.system_character_id,
            character_name=self.system_character_name,
            content=content,
        )

    def build_narrator_payload(self, content: str) -> dict:
        return self.build_payload(
            character_id=self.narrator_character_id,
            character_name=self.narrator_character_name,
            content=content,
        )

    def initial_recap_content(self, recap: Any) -> str:
        return self.initial_recap_template.format(summary=recap.summary)

    def generated_recap_content(self, recap: Any) -> str:
        return self.generated_recap_template.format(
            title=recap.title,
            summary=recap.summary,
        )

    def initial_scene_content(self, scene_package: Any) -> str:
        return self.initial_scene_content_template.format(
            narration=scene_package.narration,
            player_guidance=scene_package.player_guidance,
        )

    def initial_scene_event_payload(self) -> dict:
        return {
            self.initial_scene_event_payload_kind_key: self.initial_scene_event_payload_kind,
        }


_character_response_push_policy = CharacterResponsePushPolicy()


def get_session_turn_lock(session_id: str) -> asyncio.Lock:
    lock = _session_turn_locks.get(session_id)
    if lock is None:
        lock = asyncio.Lock()
        _session_turn_locks[session_id] = lock
    return lock

@app.get("/")
async def root():
    return _root_status_policy.payload()

@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    client_id = str(os.getpid()) + "_" + str(datetime.now().timestamp())
    await manager.connect(websocket, client_id)

    try:
        while True:
            data = await websocket.receive_text()
            message = json.loads(data)
            message_type = _websocket_inbound_policy.message_type(message)
            if _websocket_inbound_policy.should_log_message(message_type):
                logger.debug(f"Received message from {client_id}: {message}")

            await handle_message(websocket, client_id, message, policy=_websocket_inbound_policy)

    except WebSocketDisconnect:
        logger.info(f"Client {client_id} disconnected (WebSocketDisconnect)")
        manager.disconnect(client_id)
    except Exception as e:
        logger.error(f"WebSocket Error for {client_id}: {e}")
        manager.disconnect(client_id)


from app.agent.core import AgentContext, process_player_input

# Initialize Services via State
from app.state import (
    get_world_service,
    get_character_service,
    get_initial_scene_service,
    get_dialogue_guidance_service,
    get_event_generation_service,
    get_intent_service,
    get_game_mode_service,
    get_event_log_service,
    get_game_action_service,
    get_simulation_pipeline,
    get_turn_pipeline,
)
from app.services.director import DirectorService
from app.services.database import DatabaseService
from app.services.event_log import EventLogService
from app.services.websocket_dispatch import (
    WebSocketDispatchDependencies,
    WebSocketMessageContext,
    WebSocketMessageHandler,
    get_websocket_message_handlers as build_websocket_message_handlers,
)
from app.models.schemas import GameSession

# Global director service instance
_director_service = DirectorService(
    dialogue_service=get_dialogue_guidance_service(),
    event_service=get_event_generation_service(),
)

# Import recap service
from app.services.recap import get_recap_service


async def send_pipeline_update(
    ws: WebSocket,
    stage: str,
    status: str,
    message: str = "",
    policy: Optional[PipelineUpdatePolicy] = None,
):
    pipeline_policy = policy or _pipeline_update_policy
    await manager.send_message(ws, pipeline_policy.message_type, {
        pipeline_policy.stage_key: stage,
        pipeline_policy.status_key: status,
        pipeline_policy.message_key: message or pipeline_policy.default_message,
    })


def collect_scene_characters(
    session_id: str,
    location_id: str,
    character_service,
    policy: Optional[StatePushPolicy] = None,
) -> list[dict]:
    """Build the present-character roster for a scene push.

    Never fatal: a roster failure must not block the scene update itself.
    """
    state_policy = policy or _state_push_policy
    if not character_service:
        return []
    try:
        characters = character_service.get_nearby_characters(location_id, session_id)
        states = {}
        for character in characters:
            try:
                states[character.id] = character_service.get_character_state(character.id, session_id)
            except Exception:
                states[character.id] = None
        return serialize_scene_characters(
            characters,
            states,
            policy=state_policy.websocket_payload_policy,
        )
    except Exception:
        logger.exception(f"Failed to collect scene characters for session {session_id}")
        return []


async def send_scene_state(
    ws: WebSocket,
    session_id: str,
    world_service,
    policy: Optional[StatePushPolicy] = None,
    character_service=None,
):
    state_policy = policy or _state_push_policy
    location = await world_service.get_current_location(session_id)
    if not location:
        return False

    state = world_service.get_world_state_snapshot(session_id)
    resolved_character_service = character_service
    if resolved_character_service is None:
        try:
            resolved_character_service = get_character_service()
        except Exception:
            resolved_character_service = None
    await manager.send_message(
        ws,
        state_policy.scene_update_message_type,
        serialize_scene_state(
            location,
            state,
            policy=state_policy.websocket_payload_policy,
            characters=collect_scene_characters(
                session_id,
                location.id,
                resolved_character_service,
                policy=state_policy,
            ),
        ),
    )
    return True


async def send_game_state_update(
    ws: WebSocket,
    session_id: str,
    world_service,
    current_location_id: Optional[str] = None,
    policy: Optional[StatePushPolicy] = None,
):
    state_policy = policy or _state_push_policy
    location = await world_service.get_current_location(session_id)
    state = world_service.get_world_state_snapshot(session_id)
    if location:
        await manager.send_message(
            ws,
            state_policy.game_state_update_message_type,
            serialize_game_state(location, state),
        )
        return True

    await manager.send_message(
        ws,
        state_policy.game_state_update_message_type,
        serialize_partial_game_state(
            session_id=session_id,
            state=state,
            current_location_id=current_location_id,
            policy=state_policy.websocket_payload_policy,
        ),
    )
    return False


def _event_description(recorded_event, fallback: str = "") -> str:
    if isinstance(recorded_event, dict):
        return recorded_event.get("description") or fallback
    return getattr(recorded_event, "description", None) or fallback


async def send_world_events_for_effects(
    ws: WebSocket,
    effects: list[dict],
    fallback_description: str = "",
    policy: Optional[WorldEventPushPolicy] = None,
):
    event_policy = policy or _world_event_push_policy
    for effect in effects:
        if effect.get(event_policy.effect_type_key) in event_policy.direct_effect_types:
            description = _event_description(
                effect.get(event_policy.recorded_event_key),
                effect.get(event_policy.effect_description_key) or fallback_description,
            )
            if description:
                await manager.send_message(ws, event_policy.message_type, {
                    event_policy.description_key: description,
                    event_policy.payload_key: effect.get(
                        event_policy.effect_payload_key,
                        dict(event_policy.default_payload),
                    ),
                })
            continue

        if effect.get(event_policy.effect_type_key) == event_policy.advance_time_effect_type:
            for recorded in effect.get(event_policy.recorded_events_key) or []:
                description = _event_description(recorded)
                if description:
                    await manager.send_message(ws, event_policy.message_type, {
                        event_policy.description_key: description,
                        event_policy.payload_key: {
                            event_policy.time_event_payload_kind_key: event_policy.time_event_payload_kind,
                        },
                    })


async def advance_simulation_and_push(
    ws: WebSocket,
    session_id: str,
    trigger: str,
    world_service,
    character_service,
    event_log_service: EventLogService,
):
    result = await get_simulation_pipeline().advance_due_ticks(
        session_id=session_id,
        wall_clock_now=None,
        trigger=trigger,
        world_service=world_service,
        character_service=character_service,
        event_log_service=event_log_service,
        commit=True,
    )
    if not result.committed_effects:
        return result

    await send_world_events_for_effects(ws, result.committed_effects)
    await send_scene_state(ws, session_id, world_service, character_service=character_service)
    return result


def _story_events_to_conversations(
    session_id: str,
    limit: Optional[int] = None,
    policy: Optional[SessionLifecyclePolicy] = None,
) -> list[dict]:
    """Convert persisted story events into frontend chat messages."""
    lifecycle_policy = policy or _session_lifecycle_policy
    resolved_limit = limit if limit is not None else lifecycle_policy.conversation_history_limit
    db = DatabaseService.get_instance()
    return EventLogService(db).get_conversation_history(session_id, limit=resolved_limit)


async def send_story_outline(
    ws: WebSocket,
    session_id: str,
    policy: Optional[StoryOutlinePushPolicy] = None,
):
    outline_policy = policy or _story_outline_push_policy
    outline = _director_service.get_outline(session_id)
    if not outline:
        return

    await manager.send_message(ws, outline_policy.message_type, {
        outline_policy.payload_key: outline_policy.serialize_outline(outline)
    })


async def send_error(
    ws: WebSocket,
    message: str,
    policy: Optional[ErrorPushPolicy] = None,
    **extra,
):
    error_policy = policy or _error_push_policy
    await manager.send_message(
        ws,
        error_policy.message_type,
        error_payload(
            message,
            payload_policy=error_policy.session_payload_policy,
            **extra,
        ),
    )


async def send_load_warning(
    ws: WebSocket,
    session_id: str,
    stage: str,
    message: str,
    policy: Optional[SessionLifecyclePolicy] = None,
):
    lifecycle_policy = policy or _session_lifecycle_policy
    await manager.send_message(
        ws,
        lifecycle_policy.load_warning_message_type,
        serialize_session_load_warning(
            session_id,
            stage,
            message,
            policy=lifecycle_policy.websocket_payload_policy,
        ),
    )


async def send_session_created(
    ws: WebSocket,
    session: GameSession,
    session_id: str,
    conversations: Optional[list[dict]] = None,
    policy: Optional[SessionLifecyclePolicy] = None,
):
    lifecycle_policy = policy or _session_lifecycle_policy
    await manager.send_message(ws, lifecycle_policy.session_created_message_type, {
        lifecycle_policy.session_created_session_id_key: session_id,
        lifecycle_policy.session_created_player_id_key: session.player_id,
        lifecycle_policy.session_created_session_name_key: session.session_name,
        lifecycle_policy.session_created_game_mode_key: session.game_mode,
        lifecycle_policy.session_created_conversations_key: (
            conversations
            if conversations is not None
            else _story_events_to_conversations(session_id, policy=lifecycle_policy)
        ),
    })


async def send_loaded_session_recaps_and_summary(
    ws: WebSocket,
    session_id: str,
    policy: Optional[SessionLifecyclePolicy] = None,
    character_response_policy: Optional[CharacterResponsePushPolicy] = None,
):
    lifecycle_policy = policy or _session_lifecycle_policy
    response_policy = character_response_policy or _character_response_push_policy
    recap_service = get_recap_service()
    try:
        recaps = await recap_service.get_recent_recaps(
            session_id,
            limit=lifecycle_policy.loaded_recaps_limit,
        )
    except Exception as e:
        logger.warning(f"Failed to load recaps for session {session_id}: {e}")
        recaps = []
        await send_load_warning(
            ws,
            session_id,
            lifecycle_policy.recaps_load_warning_stage,
            lifecycle_policy.recaps_load_warning_message,
            policy=lifecycle_policy,
        )
    await manager.send_message(ws, lifecycle_policy.initial_recaps_loaded_message_type, {
        lifecycle_policy.recaps_payload_key: serialize_recap_list(recaps),
    })

    try:
        summary = await recap_service.generate_session_summary(session_id)
    except Exception as e:
        logger.warning(f"Failed to generate summary for session {session_id}: {e}")
        summary = None
        await send_load_warning(
            ws,
            session_id,
            lifecycle_policy.summary_load_warning_stage,
            lifecycle_policy.summary_load_warning_message,
            policy=lifecycle_policy,
        )
    if summary:
        await manager.send_message(ws, lifecycle_policy.session_summary_updated_message_type, {
            lifecycle_policy.summary_payload_key: serialize_session_summary(summary),
        })

    if not recaps:
        try:
            initial_recap = await recap_service.generate_recap(
                session_id,
                title=lifecycle_policy.initial_recap_title,
                time_range_hours=lifecycle_policy.initial_recap_time_range_hours,
            )
        except Exception as e:
            logger.warning(f"Failed to generate initial recap for session {session_id}: {e}")
            initial_recap = None
            await send_load_warning(
                ws,
                session_id,
                lifecycle_policy.initial_recap_warning_stage,
                lifecycle_policy.initial_recap_warning_message,
                policy=lifecycle_policy,
            )
        if initial_recap:
            await manager.send_message(ws, lifecycle_policy.session_recap_generated_message_type, {
                lifecycle_policy.recap_payload_key: serialize_session_recap(initial_recap),
            })
            await manager.send_message(
                ws,
                response_policy.message_type,
                response_policy.build_system_payload(
                    response_policy.initial_recap_content(initial_recap),
                ),
            )
        return

    try:
        should_generate = await recap_service.should_generate_recap(
            session_id,
            min_events=lifecycle_policy.auto_recap_min_events,
            min_time_hours=lifecycle_policy.auto_recap_min_time_hours,
        )
    except Exception as e:
        logger.warning(f"Failed to evaluate recap generation for session {session_id}: {e}")
        should_generate = False
        await send_load_warning(
            ws,
            session_id,
            lifecycle_policy.recap_policy_warning_stage,
            lifecycle_policy.recap_policy_warning_message,
            policy=lifecycle_policy,
        )
    if should_generate:
        try:
            new_recap = await recap_service.auto_generate_contextual_recap(session_id)
        except Exception as e:
            logger.warning(f"Failed to auto-generate recap for session {session_id}: {e}")
            new_recap = None
            await send_load_warning(
                ws,
                session_id,
                lifecycle_policy.auto_recap_warning_stage,
                lifecycle_policy.auto_recap_warning_message,
                policy=lifecycle_policy,
            )
        if new_recap:
            await manager.send_message(ws, lifecycle_policy.session_recap_generated_message_type, {
                lifecycle_policy.recap_payload_key: serialize_session_recap(new_recap),
            })
            await manager.send_message(
                ws,
                response_policy.message_type,
                response_policy.build_system_payload(
                    response_policy.generated_recap_content(new_recap),
                ),
            )


async def send_loaded_session_state(ws: WebSocket, session: GameSession, session_id: str, world_service):
    if session.current_location_id:
        scene_sent = await send_scene_state(ws, session_id, world_service)
        if not scene_sent:
            await send_game_state_update(
                ws,
                session_id,
                world_service,
                current_location_id=session.current_location_id,
            )
    else:
        await send_game_state_update(ws, session_id, world_service, current_location_id=None)
    await send_story_outline(ws, session_id)


def apply_structured_menu_selection(intent, selected_option: Optional[dict]):
    return get_intent_service().apply_structured_menu_selection(intent, selected_option)


async def handle_load_session(
    ws: WebSocket,
    payload: dict,
    db: DatabaseService,
    world_service,
    policy: Optional[SessionLifecyclePolicy] = None,
):
    lifecycle_policy = policy or _session_lifecycle_policy
    session_check = require_existing_session(
        db,
        payload,
        missing_message=lifecycle_policy.load_session_missing_message,
        not_found_message=lifecycle_policy.load_session_not_found_message,
        request_policy=lifecycle_policy.request_context_policy,
    )
    if not session_check.exists:
        await send_error(ws, session_check.error_message or lifecycle_policy.load_session_not_found_message)
        return

    session_id = session_check.session_id
    session = db.get_game_session(session_id)
    db.update_session_activity(session_id)
    await send_session_created(ws, session, session_id, policy=lifecycle_policy)
    await advance_simulation_and_push(
        ws,
        session_id,
        lifecycle_policy.load_session_simulation_trigger,
        world_service,
        get_character_service(),
        get_event_log_service(),
    )
    await send_loaded_session_recaps_and_summary(ws, session_id, policy=lifecycle_policy)
    await send_loaded_session_state(ws, session, session_id, world_service)


def create_session_record(db: DatabaseService, player_id: str, session_name: str, game_mode: str):
    session_id = str(uuid.uuid4())
    db.create_game_session(
        session_id=session_id,
        player_id=player_id,
        session_name=session_name,
        game_mode=game_mode,
    )
    session = db.get_game_session(session_id)
    return session_id, session


async def generate_session_scene(
    ws: WebSocket,
    initial_scene_service,
    session_id: str,
    session_name: str,
    inspiration: str,
    setting: str,
    game_mode: str,
    policy: Optional[InitialScenePolicy] = None,
):
    scene_policy = policy or _initial_scene_policy
    await send_pipeline_update(
        ws,
        scene_policy.pipeline_stage,
        scene_policy.pipeline_status,
        scene_policy.pipeline_message,
    )
    return await initial_scene_service.generate_initial_scene(
        session_id=session_id,
        session_name=session_name,
        inspiration=inspiration,
        setting=setting,
        game_mode=game_mode,
    )


async def persist_and_send_initial_narration(
    ws: WebSocket,
    session_id: str,
    event_log_service: EventLogService,
    scene_package,
    policy: Optional[CharacterResponsePushPolicy] = None,
):
    response_policy = policy or _character_response_push_policy
    initial_narration = response_policy.initial_scene_content(scene_package)
    event_log_service.record_world_change(
        session_id=session_id,
        description=initial_narration,
        source=response_policy.narrator_character_id,
        payload=response_policy.initial_scene_event_payload(),
    )
    await manager.send_message(
        ws,
        response_policy.message_type,
        response_policy.build_narrator_payload(initial_narration),
    )


async def generate_and_send_initial_outline(
    ws: WebSocket,
    session_id: str,
    setting: str,
    policy: Optional[InitialOutlinePolicy] = None,
):
    outline_policy = policy or _initial_outline_policy
    if not outline_policy.enabled:
        return

    try:
        outline = await _director_service.generate_story_outline(
            session_id=session_id,
            theme=outline_policy.theme(setting),
            setting=outline_policy.setting(setting),
        )
        if outline:
            await send_story_outline(ws, session_id)
            logger.info(f"Sent story outline to session {session_id}")
    except Exception as e:
        logger.warning(f"Could not generate story outline: {e}")


async def handle_create_session(
    ws: WebSocket,
    payload: dict,
    db: DatabaseService,
    world_service,
    event_log_service: EventLogService,
    policy: Optional[SessionLifecyclePolicy] = None,
):
    lifecycle_policy = policy or _session_lifecycle_policy
    request_context = resolve_request_context(
        payload,
        policy=lifecycle_policy.request_context_policy,
    )
    player_id = request_context.user_id
    session_name = payload.get(
        lifecycle_policy.session_name_payload_key,
        lifecycle_policy.default_session_name,
    )
    game_mode = request_context.game_mode
    inspiration = payload.get(lifecycle_policy.inspiration_payload_key, "")
    initial_scene_service = get_initial_scene_service()

    session_id, session = create_session_record(db, player_id, session_name, game_mode)
    logger.info(f"Created session {session_id} with mode {game_mode}")

    scene_package = await generate_session_scene(
        ws,
        initial_scene_service,
        session_id,
        session_name,
        inspiration,
        request_context.setting,
        game_mode,
        policy=lifecycle_policy.initial_scene_policy,
    )

    await send_session_created(ws, session, session_id, conversations=[], policy=lifecycle_policy)
    await send_scene_state(ws, session_id, world_service)
    await persist_and_send_initial_narration(ws, session_id, event_log_service, scene_package)
    await generate_and_send_initial_outline(
        ws,
        session_id,
        request_context.setting,
        policy=lifecycle_policy.initial_outline_policy,
    )


async def resolve_player_turn_context(
    ws: WebSocket,
    payload: dict,
    db: DatabaseService,
    policy: Optional[PlayerTurnPolicy] = None,
):
    turn_policy = policy or _player_turn_policy
    request_context = resolve_request_context(
        payload,
        policy=turn_policy.request_context_policy,
    )
    session_id = request_context.session_id or RuntimeConfig.get_default_session_id()
    player_id = request_context.player_id
    game_session = db.get_game_session(session_id)
    if not game_session:
        await send_error(
            ws,
            turn_policy.session_not_found_message,
            **{turn_policy.websocket_payload_policy.session_id_key: session_id},
        )
        return None

    return request_context, session_id, player_id, game_session


async def classify_player_intent_and_mode(
    ws: WebSocket,
    input_text: str,
    session_id: str,
    player_id: str,
    game_session: GameSession,
    world_service,
    character_service,
    policy: Optional[PlayerTurnPolicy] = None,
):
    turn_policy = policy or _player_turn_policy
    await send_pipeline_update(
        ws,
        turn_policy.intent_pipeline_stage,
        turn_policy.pipeline_processing_status,
        turn_policy.intent_analyzing_message,
    )
    intent_service = get_intent_service()
    intent = await intent_service.classify(
        input_text=input_text,
        session_id=session_id,
        player_id=player_id,
        world_service=world_service,
        character_service=character_service,
    )
    intent = await intent_service.resolve_menu_selection(
        intent=intent,
        session_id=session_id,
        player_id=player_id,
        world_service=world_service,
        character_service=character_service,
    )

    game_mode_service = get_game_mode_service()
    game_mode_plan = game_mode_service.plan_for(
        game_mode=game_session.game_mode,
        intent=intent,
        session_metadata=game_session.session_metadata,
    )
    await send_pipeline_update(
        ws,
        turn_policy.intent_pipeline_stage,
        turn_policy.pipeline_completed_status,
        turn_policy.intent_classified_message(intent, game_mode_plan),
    )
    return intent, game_mode_service, game_mode_plan


async def run_player_turn_agent(
    input_text: str,
    session_id: str,
    player_id: str,
    world_service,
    character_service,
    game_action_service,
    intent,
    game_mode_plan,
):
    from app.agent.core import determine_response_budget

    response_budget_chars, response_style = determine_response_budget(intent)
    context = AgentContext(
        session_id=session_id,
        player_id=player_id,
        world_service=world_service,
        character_service=character_service,
        memory_service=character_service.memory_service,
        director_service=_director_service,
        intent=intent,
        game_mode_plan=game_mode_plan,
        game_action_service=game_action_service,
        response_budget_chars=response_budget_chars,
        response_style=response_style,
        reasoning_enabled=False,
    )

    logger.info(f"[DEBUG] 开始Agent处理 - Session: {session_id}")
    logger.info(f"[DEBUG] Agent规划上下文已就绪 - Session: {session_id}")
    return context


def build_post_commit_callbacks(
    ws: WebSocket,
    session_id: str,
    world_service,
    policy: Optional[SessionLifecyclePolicy] = None,
    turn_policy: Optional[PlayerTurnPolicy] = None,
):
    lifecycle_policy = policy or _session_lifecycle_policy
    resolved_turn_policy = turn_policy or _player_turn_policy
    async def scene_update_callback(_turn_result):
        await send_scene_state(ws, session_id, world_service)

    async def story_beat_callback(turn_result):
        if turn_result.mode_update and getattr(turn_result.mode_update, "completed_beat_ids", None):
            await send_story_outline(ws, session_id)

    async def websocket_push_callback(turn_result):
        result = turn_result.agent_result
        for event in result.pipeline_events:
            await send_pipeline_update(
                ws,
                event.get("stage", resolved_turn_policy.default_result_pipeline_stage),
                event.get("status", resolved_turn_policy.default_result_pipeline_status),
                event.get("message", resolved_turn_policy.default_result_pipeline_message),
            )

        await manager.send_message(
            ws,
            resolved_turn_policy.character_response_message_type,
            serialize_agent_response(result, policy=resolved_turn_policy.websocket_payload_policy),
        )

        await send_world_events_for_effects(
            ws,
            turn_result.committed_effects,
            fallback_description=result.response,
        )

    async def recap_callback(_turn_result):
        recap_service = get_recap_service()
        try:
            should_generate = await recap_service.should_generate_recap(
                session_id,
                min_events=lifecycle_policy.auto_recap_min_events,
                min_time_hours=lifecycle_policy.auto_recap_min_time_hours,
            )
        except Exception as e:
            logger.warning(f"Failed to evaluate post-commit recap policy for {session_id}: {e}")
            return

        if not should_generate:
            return

        try:
            recap = await recap_service.auto_generate_contextual_recap(session_id)
        except Exception as e:
            logger.warning(f"Failed to generate post-commit recap for {session_id}: {e}")
            return

        if recap:
            await manager.send_message(ws, lifecycle_policy.session_recap_generated_message_type, {
                lifecycle_policy.recap_payload_key: serialize_session_recap(recap),
            })

    return [scene_update_callback, story_beat_callback, websocket_push_callback, recap_callback]


async def handle_player_input_turn(
    ws: WebSocket,
    payload: dict,
    db: DatabaseService,
    world_service,
    character_service,
    game_action_service,
    event_log_service: EventLogService,
    turn_pipeline,
    policy: Optional[PlayerTurnPolicy] = None,
):
    turn_policy = policy or _player_turn_policy
    input_text = payload.get(turn_policy.input_payload_key, turn_policy.default_input_text)
    turn_context = await resolve_player_turn_context(ws, payload, db, policy=turn_policy)
    if not turn_context:
        return False
    _, session_id, player_id, game_session = turn_context

    intent, game_mode_service, game_mode_plan = await classify_player_intent_and_mode(
        ws,
        input_text,
        session_id,
        player_id,
        game_session,
        world_service,
        character_service,
        policy=turn_policy,
    )
    effective_input = intent.input_text

    context = await run_player_turn_agent(
        effective_input,
        session_id,
        player_id,
        world_service,
        character_service,
        game_action_service,
        intent,
        game_mode_plan,
    )

    mode_update = game_mode_service.apply_turn_result(
        plan=game_mode_plan,
        intent=intent,
        input_text=effective_input,
        session_id=session_id,
        director_service=_director_service,
        db=db,
        event_log_service=event_log_service,
        persist=False,
    )
    await turn_pipeline.run(
        input_text=effective_input,
        context=context,
        world_service=world_service,
        character_service=character_service,
        event_log_service=event_log_service,
        mode_update=mode_update,
        mode_update_effect=turn_policy.mode_update_effect(
            game_mode_service=game_mode_service,
            game_mode_plan=game_mode_plan,
            intent=intent,
            input_text=effective_input,
            director_service=_director_service,
            db=db,
        ),
        process_func=process_player_input,
        post_commit_callbacks=build_post_commit_callbacks(
            ws,
            session_id,
            world_service,
            turn_policy=turn_policy,
        ),
    )
    logger.info(f"[DEBUG] Agent处理完成 - Session: {session_id}")
    return True


def get_websocket_dispatch_dependencies() -> WebSocketDispatchDependencies:
    return WebSocketDispatchDependencies(
        send_message=manager.send_message,
        send_error=send_error,
        send_pipeline_update=send_pipeline_update,
        send_game_state_update=send_game_state_update,
        advance_simulation_and_push=advance_simulation_and_push,
        handle_load_session=handle_load_session,
        handle_create_session=handle_create_session,
        handle_player_input_turn=handle_player_input_turn,
        get_session_turn_lock=get_session_turn_lock,
        get_recap_service=get_recap_service,
    )


def get_websocket_message_handlers() -> Dict[str, WebSocketMessageHandler]:
    return build_websocket_message_handlers(get_websocket_dispatch_dependencies())


async def handle_message(
    ws: WebSocket,
    client_id: str,
    message: dict,
    policy: Optional[WebSocketInboundPolicy] = None,
):
    inbound_policy = policy or _websocket_inbound_policy
    m_type = inbound_policy.message_type(message)
    payload = inbound_policy.payload(message)

    context = WebSocketMessageContext(
        ws=ws,
        client_id=client_id,
        message_type=m_type,
        payload=payload,
        world_service=get_world_service(),
        character_service=get_character_service(),
        db=DatabaseService.get_instance(),
        event_log_service=get_event_log_service(),
        game_action_service=get_game_action_service(),
        turn_pipeline=get_turn_pipeline(),
    )
    handler = get_websocket_message_handlers().get(m_type)
    if not handler:
        logger.warning(inbound_policy.unhandled_message(m_type))
        return
    await handler(context)


if __name__ == "__main__":
    import uvicorn
    port = RuntimeConfig.get_game_server_port()
    uvicorn.run(app, host="0.0.0.0", port=port)
