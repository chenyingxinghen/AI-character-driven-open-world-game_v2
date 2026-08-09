from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from app.core.actors import GAME_MASTER_ID, GAME_MASTER_NAME


@dataclass(frozen=True)
class WebSocketPayloadPolicy:
    session_id_key: str = "sessionId"
    unknown_location_id: str = "unknown"
    unknown_location_name: str = "Unknown Location"
    partial_state_reason: str = "World state is not initialized for this session"
    partial_state_description: str = "世界状态尚未完全恢复。你可以继续加载场景或重新初始化当前位置。"
    partial_state_region: str = "uninitialized"
    partial_state_connections: tuple[str, ...] = ()
    partial_state_atmosphere: str = "unstable"
    location_id_separator: str = "_"
    agent_response_attr: str = "response"
    agent_game_action_result_attr: str = "game_action_result"
    agent_action_plan_attr: str = "action_plan"
    agent_tool_stats_attr: str = "tool_stats"
    agent_director_intervention_attr: str = "director_intervention"
    agent_character_id_key: str = "characterId"
    agent_character_name_key: str = "characterName"
    agent_content_key: str = "content"
    agent_response_type_key: str = "type"
    agent_game_action_result_key: str = "game_action_result"
    agent_followup_actions_key: str = "followup_actions"
    agent_action_plan_key: str = "action_plan"
    agent_tool_stats_key: str = "tool_stats"
    agent_director_intervention_key: str = "director_intervention"
    default_agent_response_type: str = "narration"
    warning_stage_key: str = "stage"
    warning_message_key: str = "message"
    scene_id_key: str = "id"
    scene_title_key: str = "title"
    scene_description_key: str = "description"
    scene_region_key: str = "region"
    scene_connections_key: str = "connections"
    scene_weather_key: str = "weather"
    scene_atmosphere_key: str = "atmosphere"
    game_time_key: str = "game_time"
    game_time_day_key: str = "day"
    game_time_hour_key: str = "hour"
    game_time_minute_key: str = "minute"
    game_time_season_key: str = "season"
    game_time_year_key: str = "year"
    game_time_formatted_key: str = "formatted"
    scene_characters_key: str = "characters"
    scene_character_id_key: str = "id"
    scene_character_name_key: str = "name"
    scene_character_description_key: str = "description"
    scene_character_emotion_key: str = "dominant_emotion"
    scene_character_last_action_key: str = "last_action"

    def location_display_name(self, location_id: str) -> str:
        if location_id == self.unknown_location_id:
            return self.unknown_location_name
        return location_id.replace(self.location_id_separator, " ").title()


def serialize_game_time(state: Any, policy: Optional[WebSocketPayloadPolicy] = None) -> Dict[str, Any]:
    payload_policy = policy or WebSocketPayloadPolicy()
    return {
        payload_policy.game_time_day_key: state.game_time.day,
        payload_policy.game_time_hour_key: state.game_time.hour,
        payload_policy.game_time_minute_key: state.game_time.minute,
        payload_policy.game_time_season_key: state.game_time.season.value,
        payload_policy.game_time_year_key: state.game_time.year,
        payload_policy.game_time_formatted_key: state.game_time.format_time(),
    }


def serialize_scene_character(
    character: Any,
    state: Any = None,
    policy: Optional[WebSocketPayloadPolicy] = None,
) -> Dict[str, Any]:
    """Serialize one present character for the scene roster."""
    payload_policy = policy or WebSocketPayloadPolicy()
    dominant_emotion = None
    last_action = None
    if state is not None:
        emotional_state = getattr(state, "emotional_state", None)
        if emotional_state is not None:
            dominant_emotion = emotional_state.get_dominant_emotion()
        last_action = getattr(state, "last_action", None)
    return {
        payload_policy.scene_character_id_key: character.id,
        payload_policy.scene_character_name_key: character.name,
        payload_policy.scene_character_description_key: character.description,
        payload_policy.scene_character_emotion_key: dominant_emotion,
        payload_policy.scene_character_last_action_key: last_action,
    }


def serialize_scene_characters(
    characters: Any,
    states: Optional[Dict[str, Any]] = None,
    policy: Optional[WebSocketPayloadPolicy] = None,
) -> List[Dict[str, Any]]:
    resolved_states = states or {}
    return [
        serialize_scene_character(character, resolved_states.get(character.id), policy=policy)
        for character in characters or []
    ]


