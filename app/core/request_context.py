from dataclasses import dataclass
from typing import Any, Mapping, Optional

from app.core.runtime_config import RuntimeConfig


@dataclass(frozen=True)
class RequestContext:
    session_id: Optional[str]
    user_id: str
    player_id: str
    setting: str
    game_mode: str


def resolve_request_context(payload: Optional[Mapping[str, Any]] = None) -> RequestContext:
    payload = payload or {}
    user_id = payload.get("userId") or RuntimeConfig.get_default_user_id()
    player_id = payload.get("playerId") or user_id
    session_id = payload.get("sessionId") or payload.get("session_id")
    setting = payload.get("setting") or RuntimeConfig.get_default_setting()
    game_mode = payload.get("gameMode") or RuntimeConfig.get_default_game_mode()
    return RequestContext(
        session_id=session_id,
        user_id=user_id,
        player_id=player_id,
        setting=setting,
        game_mode=game_mode,
    )


def require_session_id(payload: Optional[Mapping[str, Any]] = None) -> str:
    context = resolve_request_context(payload)
    return context.session_id or RuntimeConfig.get_default_session_id()
