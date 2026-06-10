from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional


@dataclass
class RenderedReaction:
    """Player-visible reaction synthesized from structured tool results."""

    response: str
    fragments: List[str]
    observations: List[Dict[str, Any]]
    spawned_events: List[Dict[str, Any]]
    followup_actions: List[Dict[str, Any]]


class ReactionRenderer:
    """Pure rendering layer: no persistence, no world mutation."""

    def render(
        self,
        agent_result: Any,
        game_action_result: Optional[Any] = None,
        mode_update: Any = None,
    ) -> RenderedReaction:
        action_data = self._as_dict(game_action_result)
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
            fragments.append("【可选行动】\n" + "\n".join(option_lines))

        response = "\n\n".join(fragment for fragment in fragments if fragment) if fragments else "..."
        return RenderedReaction(
            response=response,
            fragments=fragments,
            observations=list(action_data.get("observations") or []),
            spawned_events=list(action_data.get("spawned_events") or []),
            followup_actions=list(action_data.get("followup_actions") or []),
        )

    def _as_dict(self, value: Optional[Any]) -> Dict[str, Any]:
        if value is None:
            return {}
        if isinstance(value, dict):
            return value
        if hasattr(value, "model_dump"):
            return value.model_dump()
        if hasattr(value, "dict"):
            return value.dict()
        return {}

    def _format_followup_options(self, followup_actions: List[Dict[str, Any]]) -> List[str]:
        options: List[str] = []
        for action in followup_actions[:4]:
            text = self.followup_text(action)
            if text:
                options.append(f"{len(options) + 1}. {text}")
        return options

    def followup_text(self, action: Dict[str, Any]) -> str:
        if action.get("text"):
            return str(action["text"]).strip()

        action_type = action.get("type")
        reason = action.get("reason")
        if action_type == "continue_sub_action":
            text = action.get("text")
            if text:
                return str(text).strip()
        if action_type == "suggest_observation":
            return "观察周围，确认这里的出口、角色和异常迹象"
        if action_type == "suggest_dialogue":
            target = action.get("target_character_name") or action.get("target_character_id") or "附近角色"
            return f"与{target}交谈，获取更多线索"
        if action_type == "suggest_movement":
            target = action.get("target_location_name") or action.get("target_location_id")
            if target:
                return f"前往{target}"
        if action_type == "suggest_guidance":
            return "查看当前剧情指引"
        if action_type == "suggest_status":
            target = action.get("target_character_name") or action.get("target_character_id")
            if target:
                return f"查看{target}的状态"
        if action_type == "suggest_relationship":
            target = action.get("target_character_name") or action.get("target_character_id")
            if target:
                return f"查看{target}的关系"
        if reason == "unknown_location":
            return "观察周围，确认可前往的地点"
        return ""
