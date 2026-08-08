from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple

from pydantic import BaseModel, Field

from app.core.actors import GAME_MASTER_ID, GAME_MASTER_NAME, NARRATOR_NAME
from app.core.serialization import dump_mapping, dump_model


class GameEventEnvelope(BaseModel):
    id: Optional[str] = None
    session_id: str
    event_type: str
    source: str
    summary: str
    payload: Dict[str, Any] = Field(default_factory=dict)
    created_at: Optional[str] = None


class ReplayTurn(BaseModel):
    turn_index: int
    player_event: Optional[GameEventEnvelope] = None
    response_event: Optional[GameEventEnvelope] = None
    world_events: List[GameEventEnvelope] = Field(default_factory=list)
    intent: Optional[Dict[str, Any]] = None
    game_mode_plan: Optional[Dict[str, Any]] = None
    mode_update: Optional[Dict[str, Any]] = None
    action_plan: Optional[Dict[str, Any]] = None
    game_action_result: Optional[Dict[str, Any]] = None
    started_at: Optional[str] = None
    completed_at: Optional[str] = None


@dataclass
class ReplayEventContext:
    event: GameEventEnvelope
    turns: List[ReplayTurn]
    current_turn: Optional[ReplayTurn] = None


@dataclass
class ActionWorldEffectContext:
    session_id: str
    game_action_result: Dict[str, Any]
    action: str
    metadata: Dict[str, Any]
    service: Any


ConversationMessageProjector = Callable[[Any], Dict[str, Any]]
ReplayEventHandler = Callable[[ReplayEventContext], Optional[ReplayTurn]]
ActionWorldEffectRecorder = Callable[[ActionWorldEffectContext], Optional[Any]]


@dataclass(frozen=True)
class EventLogPolicy:
    schema_version: str = "game_event.v1"
    schema_payload_key: str = "schema"
    kind_payload_key: str = "kind"
    player_action_event_type: str = "player_action"
    player_action_kind: str = "player_action"
    player_id_payload_key: str = "player_id"
    intent_payload_key: str = "intent"
    game_mode_plan_payload_key: str = "game_mode_plan"
    npc_action_event_type: str = "npc_action"
    npc_response_kind: str = "npc_response"
    npc_response_source: str = GAME_MASTER_ID
    npc_thought_payload_key: str = "thought"
    npc_mode_update_payload_key: str = "mode_update"
    npc_tool_stats_payload_key: str = "tool_stats"
    npc_action_plan_payload_key: str = "action_plan"
    npc_game_action_result_payload_key: str = "game_action_result"
    world_event_type: str = "world_event"
    world_change_kind: str = "world_change"
    default_world_source: str = "world"
    event_source_payload_key: str = "event_source"
    legacy_event_source_payload_keys: Tuple[str, ...] = ("event_source",)
    recorded_at_payload_key: str = "recorded_at"
    default_replay_timeline_limit: int = 100
    default_conversation_history_limit: int = 100
    default_replay_turn_limit: int = 100
    movement_action: str = "movement"
    character_creation_action: str = "character_creation"
    location_creation_action: str = "location_creation"
    game_action_source: str = "game_action"
    game_action_world_change_kind: str = "game_action_world_change"
    game_action_world_change_template: str = "Game action changed the world: {action}"
    game_action_result_action_key: str = "action"
    game_action_result_metadata_key: str = "metadata"
    game_action_result_response_key: str = "response"
    movement_success_metadata_key: str = "success"
    creation_created_metadata_key: str = "created"
    game_action_world_change_action_payload_key: str = "action"
    game_action_world_change_result_payload_key: str = "game_action_result"


