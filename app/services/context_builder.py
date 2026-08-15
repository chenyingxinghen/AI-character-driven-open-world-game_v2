from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional

from app.services.causal_digest import CausalDigestService
from app.services.causality import CausalityService
from app.services.database import DatabaseService
from app.services.reaction_renderer import ReactionRenderer


@dataclass
class SessionContextSnapshot:
    signature: tuple[str | None, int]
    text: str


ContextEventRenderer = Callable[[Any], str]
ContextDialogueExtractor = Callable[[Any, str], Optional[str]]
PlayableActionExtractor = Callable[[Any], List[Dict[str, Any]]]


@dataclass(frozen=True)
class ContextBuilderPolicy:
    player_action_event_type: str = "player_action"
    npc_action_event_type: str = "npc_action"
    world_event_type: str = "world_event"
    session_summary_header: str = "【会话长期摘要】"
    latest_recap_header: str = "【最近前情提要】"
    recent_events_header: str = "【最近事件与对话】"
    recent_playable_actions_header: str = "【最近可选行动】"
    agent_current_input_header: str = "【当前玩家输入】"
    recent_dialogue_header: str = "【最近相关对话】"
    player_current_speech_header: str = "【玩家当前发言】"
    session_summary_template: str = "{header}\n{summary}"
    latest_recap_template: str = "{header}\n{title}: {summary}"
    player_event_template: str = "- 玩家：{description}"
    npc_event_template: str = "- 旁白/主持：{description}"
    world_event_template: str = "- 世界变化：{description}"
    player_dialogue_template: str = "- 玩家：{description}"
    npc_dialogue_template: str = "- 对方：{description}"
    playable_option_template: str = "{index}. {text}"
    game_action_result_key: str = "game_action_result"
    followup_actions_key: str = "followup_actions"
    causal_digest_enabled: bool = True
    session_causal_digest_enabled: bool = True
    default_agent_recent_event_limit: int = 8
    default_dialogue_recent_event_limit: int = 12
    latest_recap_limit: int = 1
    rendered_recent_event_limit: int = 8
    character_dialogue_limit: int = 6
    playable_action_limit: int = 4

    def render_template(self, template: str, **values: Any) -> str:
        try:
            return template.format(**values)
        except KeyError:
            return ""

    def render_playable_option(self, index: int, text: str) -> str:
        try:
            return self.playable_option_template.format(index=index, text=text)
        except KeyError:
            return f"{index}. {text}"


