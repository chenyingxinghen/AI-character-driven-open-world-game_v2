from dataclasses import dataclass
from typing import Any, Mapping, Optional

from app.core.request_context import resolve_request_context


@dataclass(frozen=True)
class SessionResolution:
    session_id: Optional[str]
    exists: bool
    error_message: Optional[str] = None


def extract_session_id(payload: Optional[Mapping[str, Any]] = None) -> Optional[str]:
    return resolve_request_context(payload).session_id


def require_existing_session(
    db: Any,
    payload: Optional[Mapping[str, Any]] = None,
    *,
    missing_message: str = "Session ID is required",
    not_found_message: str = "Session not found",
) -> SessionResolution:
    session_id = extract_session_id(payload)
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


def error_payload(message: str, **extra: Any) -> dict[str, Any]:
    payload = {"message": message}
    payload.update(extra)
    return payload