class EventLogService:
    """Structured event log facade over the existing story_event table."""

    def __init__(
        self,
        db: Optional[Any] = None,
        conversation_projectors: Optional[Dict[str, ConversationMessageProjector]] = None,
        replay_event_handlers: Optional[Dict[str, ReplayEventHandler]] = None,
        action_world_effect_recorders: Optional[Dict[str, ActionWorldEffectRecorder]] = None,
        policy: Optional[EventLogPolicy] = None,
    ):
        if db is None:
            from app.services.database import DatabaseService
            db = DatabaseService.get_instance()
        self.db = db
        self.policy = policy or EventLogPolicy()
        self.conversation_projectors: Dict[str, ConversationMessageProjector] = (
            self._default_conversation_projectors()
        )
        if conversation_projectors:
            self.conversation_projectors.update(conversation_projectors)

        self.replay_event_handlers: Dict[str, ReplayEventHandler] = self._default_replay_event_handlers()
        if replay_event_handlers:
            self.replay_event_handlers.update(replay_event_handlers)

        self.action_world_effect_recorders: Dict[str, ActionWorldEffectRecorder] = (
            self._default_action_world_effect_recorders()
        )
        if action_world_effect_recorders:
            self.action_world_effect_recorders.update(action_world_effect_recorders)

    def register_conversation_projector(
        self,
        event_type: str,
        projector: ConversationMessageProjector,
    ) -> None:
        self.conversation_projectors[event_type] = projector

    def register_replay_event_handler(
        self,
        event_type: str,
        handler: ReplayEventHandler,
    ) -> None:
        self.replay_event_handlers[event_type] = handler

    def register_action_world_effect_recorder(
        self,
        action: str,
        recorder: ActionWorldEffectRecorder,
    ) -> None:
        self.action_world_effect_recorders[action] = recorder

    def record_player_action(
        self,
        session_id: str,
        player_id: str,
        input_text: str,
        intent: Any,
        game_mode_plan: Any,
    ):
        envelope = GameEventEnvelope(
            session_id=session_id,
            event_type=self.policy.player_action_event_type,
            source=player_id,
            summary=input_text,
            payload={
                self.policy.schema_payload_key: self.policy.schema_version,
                self.policy.kind_payload_key: self.policy.player_action_kind,
                self.policy.player_id_payload_key: player_id,
                self.policy.intent_payload_key: dump_model(intent),
                self.policy.game_mode_plan_payload_key: dump_model(game_mode_plan),
            },
        )
        return self._save(envelope, involved_character_ids=[player_id])

    def record_npc_response(
        self,
        session_id: str,
        response: str,
        thought: str,
        mode_update: Any = None,
        tool_stats: Optional[Dict[str, Any]] = None,
        action_plan: Any = None,
        game_action_result: Any = None,
    ):
        envelope = GameEventEnvelope(
            session_id=session_id,
            event_type=self.policy.npc_action_event_type,
            source=self.policy.npc_response_source,
            summary=response,
            payload={
                self.policy.schema_payload_key: self.policy.schema_version,
                self.policy.kind_payload_key: self.policy.npc_response_kind,
                self.policy.npc_thought_payload_key: thought,
                self.policy.npc_mode_update_payload_key: dump_model(mode_update),
                self.policy.npc_tool_stats_payload_key: tool_stats or {},
                self.policy.npc_action_plan_payload_key: dump_model(action_plan),
                self.policy.npc_game_action_result_payload_key: dump_model(game_action_result),
            },
        )
        return self._save(envelope, involved_character_ids=[self.policy.npc_response_source])

    def record_world_change(
        self,
        session_id: str,
        description: str,
        source: Optional[str] = None,
        payload: Optional[Dict[str, Any]] = None,
    ):
        if source is None:
            source = self.policy.default_world_source
        envelope = GameEventEnvelope(
            session_id=session_id,
            event_type=self.policy.world_event_type,
            source=source,
            summary=description,
            payload={
                self.policy.schema_payload_key: self.policy.schema_version,
                self.policy.kind_payload_key: self.policy.world_change_kind,
                **(payload or {}),
            },
        )
        return self._save(envelope, involved_character_ids=[source])

    def record_action_world_effect(
        self,
        session_id: str,
        game_action_result: Optional[Any],
    ):
        game_action_data = dump_mapping(game_action_result)
        if not game_action_data:
            return None

        action = game_action_data.get(self.policy.game_action_result_action_key)
        recorder = self.action_world_effect_recorders.get(action)
        if not recorder:
            return None

        return recorder(ActionWorldEffectContext(
            session_id=session_id,
            game_action_result=game_action_data,
            action=action,
            metadata=game_action_data.get(self.policy.game_action_result_metadata_key) or {},
            service=self,
        ))

    def get_replay_timeline(self, session_id: str, limit: Optional[int] = None) -> List[GameEventEnvelope]:
        resolved_limit = limit if limit is not None else self.policy.default_replay_timeline_limit
        events = list(reversed(self.db.get_session_events(session_id, limit=resolved_limit)))
        return [self._from_story_event(event) for event in events]

    def get_conversation_history(self, session_id: str, limit: Optional[int] = None) -> List[Dict[str, Any]]:
        """Convert persisted story events into frontend chat messages."""
        resolved_limit = limit if limit is not None else self.policy.default_conversation_history_limit
        events = list(reversed(self.db.get_session_events(session_id, limit=resolved_limit)))
        return [self._to_conversation_message(event) for event in events]

    def get_replay_turns(self, session_id: str, limit: Optional[int] = None) -> List[ReplayTurn]:
        resolved_limit = limit if limit is not None else self.policy.default_replay_turn_limit
        timeline = self.get_replay_timeline(session_id, limit=resolved_limit)
        turns: List[ReplayTurn] = []
        current: Optional[ReplayTurn] = None

        for event in timeline:
            handler = self.replay_event_handlers.get(event.event_type, self._append_world_replay_event)
            current = handler(ReplayEventContext(
                event=event,
                turns=turns,
                current_turn=current,
            ))

        if current:
            turns.append(current)

        return turns

    def _save(self, envelope: GameEventEnvelope, involved_character_ids: Optional[List[str]] = None):
        return self.db.save_story_event(
            session_id=envelope.session_id,
            event_type=envelope.event_type,
            description=envelope.summary,
            involved_character_ids=involved_character_ids or [envelope.source],
            story_data={
                **envelope.payload,
                self.policy.event_source_payload_key: envelope.source,
                self.policy.recorded_at_payload_key: datetime.now(timezone.utc).isoformat(),
            },
        )

    def _from_story_event(self, event: Any) -> GameEventEnvelope:
        story_data = event.story_data or {}
        source = story_data.get(self.policy.event_source_payload_key)
        if not source:
            for key in self.policy.legacy_event_source_payload_keys:
                source = story_data.get(key)
                if source:
                    break
        if not source:
            involved = event.involved_character_ids or []
            source = involved[0] if involved else event.event_type

        return GameEventEnvelope(
            id=event.id,
            session_id=event.session_id,
            event_type=event.event_type,
            source=source,
            summary=event.description,
            payload=story_data,
            created_at=event.created_at.isoformat() if event.created_at else None,
        )

    def _to_conversation_message(self, event: Any) -> Dict[str, Any]:
        projector = self.conversation_projectors.get(event.event_type, self._project_system_message)
        return projector(event)

    def _default_conversation_projectors(self) -> Dict[str, ConversationMessageProjector]:
        return {
            self.policy.player_action_event_type: self._project_player_message,
            self.policy.npc_action_event_type: self._project_npc_message,
            self.policy.world_event_type: self._project_world_message,
            "director_intervention": self._project_director_message,
        }

    def _default_replay_event_handlers(self) -> Dict[str, ReplayEventHandler]:
        return {
            self.policy.player_action_event_type: self._start_player_replay_turn,
            self.policy.npc_action_event_type: self._attach_npc_replay_event,
            self.policy.world_event_type: self._append_world_replay_event,
        }

    def _default_action_world_effect_recorders(self) -> Dict[str, ActionWorldEffectRecorder]:
        return {
            self.policy.movement_action: self._record_movement_world_effect,
            self.policy.character_creation_action: self._record_creation_world_effect,
            self.policy.location_creation_action: self._record_creation_world_effect,
        }

    def _start_player_replay_turn(self, context: ReplayEventContext) -> ReplayTurn:
        if context.current_turn:
            context.turns.append(context.current_turn)

        event = context.event
        return ReplayTurn(
            turn_index=len(context.turns) + 1,
            player_event=event,
            intent=event.payload.get(self.policy.intent_payload_key),
            game_mode_plan=event.payload.get(self.policy.game_mode_plan_payload_key),
            started_at=event.created_at,
        )

    def _attach_npc_replay_event(self, context: ReplayEventContext) -> ReplayTurn:
        current = self._ensure_replay_turn(context)
        event = context.event
        current.response_event = event
        current.mode_update = event.payload.get(self.policy.npc_mode_update_payload_key)
        current.action_plan = event.payload.get(self.policy.npc_action_plan_payload_key)
        current.game_action_result = event.payload.get(self.policy.npc_game_action_result_payload_key)
        current.completed_at = event.created_at
        return current

    def _append_world_replay_event(self, context: ReplayEventContext) -> ReplayTurn:
        current = self._ensure_replay_turn(context)
        current.world_events.append(context.event)
        current.completed_at = context.event.created_at
        return current

    def _ensure_replay_turn(self, context: ReplayEventContext) -> ReplayTurn:
        if context.current_turn:
            return context.current_turn
        return ReplayTurn(
            turn_index=len(context.turns) + 1,
            started_at=context.event.created_at,
        )

    def _record_movement_world_effect(self, context: ActionWorldEffectContext):
        if not context.metadata.get(self.policy.movement_success_metadata_key):
            return None
        return self._record_game_action_world_change(context)

    def _record_creation_world_effect(self, context: ActionWorldEffectContext):
        if not context.metadata.get(self.policy.creation_created_metadata_key):
            return None
        return self._record_game_action_world_change(context)

    def _record_game_action_world_change(self, context: ActionWorldEffectContext):
        return self.record_world_change(
            session_id=context.session_id,
            description=(
                context.game_action_result.get(self.policy.game_action_result_response_key)
                or self.policy.game_action_world_change_template.format(action=context.action)
            ),
            source=self.policy.game_action_source,
            payload={
                self.policy.kind_payload_key: self.policy.game_action_world_change_kind,
                self.policy.game_action_world_change_action_payload_key: context.action,
                self.policy.game_action_world_change_result_payload_key: context.game_action_result,
            },
        )

    def _project_player_message(self, event: Any) -> Dict[str, Any]:
        return self._conversation_message(event, role="player", sender=None)

    def _project_npc_message(self, event: Any) -> Dict[str, Any]:
        involved_character_ids = event.involved_character_ids or []
        role = "narrator" if self.policy.npc_response_source in involved_character_ids else "agent"
        return self._conversation_message(event, role=role, sender=GAME_MASTER_NAME)

    def _project_world_message(self, event: Any) -> Dict[str, Any]:
        return self._conversation_message(event, role="narrator", sender=NARRATOR_NAME)

    def _project_director_message(self, event: Any) -> Dict[str, Any]:
        return self._conversation_message(event, role="system", sender="Director")

    def _project_system_message(self, event: Any) -> Dict[str, Any]:
        return self._conversation_message(event, role="system", sender=None)

    def _conversation_message(self, event: Any, role: str, sender: Optional[str]) -> Dict[str, Any]:
        involved_character_ids = event.involved_character_ids or []
        return {
            "id": event.id,
            "role": role,
            "sender": sender,
            "content": event.description,
            "timestamp": int(event.created_at.timestamp() * 1000),
            "metadata": {
                "event_type": event.event_type,
                "location_id": event.location_id,
                "involved_character_ids": involved_character_ids,
                "story_data": event.story_data,
            },
        }