def serialize_scene_state(
    location: Any,
    state: Any,
    policy: Optional[WebSocketPayloadPolicy] = None,
    characters: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    payload_policy = policy or WebSocketPayloadPolicy()
    return {
        payload_policy.scene_characters_key: characters or [],
        payload_policy.scene_id_key: location.id,
        payload_policy.scene_title_key: location.name,
        payload_policy.scene_description_key: location.description,
        payload_policy.scene_region_key: location.region,
        payload_policy.scene_connections_key: location.connections,
        payload_policy.scene_weather_key: state.weather.value,
        payload_policy.scene_atmosphere_key: location.atmosphere or state.atmosphere,
        payload_policy.game_time_key: serialize_game_time(state, policy=payload_policy),
    }


def serialize_session_recap(recap: Any) -> Dict[str, Any]:
    return {
        "id": recap.id,
        "session_id": recap.session_id,
        "title": recap.title,
        "summary": recap.summary,
        "key_events": recap.key_events,
        "character_developments": recap.character_developments,
        "start_time": recap.start_time.isoformat(),
        "end_time": recap.end_time.isoformat(),
        "created_at": recap.created_at.isoformat(),
    }


def serialize_recap_list(recaps: List[Any]) -> List[Dict[str, Any]]:
    return [serialize_session_recap(recap) for recap in recaps]


def serialize_session_summary(summary: Any) -> Dict[str, Any]:
    return {
        "id": summary.id,
        "session_id": summary.session_id,
        "total_events": summary.total_events,
        "total_interactions": summary.total_interactions,
        "unique_characters_involved": summary.unique_characters_involved,
        "locations_visited": summary.locations_visited,
        "narrative_summary": summary.narrative_summary,
        "emotional_arc": summary.emotional_arc,
        "key_themes": summary.key_themes,
        "first_event_time": summary.first_event_time.isoformat() if summary.first_event_time else None,
        "last_event_time": summary.last_event_time.isoformat() if summary.last_event_time else None,
        "created_at": summary.created_at.isoformat(),
        "updated_at": summary.updated_at.isoformat(),
    }


def serialize_game_state(location: Any, state: Any) -> Dict[str, Any]:
    return {
        "initialized": True,
        "location": {
            "id": location.id,
            "name": location.name,
            "description": location.description,
            "region": location.region,
            "connections": location.connections,
        },
        "game_time": {
            **serialize_game_time(state),
        },
        "weather": state.weather.value,
        "atmosphere": location.atmosphere or state.atmosphere,
    }


def serialize_partial_game_state(
    session_id: str,
    state: Any,
    current_location_id: Optional[str] = None,
    reason: Optional[str] = None,
    policy: Optional[WebSocketPayloadPolicy] = None,
) -> Dict[str, Any]:
    payload_policy = policy or WebSocketPayloadPolicy()
    location_id = (
        current_location_id
        or getattr(state, "current_location_id", None)
        or payload_policy.unknown_location_id
    )
    resolved_reason = payload_policy.partial_state_reason if reason is None else reason
    return {
        "initialized": False,
        payload_policy.session_id_key: session_id,
        "reason": resolved_reason,
        "location": {
            "id": location_id,
            "name": payload_policy.location_display_name(location_id),
            "description": payload_policy.partial_state_description,
            "region": payload_policy.partial_state_region,
            "connections": list(payload_policy.partial_state_connections),
        },
        "game_time": {
            **serialize_game_time(state, policy=payload_policy),
        },
        "weather": state.weather.value,
        "atmosphere": getattr(state, "atmosphere", payload_policy.partial_state_atmosphere),
    }


def serialize_agent_response(
    result: Any,
    character_id: str = GAME_MASTER_ID,
    character_name: str = GAME_MASTER_NAME,
    response_type: Optional[str] = None,
    policy: Optional[WebSocketPayloadPolicy] = None,
) -> Dict[str, Any]:
    payload_policy = policy or WebSocketPayloadPolicy()
    resolved_response_type = (
        payload_policy.default_agent_response_type
        if response_type is None
        else response_type
    )
    game_action_result = getattr(result, payload_policy.agent_game_action_result_attr, None)
    followup_actions = []
    if isinstance(game_action_result, dict):
        followup_actions = game_action_result.get(payload_policy.agent_followup_actions_key) or []

    return {
        payload_policy.agent_character_id_key: character_id,
        payload_policy.agent_character_name_key: character_name,
        payload_policy.agent_content_key: getattr(result, payload_policy.agent_response_attr, ""),
        payload_policy.agent_response_type_key: resolved_response_type,
        payload_policy.agent_game_action_result_key: game_action_result,
        payload_policy.agent_followup_actions_key: followup_actions,
        payload_policy.agent_action_plan_key: getattr(result, payload_policy.agent_action_plan_attr, None),
        payload_policy.agent_tool_stats_key: getattr(result, payload_policy.agent_tool_stats_attr, {}),
        payload_policy.agent_director_intervention_key: getattr(
            result,
            payload_policy.agent_director_intervention_attr,
            None,
        ),
    }


def serialize_session_load_warning(
    session_id: str,
    stage: str,
    message: str,
    policy: Optional[WebSocketPayloadPolicy] = None,
) -> Dict[str, Any]:
    payload_policy = policy or WebSocketPayloadPolicy()
    return {
        payload_policy.session_id_key: session_id,
        payload_policy.warning_stage_key: stage,
        payload_policy.warning_message_key: message,
    }
