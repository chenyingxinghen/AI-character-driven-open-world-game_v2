from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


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


class EventLogService:
    """Structured event log facade over the existing story_event table."""

    def __init__(self, db: Optional[Any] = None):
        if db is None:
            from app.services.database import DatabaseService
            db = DatabaseService.get_instance()
        self.db = db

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
            event_type="player_action",
            source=player_id,
            summary=input_text,
            payload={
                "schema": "game_event.v1",
                "kind": "player_action",
                "player_id": player_id,
                "intent": self._model_dump(intent),
                "game_mode_plan": self._model_dump(game_mode_plan),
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
            event_type="npc_action",
            source="dungeon_master",
            summary=response,
            payload={
                "schema": "game_event.v1",
                "kind": "npc_response",
                "thought": thought,
                "mode_update": self._model_dump(mode_update),
                "tool_stats": tool_stats or {},
                "action_plan": self._model_dump(action_plan),
                "game_action_result": self._model_dump(game_action_result),
            },
        )
        return self._save(envelope, involved_character_ids=["dungeon_master"])

    def record_world_change(
        self,
        session_id: str,
        description: str,
        source: str = "world",
        payload: Optional[Dict[str, Any]] = None,
    ):
        envelope = GameEventEnvelope(
            session_id=session_id,
            event_type="world_event",
            source=source,
            summary=description,
            payload={
                "schema": "game_event.v1",
                "kind": "world_change",
                **(payload or {}),
            },
        )
        return self._save(envelope, involved_character_ids=[source])

    def record_action_world_effect(
        self,
        session_id: str,
        game_action_result: Optional[Dict[str, Any]],
    ):
        if not game_action_result:
            return None

        action = game_action_result.get("action")
        metadata = game_action_result.get("metadata") or {}
        if action not in {"movement", "character_creation", "location_creation"}:
            return None
        if action == "movement" and not metadata.get("success"):
            return None
        if action in {"character_creation", "location_creation"} and not metadata.get("created"):
            return None

        return self.record_world_change(
            session_id=session_id,
            description=game_action_result.get("response") or f"Game action changed the world: {action}",
            source="game_action",
            payload={
                "kind": "game_action_world_change",
                "action": action,
                "game_action_result": game_action_result,
            },
        )

    def get_replay_timeline(self, session_id: str, limit: int = 100) -> List[GameEventEnvelope]:
        events = list(reversed(self.db.get_session_events(session_id, limit=limit)))
        return [self._from_story_event(event) for event in events]

    def get_conversation_history(self, session_id: str, limit: int = 100) -> List[Dict[str, Any]]:
        """Convert persisted story events into frontend chat messages."""
        events = list(reversed(self.db.get_session_events(session_id, limit=limit)))
        return [self._to_conversation_message(event) for event in events]

    def get_replay_turns(self, session_id: str, limit: int = 100) -> List[ReplayTurn]:
        timeline = self.get_replay_timeline(session_id, limit=limit)
        turns: List[ReplayTurn] = []
        current: Optional[ReplayTurn] = None

        for event in timeline:
            if event.event_type == "player_action":
                if current:
                    turns.append(current)
                current = ReplayTurn(
                    turn_index=len(turns) + 1,
                    player_event=event,
                    intent=event.payload.get("intent"),
                    game_mode_plan=event.payload.get("game_mode_plan"),
                    started_at=event.created_at,
                )
                continue

            if current is None:
                current = ReplayTurn(turn_index=len(turns) + 1, started_at=event.created_at)

            if event.event_type == "npc_action":
                current.response_event = event
                current.mode_update = event.payload.get("mode_update")
                current.action_plan = event.payload.get("action_plan")
                current.game_action_result = event.payload.get("game_action_result")
                current.completed_at = event.created_at
            elif event.event_type == "world_event":
                current.world_events.append(event)
                current.completed_at = event.created_at
            else:
                current.world_events.append(event)
                current.completed_at = event.created_at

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
                "event_source": envelope.source,
                "recorded_at": datetime.now(timezone.utc).isoformat(),
            },
        )

    def _from_story_event(self, event: Any) -> GameEventEnvelope:
        story_data = event.story_data or {}
        source = story_data.get("event_source")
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
        involved_character_ids = event.involved_character_ids or []
        if event.event_type == "player_action":
            role = "player"
            sender = None
        elif event.event_type == "npc_action":
            role = "narrator" if "dungeon_master" in involved_character_ids else "agent"
            sender = "AI Game Master"
        elif event.event_type == "world_event":
            role = "narrator"
            sender = "Narrator"
        elif event.event_type == "director_intervention":
            role = "system"
            sender = "Director"
        else:
            role = "system"
            sender = None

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

    def _model_dump(self, value: Any) -> Any:
        if value is None:
            return None
        if hasattr(value, "model_dump"):
            return value.model_dump()
        if hasattr(value, "dict"):
            return value.dict()
        return value
