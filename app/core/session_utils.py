from dataclasses import dataclass
from typing import Any, Mapping, Optional

from app.core.request_context import RequestContextPolicy, resolve_request_context


@dataclass(frozen=True)
class SessionResolution:
    session_id: Optional[str]
    exists: bool
    error_message: Optional[str] = None


@dataclass(frozen=True)
class SessionPayloadPolicy:
    error_message_key: str = "message"


def extract_session_id(
    payload: Optional[Mapping[str, Any]] = None,
    request_policy: Optional[RequestContextPolicy] = None,
) -> Optional[str]:
    return resolve_request_context(payload, policy=request_policy).session_id


def require_existing_session(
    db: Any,
    payload: Optional[Mapping[str, Any]] = None,
    *,
    missing_message: str = "Session ID is required",
    not_found_message: str = "Session not found",
    request_policy: Optional[RequestContextPolicy] = None,
) -> SessionResolution:
    session_id = extract_session_id(payload, request_policy=request_policy)
    if not session_id:
        return SessionResolution(
            session_id=None,
            exists=False,
            error_message=missing_message,
        )

    session = db.get_game_session(session_id)
    if not session:
        return SessionResolution(
            session_id=session_id,
            exists=False,
            error_message=not_found_message,
        )

    return SessionResolution(session_id=session_id, exists=True)


def error_payload(
    message: str,
    payload_policy: Optional[SessionPayloadPolicy] = None,
    **extra: Any,
) -> dict[str, Any]:
    resolved_policy = payload_policy or SessionPayloadPolicy()
    payload = {resolved_policy.error_message_key: message}
    payload.update(extra)
    return payload