class ContextBuilderService:
    """Build compact, cacheable context blocks for agent and character turns."""

    def __init__(
        self,
        db: Optional[DatabaseService] = None,
        event_renderers: Optional[Dict[str, ContextEventRenderer]] = None,
        dialogue_extractors: Optional[Dict[str, ContextDialogueExtractor]] = None,
        playable_action_extractors: Optional[Dict[str, PlayableActionExtractor]] = None,
        reaction_renderer: Optional[ReactionRenderer] = None,
        causality_service: Optional[CausalityService] = None,
        causal_digest_service: Optional[CausalDigestService] = None,
        policy: Optional[ContextBuilderPolicy] = None,
    ):
        self.db = db or DatabaseService.get_instance()
        self.policy = policy or ContextBuilderPolicy()
        self.causality_service = causality_service or CausalityService()
        self.causal_digest_service = causal_digest_service or CausalDigestService()
        self._session_cache: Dict[str, SessionContextSnapshot] = {}
        self.event_renderers: Dict[str, ContextEventRenderer] = self._default_event_renderers()
        if event_renderers:
            self.event_renderers.update(event_renderers)
        self.dialogue_extractors: Dict[str, ContextDialogueExtractor] = self._default_dialogue_extractors()
        if dialogue_extractors:
            self.dialogue_extractors.update(dialogue_extractors)
        self.playable_action_extractors: Dict[str, PlayableActionExtractor] = (
            self._default_playable_action_extractors()
        )
        if playable_action_extractors:
            self.playable_action_extractors.update(playable_action_extractors)
        self.reaction_renderer = reaction_renderer or ReactionRenderer()

    def register_event_renderer(self, event_type: str, renderer: ContextEventRenderer) -> None:
        self.event_renderers[event_type] = renderer

    def register_dialogue_extractor(self, event_type: str, extractor: ContextDialogueExtractor) -> None:
        self.dialogue_extractors[event_type] = extractor

    def register_playable_action_extractor(self, event_type: str, extractor: PlayableActionExtractor) -> None:
        self.playable_action_extractors[event_type] = extractor

    def _default_event_renderers(self) -> Dict[str, ContextEventRenderer]:
        return {
            self.policy.player_action_event_type: lambda event: self.policy.render_template(
                self.policy.player_event_template,
                description=event.description,
            ),
            self.policy.npc_action_event_type: lambda event: self.policy.render_template(
                self.policy.npc_event_template,
                description=event.description,
            ),
            self.policy.world_event_type: lambda event: self.policy.render_template(
                self.policy.world_event_template,
                description=event.description,
            ),
        }

    def _default_dialogue_extractors(self) -> Dict[str, ContextDialogueExtractor]:
        return {
            self.policy.player_action_event_type: self._extract_player_dialogue,
            self.policy.npc_action_event_type: self._extract_npc_dialogue,
        }

    def _default_playable_action_extractors(self) -> Dict[str, PlayableActionExtractor]:
        return {
            self.policy.npc_action_event_type: self._extract_game_action_followups,
            self.policy.world_event_type: self._extract_game_action_followups,
        }

    def build_agent_context(
        self,
        session_id: str,
        current_input: str,
        recent_event_limit: Optional[int] = None,
    ) -> str:
        resolved_event_limit = (
            self.policy.default_agent_recent_event_limit
            if recent_event_limit is None
            else recent_event_limit
        )
        events = self.db.get_session_events(session_id, limit=resolved_event_limit)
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
                self._session_causal_digest(session_id),
                f"{self.policy.agent_current_input_header}\n{current_input.strip()}",
            ] if part
        )

    def build_dialogue_context(
        self,
        session_id: str,
        character_id: str,
        player_input: str,
        recent_event_limit: Optional[int] = None,
    ) -> Dict[str, Any]:
        resolved_event_limit = (
            self.policy.default_dialogue_recent_event_limit
            if recent_event_limit is None
            else recent_event_limit
        )
        events = list(reversed(self.db.get_session_events(session_id, limit=resolved_event_limit)))
        recent_dialogue = self._extract_character_dialogue(events, character_id)
        session_summary = self._get_session_summary_text(session_id)
        latest_recap = self._get_latest_recap_text(session_id)
        causal_digest = self._character_causal_digest(session_id, character_id)
        # The digest is deliberately kept out of ``dialogue_context_text``: that text seeds
        # memory retrieval, and restating current beliefs there would skew the memory query.
        dialogue_context_text = "\n".join(
            part for part in [
                session_summary,
                latest_recap,
                f"{self.policy.recent_dialogue_header}\n" + "\n".join(recent_dialogue) if recent_dialogue else "",
                f"{self.policy.player_current_speech_header}\n{player_input.strip()}",
            ] if part
        )

        return {
            "recent_dialogue": recent_dialogue,
            "session_summary": session_summary,
            "latest_recap": latest_recap,
            "causal_digest": causal_digest,
            "dialogue_context_text": dialogue_context_text,
        }

    def _character_causal_digest(self, session_id: str, character_id: str) -> str:
        """What this character believes/owes, so the speaker can act on structured truth."""
        if not self.policy.causal_digest_enabled:
            return ""
        return self.causal_digest_service.character_digest(
            self._load_causal_state(session_id),
            character_id,
        )

    def _session_causal_digest(self, session_id: str) -> str:
        if not self.policy.session_causal_digest_enabled:
            return ""
        return self.causal_digest_service.session_digest(self._load_causal_state(session_id))

    def _load_causal_state(self, session_id: str) -> Dict[str, Any]:
        try:
            return self.causality_service.load_state(self.db, session_id)
        except Exception:  # pragma: no cover - context must never break a turn
            return {}

    def _compose_session_brief(self, session_id: str, events: List[Any]) -> str:
        ordered_events = list(reversed(events))
        recent_lines = self._render_recent_events(ordered_events)
        playable_options = self._render_recent_playable_options(events)
        parts = [
            self._get_session_summary_text(session_id),
            self._get_latest_recap_text(session_id),
            f"{self.policy.recent_events_header}\n" + "\n".join(recent_lines) if recent_lines else "",
            f"{self.policy.recent_playable_actions_header}\n" + "\n".join(playable_options) if playable_options else "",
        ]
        return "\n".join(part for part in parts if part)

    def _get_session_summary_text(self, session_id: str) -> str:
        summary = self.db.get_session_summary(session_id)
        if not summary or not summary.narrative_summary:
            return ""
        return self.policy.render_template(
            self.policy.session_summary_template,
            header=self.policy.session_summary_header,
            summary=summary.narrative_summary.strip(),
        )

    def _get_latest_recap_text(self, session_id: str) -> str:
        recaps = self.db.get_session_recaps(session_id, limit=self.policy.latest_recap_limit)
        if not recaps:
            return ""
        recap = recaps[0]
        return self.policy.render_template(
            self.policy.latest_recap_template,
            header=self.policy.latest_recap_header,
            title=recap.title,
            summary=recap.summary.strip(),
        )

    def _render_recent_events(self, events: List[Any]) -> List[str]:
        lines: List[str] = []
        for event in events:
            renderer = self.event_renderers.get(event.event_type)
            if not renderer:
                continue
            text = renderer(event)
            if text:
                lines.append(text)
        return self._retain_tail(lines, self.policy.rendered_recent_event_limit)

    def _extract_character_dialogue(self, events: List[Any], character_id: str) -> List[str]:
        dialogue_lines: List[str] = []
        for event in events:
            extractor = self.dialogue_extractors.get(event.event_type)
            if not extractor:
                continue
            text = extractor(event, character_id)
            if text:
                dialogue_lines.append(text)

        return self._retain_tail(dialogue_lines, self.policy.character_dialogue_limit)

    def _render_recent_playable_options(self, events: List[Any]) -> List[str]:
        for event in events:
            extractor = self.playable_action_extractors.get(event.event_type)
            if not extractor:
                continue
            followup_actions = extractor(event)
            if not followup_actions:
                continue

            options: List[str] = []
            for action in followup_actions[: self.policy.playable_action_limit]:
                if not isinstance(action, dict):
                    continue
                text = self.reaction_renderer.followup_text(action)
                if text:
                    options.append(self.policy.render_playable_option(len(options) + 1, text))
            if options:
                return options
        return []

    def _extract_player_dialogue(self, event: Any, _character_id: str) -> Optional[str]:
        return self.policy.render_template(
            self.policy.player_dialogue_template,
            description=event.description,
        )

    def _extract_npc_dialogue(self, event: Any, character_id: str) -> Optional[str]:
        normalized_character_id = (character_id or "").strip().lower()
        involved = [item.lower() for item in (event.involved_character_ids or [])]
        description = event.description or ""
        if normalized_character_id in involved or normalized_character_id in description.lower():
            return self.policy.render_template(
                self.policy.npc_dialogue_template,
                description=description,
            )
        return None

    def _extract_game_action_followups(self, event: Any) -> List[Dict[str, Any]]:
        story_data = getattr(event, "story_data", None) or {}
        action_result = story_data.get(self.policy.game_action_result_key) or {}
        return list(action_result.get(self.policy.followup_actions_key) or [])

    def _event_signature(self, events: List[Any]) -> tuple[str | None, int]:
        if not events:
            return (None, 0)
        return (str(events[0].id), len(events))

    @staticmethod
    def _retain_tail(lines: List[str], limit: int) -> List[str]:
        if limit <= 0:
            return []
        return lines[-limit:]


_context_builder: Optional[ContextBuilderService] = None


def get_context_builder_service() -> ContextBuilderService:
    global _context_builder
    if _context_builder is None:
        _context_builder = ContextBuilderService()
    return _context_builder
