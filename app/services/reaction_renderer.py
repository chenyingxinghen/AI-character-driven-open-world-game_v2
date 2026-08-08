from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional

from app.core.followup_actions import (
    CONTINUE_SUB_ACTION,
    SUGGEST_DIALOGUE,
    SUGGEST_GUIDANCE,
    SUGGEST_MOVEMENT,
    SUGGEST_OBSERVATION,
    SUGGEST_RELATIONSHIP,
    SUGGEST_STATUS,
)
from app.core.serialization import dump_mapping


@dataclass
class RenderedReaction:
    """Player-visible reaction synthesized from structured tool results."""

    response: str
    fragments: List[str]
    observations: List[Dict[str, Any]]
    spawned_events: List[Dict[str, Any]]
    followup_actions: List[Dict[str, Any]]


FollowupFormatter = Callable[[Dict[str, Any]], str]


@dataclass(frozen=True)
class ReactionRenderPolicy:
    followup_option_limit: int = 4
    followup_header: str = "【可选行动】"
    empty_response_text: str = "..."
    option_template: str = "{index}. {text}"
    unknown_location_reason_text: str = "观察周围，确认可前往的地点"
    observation_action_text: str = "观察周围，确认这里的出口、角色和异常迹象"
    dialogue_default_target: str = "附近角色"
    dialogue_action_template: str = "与{target}交谈，获取更多线索"
    movement_action_template: str = "前往{target}"
    guidance_action_text: str = "查看当前剧情指引"
    status_action_template: str = "查看{target}的状态"
    relationship_action_template: str = "查看{target}的关系"

    def render_option(self, index: int, text: str) -> str:
        try:
            return self.option_template.format(index=index, text=text)
        except KeyError:
            return f"{index}. {text}"

    def render_followup_template(self, template: str, **values: Any) -> str:
        try:
            return template.format(**values)
        except KeyError:
            return ""


class ReactionRenderer:
    """Pure rendering layer: no persistence, no world mutation."""

    def __init__(
        self,
        action_formatters: Optional[Dict[str, FollowupFormatter]] = None,
        reason_formatters: Optional[Dict[str, FollowupFormatter]] = None,
        render_policy: Optional[ReactionRenderPolicy] = None,
    ):
        self.render_policy = render_policy or ReactionRenderPolicy()
        self.action_formatters: Dict[str, FollowupFormatter] = self._default_action_formatters()
        if action_formatters:
            self.action_formatters.update(action_formatters)

        self.reason_formatters: Dict[str, FollowupFormatter] = self._default_reason_formatters()
        if reason_formatters:
            self.reason_formatters.update(reason_formatters)

    def register_action_formatter(self, action_type: str, formatter: FollowupFormatter) -> None:
        self.action_formatters[action_type] = formatter

    def register_reason_formatter(self, reason: str, formatter: FollowupFormatter) -> None:
        self.reason_formatters[reason] = formatter

    def _default_action_formatters(self) -> Dict[str, FollowupFormatter]:
        return {
            CONTINUE_SUB_ACTION: self._format_continue_sub_action,
            SUGGEST_OBSERVATION: self._format_observation_action,
            SUGGEST_DIALOGUE: self._format_dialogue_action,
            SUGGEST_MOVEMENT: self._format_movement_action,
            SUGGEST_GUIDANCE: self._format_guidance_action,
            SUGGEST_STATUS: self._format_status_action,
            SUGGEST_RELATIONSHIP: self._format_relationship_action,
        }

    def _default_reason_formatters(self) -> Dict[str, FollowupFormatter]:
        return {
            "unknown_location": lambda _action: self.render_policy.unknown_location_reason_text,
        }

    def render(
        self,
        agent_result: Any,
        game_action_result: Optional[Any] = None,
        mode_update: Any = None,
    ) -> RenderedReaction:
        action_data = dump_mapping(game_action_result)
        fragments: List[str] = []

        action_fragment = action_data.get("response_fragment") or action_data.get("response")
        if action_fragment:
            fragments.append(str(action_fragment).strip())
        elif getattr(agent_result, "response", ""):
            fragments.append(str(agent_result.response).strip())

        suffix = getattr(mode_update, "response_suffix", "") if mode_update else ""
        if suffix:
            fragments.append(str(suffix).strip())

        option_lines = self._format_followup_options(action_data.get("followup_actions") or [])
        if option_lines:
            option_text = "\n".join(option_lines)
            if self.render_policy.followup_header:
                option_text = f"{self.render_policy.followup_header}\n{option_text}"
            fragments.append(option_text)

        response = (
            "\n\n".join(fragment for fragment in fragments if fragment)
            if fragments
            else self.render_policy.empty_response_text
        )
        return RenderedReaction(
            response=response,
            fragments=fragments,
            observations=list(action_data.get("observations") or []),
            spawned_events=list(action_data.get("spawned_events") or []),
            followup_actions=list(action_data.get("followup_actions") or []),
        )

    def _format_followup_options(self, followup_actions: List[Dict[str, Any]]) -> List[str]:
        options: List[str] = []
        limit = max(0, self.render_policy.followup_option_limit)
        for action in followup_actions[:limit]:
            text = self.followup_text(action)
            if text:
                options.append(self.render_policy.render_option(len(options) + 1, text))
        return options

    def followup_text(self, action: Dict[str, Any]) -> str:
        if action.get("text"):
            return str(action["text"]).strip()

        action_type = action.get("type")
        reason = action.get("reason")

        formatter = self.action_formatters.get(action_type)
        if formatter:
            text = formatter(action)
            if text:
                return text

        reason_formatter = self.reason_formatters.get(reason)
        if reason_formatter:
            text = reason_formatter(action)
            if text:
                return text

        return ""

    def _format_continue_sub_action(self, action: Dict[str, Any]) -> str:
        text = action.get("text")
        return str(text).strip() if text else ""

    def _format_observation_action(self, _action: Dict[str, Any]) -> str:
        return self.render_policy.observation_action_text

    def _format_dialogue_action(self, action: Dict[str, Any]) -> str:
        target = (
            action.get("target_character_name")
            or action.get("target_character_id")
            or self.render_policy.dialogue_default_target
        )
        return self.render_policy.render_followup_template(
            self.render_policy.dialogue_action_template,
            target=target,
        )

    def _format_movement_action(self, action: Dict[str, Any]) -> str:
        target = action.get("target_location_name") or action.get("target_location_id")
        if not target:
            return ""
        return self.render_policy.render_followup_template(
            self.render_policy.movement_action_template,
            target=target,
        )

    def _format_guidance_action(self, _action: Dict[str, Any]) -> str:
        return self.render_policy.guidance_action_text

    def _format_status_action(self, action: Dict[str, Any]) -> str:
        target = action.get("target_character_name") or action.get("target_character_id")
        if not target:
            return ""
        return self.render_policy.render_followup_template(
            self.render_policy.status_action_template,
            target=target,
        )

    def _format_relationship_action(self, action: Dict[str, Any]) -> str:
        target = action.get("target_character_name") or action.get("target_character_id")
        if not target:
            return ""
        return self.render_policy.render_followup_template(
            self.render_policy.relationship_action_template,
            target=target,
        )
