from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from app.services.database import DatabaseService


@dataclass
class SessionContextSnapshot:
    signature: tuple[str | None, int]
    text: str


class ContextBuilderService:
    """Build compact, cacheable context blocks for agent and character turns."""

    def __init__(self, db: Optional[DatabaseService] = None):
        self.db = db or DatabaseService.get_instance()
        self._session_cache: Dict[str, SessionContextSnapshot] = {}

    def build_agent_context(
        self,
        session_id: str,
        current_input: str,
        recent_event_limit: int = 8,
    ) -> str:
        events = self.db.get_session_events(session_id, limit=recent_event_limit)
        signature = self._event_signature(events)
        cached = self._session_cache.get(session_id)
        if cached and cached.signature == signature:
            base_text = cached.text
        else:
            base_text = self._compose_session_brief(session_id, events)
            self._session_cache[session_id] = SessionContextSnapshot(signature=signature, text=base_text)

        return "\n".join(
            part for part in [
                base_text,
                f"【当前玩家输入】\n{current_input.strip()}",
            ] if part
        )

    def build_dialogue_context(
        self,
        session_id: str,
        character_id: str,
        player_input: str,
        recent_event_limit: int = 12,
    ) -> Dict[str, Any]:
        events = list(reversed(self.db.get_session_events(session_id, limit=recent_event_limit)))
        recent_dialogue = self._extract_character_dialogue(events, character_id)
        session_summary = self._get_session_summary_text(session_id)
        latest_recap = self._get_latest_recap_text(session_id)
        dialogue_context_text = "\n".join(
            part for part in [
                session_summary,
                latest_recap,
                "【最近相关对话】\n" + "\n".join(recent_dialogue) if recent_dialogue else "",
                f"【玩家当前发言】\n{player_input.strip()}",
            ] if part
        )

        return {
            "recent_dialogue": recent_dialogue,
            "session_summary": session_summary,
            "latest_recap": latest_recap,
            "dialogue_context_text": dialogue_context_text,
        }

    def _compose_session_brief(self, session_id: str, events: List[Any]) -> str:
        ordered_events = list(reversed(events))
        recent_lines = self._render_recent_events(ordered_events)
        playable_options = self._render_recent_playable_options(events)
        parts = [
            self._get_session_summary_text(session_id),
            self._get_latest_recap_text(session_id),
            "【最近事件与对话】\n" + "\n".join(recent_lines) if recent_lines else "",
            "【最近可选行动】\n" + "\n".join(playable_options) if playable_options else "",
        ]
        return "\n".join(part for part in parts if part)

    def _get_session_summary_text(self, session_id: str) -> str:
        summary = self.db.get_session_summary(session_id)
        if not summary or not summary.narrative_summary:
            return ""
        return f"【会话长期摘要】\n{summary.narrative_summary.strip()}"

    def _get_latest_recap_text(self, session_id: str) -> str:
        recaps = self.db.get_session_recaps(session_id, limit=1)
        if not recaps:
            return ""
        recap = recaps[0]
        return f"【最近前情提要】\n{recap.title}: {recap.summary.strip()}"

    def _render_recent_events(self, events: List[Any]) -> List[str]:
        lines: List[str] = []
        for event in events:
            if event.event_type == "player_action":
                lines.append(f"- 玩家：{event.description}")
            elif event.event_type == "npc_action":
                lines.append(f"- 旁白/主持：{event.description}")
            elif event.event_type == "world_event":
                lines.append(f"- 世界变化：{event.description}")
        return lines[-8:]

    def _extract_character_dialogue(self, events: List[Any], character_id: str) -> List[str]:
        normalized_character_id = (character_id or "").strip().lower()
        dialogue_lines: List[str] = []
        for event in events:
            involved = [item.lower() for item in (event.involved_character_ids or [])]
            if event.event_type == "player_action":
                dialogue_lines.append(f"- 玩家：{event.description}")
                continue
            if event.event_type != "npc_action":
                continue

            description = event.description or ""
            if normalized_character_id in involved or normalized_character_id in description.lower():
                dialogue_lines.append(f"- 对方：{description}")

        return dialogue_lines[-6:]

    def _render_recent_playable_options(self, events: List[Any]) -> List[str]:
        for event in events:
            if event.event_type not in {"npc_action", "world_event"}:
                continue
            story_data = getattr(event, "story_data", None) or {}
            action_result = story_data.get("game_action_result") or {}
            followup_actions = action_result.get("followup_actions") or []
            if not followup_actions:
                continue

            from app.services.reaction_renderer import ReactionRenderer

            renderer = ReactionRenderer()
            options: List[str] = []
            for action in followup_actions[:4]:
                if not isinstance(action, dict):
                    continue
                text = renderer.followup_text(action)
                if text:
                    options.append(f"{len(options) + 1}. {text}")
            if options:
                return options
        return []

    def _event_signature(self, events: List[Any]) -> tuple[str | None, int]:
        if not events:
            return (None, 0)
        return (str(events[0].id), len(events))


_context_builder: Optional[ContextBuilderService] = None


def get_context_builder_service() -> ContextBuilderService:
    global _context_builder
    if _context_builder is None:
        _context_builder = ContextBuilderService()
    return _context_builder
