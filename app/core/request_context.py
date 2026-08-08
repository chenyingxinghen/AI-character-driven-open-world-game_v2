from dataclasses import dataclass
from typing import Any, Mapping, Optional, Tuple

from app.core.runtime_config import RuntimeConfig


@dataclass(frozen=True)
class RequestContext:
    session_id: Optional[str]
    user_id: str
    player_id: str
    setting: str
    game_mode: str


@dataclass(frozen=True)
class RequestContextPolicy:
    session_id_keys: Tuple[str, ...] = ("sessionId", "session_id")
    user_id_key: str = "userId"
    player_id_key: str = "playerId"
    setting_key: str = "setting"
    game_mode_key: str = "gameMode"

    def first_payload_value(self, payload: Mapping[str, Any], keys: Tuple[str, ...]) -> Any:
        for key in keys:
            value = payload.get(key)
            if value:
                return value
        return None


def resolve_request_context(
    payload: Optional[Mapping[str, Any]] = None,
    policy: Optional[RequestContextPolicy] = None,
) -> RequestContext:
    payload = payload or {}
    resolved_policy = policy or RequestContextPolicy()
    user_id = payload.get(resolved_policy.user_id_key) or RuntimeConfig.get_default_user_id()
    player_id = payload.get(resolved_policy.player_id_key) or user_id
    session_id = resolved_policy.first_payload_value(payload, resolved_policy.session_id_keys)
    setting = payload.get(resolved_policy.setting_key) or RuntimeConfig.get_default_setting()
    game_mode = payload.get(resolved_policy.game_mode_key) or RuntimeConfig.get_default_game_mode()
    return RequestContext(
        session_id=session_id,
        user_id=user_id,
        player_id=player_id,
        setting=setting,
        game_mode=game_mode,
    )


def require_session_id(
    payload: Optional[Mapping[str, Any]] = None,
    policy: Optional[RequestContextPolicy] = None,
) -> str:
    context = resolve_request_context(payload, policy=policy)
    return context.session_id or RuntimeConfig.get_default_session_id()
