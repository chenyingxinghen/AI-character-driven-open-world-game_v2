from typing import Any, Dict, List, Optional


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
            "day": state.game_time.day,
            "hour": state.game_time.hour,
            "minute": state.game_time.minute,
            "season": state.game_time.season.value,
            "year": state.game_time.year,
            "formatted": state.game_time.format_time(),
        },
        "weather": state.weather.value,
        "atmosphere": location.atmosphere or state.atmosphere,
    }


def serialize_partial_game_state(
    session_id: str,
    state: Any,
    current_location_id: Optional[str] = None,
    reason: str = "World state is not initialized for this session",
) -> Dict[str, Any]:
    location_id = current_location_id or getattr(state, "current_location_id", None) or "unknown"
    location_name = "Unknown Location" if location_id == "unknown" else location_id.replace("_", " ").title()
    return {
        "initialized": False,
        "sessionId": session_id,
        "reason": reason,
        "location": {
            "id": location_id,
            "name": location_name,
            "description": "世界状态尚未完全恢复。你可以继续加载场景或重新初始化当前位置。",
            "region": "uninitialized",
            "connections": [],
        },
        "game_time": {
            "day": state.game_time.day,
            "hour": state.game_time.hour,
            "minute": state.game_time.minute,
            "season": state.game_time.season.value,
            "year": state.game_time.year,
            "formatted": state.game_time.format_time(),
        },
        "weather": state.weather.value,
        "atmosphere": getattr(state, "atmosphere", "unstable"),
    }


def serialize_session_load_warning(session_id: str, stage: str, message: str) -> Dict[str, Any]:
    return {
        "sessionId": session_id,
        "stage": stage,
        "message": message,
    }
