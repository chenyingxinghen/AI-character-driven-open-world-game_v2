"""
Causal digest rendering.

``CausalityService`` owns the *write* side of structured causal state: beliefs form when an
NPC hears a claim, confidence is shaken when the claim is contradicted, incidents open, help
debts accrue. This module owns the *read* side — turning that state into a compact prompt
block so the character who holds a belief can actually speak from it.

The digest never invents world truth; it only reports what structured state already says a
character believes, owes, or is entangled in.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple


@dataclass(frozen=True)
class CausalDigestPolicy:
    beliefs_key: str = "beliefs"
    help_debts_key: str = "help_debts"
    incidents_key: str = "incidents"
    belief_character_id_key: str = "character_id"
    belief_content_key: str = "content"
    belief_confidence_key: str = "confidence"
    belief_status_key: str = "status"
    belief_doubted_status: str = "doubted"
    debt_character_id_key: str = "character_id"
    debt_character_name_key: str = "character_name"
    debt_status_key: str = "status"
    debt_reason_key: str = "reason"
    debt_pending_status: str = "pending"
    debt_recalled_status: str = "recalled"
    incident_status_key: str = "status"
    incident_active_status: str = "active"
    incident_involved_character_ids_key: str = "involved_character_ids"
    incident_title_key: str = "title"
    incident_description_key: str = "description"

    character_digest_header: str = "【当前认知与牵连】"
    session_digest_header: str = "【未决事端】"
    beliefs_header: str = "你目前相信（这是你的主观认知，可能是错的）："
    debts_header: str = "你欠玩家的人情："
    incidents_header: str = "与你有关、尚无定论的事端："
    belief_line_template: str = "- （{band}）{content}{doubt_suffix}"
    debt_line_template: str = "- {reason}（{status_text}）"
    incident_line_template: str = "- {title}：{description}"
    doubted_suffix: str = "——但这个说法已被当面否认，你开始动摇"
    steady_suffix: str = ""
    debt_pending_status_text: str = "你还没有回报"
    debt_recalled_status_text: str = "你已提起过，但仍未了结"
    debt_unknown_status_text: str = "尚未了结"

    confidence_bands: Tuple[Tuple[float, str], ...] = (
        (0.8, "几乎确信"),
        (0.6, "比较相信"),
        (0.4, "半信半疑"),
        (0.0, "只是听说，并不确定"),
    )
    fallback_band: str = "只是听说，并不确定"
    default_belief_confidence: float = 0.5
    min_belief_confidence: float = 0.05
    belief_limit: int = 4
    debt_limit: int = 3
    incident_limit: int = 3
    session_incident_limit: int = 3
    empty_digest_text: str = ""

    def confidence_band(self, confidence: float) -> str:
        for threshold, label in self.confidence_bands:
            if confidence >= threshold:
                return label
        return self.fallback_band

    def debt_status_text(self, status: Optional[str]) -> str:
        if status == self.debt_pending_status:
            return self.debt_pending_status_text
        if status == self.debt_recalled_status:
            return self.debt_recalled_status_text
        return self.debt_unknown_status_text

    def render_belief(self, content: str, confidence: float, doubted: bool) -> str:
        return self.belief_line_template.format(
            band=self.confidence_band(confidence),
            content=content,
            doubt_suffix=self.doubted_suffix if doubted else self.steady_suffix,
        )

    def render_debt(self, reason: str, status: Optional[str]) -> str:
        return self.debt_line_template.format(
            reason=reason,
            status_text=self.debt_status_text(status),
        )

    def render_incident(self, title: str, description: str) -> str:
        return self.incident_line_template.format(title=title, description=description)


class CausalDigestService:
    """Render structured causal state into compact prompt blocks."""

    def __init__(self, policy: Optional[CausalDigestPolicy] = None):
        self.policy = policy or CausalDigestPolicy()

    def character_digest(self, state: Optional[Dict[str, Any]], character_id: str) -> str:
        """What this character believes, owes, and is entangled in — as prompt text."""
        if not isinstance(state, dict) or not character_id:
            return self.policy.empty_digest_text

        sections: List[str] = []
        belief_lines = self._belief_lines(state, character_id)
        if belief_lines:
            sections.append(self.policy.beliefs_header)
            sections.extend(belief_lines)

        debt_lines = self._debt_lines(state, character_id)
        if debt_lines:
            sections.append(self.policy.debts_header)
            sections.extend(debt_lines)

        incident_lines = self._incident_lines(state, character_id)
        if incident_lines:
            sections.append(self.policy.incidents_header)
            sections.extend(incident_lines)

        if not sections:
            return self.policy.empty_digest_text
        return "\n".join([self.policy.character_digest_header, *sections])

    def session_digest(self, state: Optional[Dict[str, Any]]) -> str:
        """Session-wide open incidents, for the narrator's context."""
        if not isinstance(state, dict):
            return self.policy.empty_digest_text

        lines: List[str] = []
        for incident in self._active_incidents(state):
            line = self._incident_line(incident)
            if line:
                lines.append(line)
            if len(lines) >= self.policy.session_incident_limit:
                break

        if not lines:
            return self.policy.empty_digest_text
        return "\n".join([self.policy.session_digest_header, *lines])

    def _belief_lines(self, state: Dict[str, Any], character_id: str) -> List[str]:
        held = [
            belief
            for belief in self._entries(state, self.policy.beliefs_key)
            if belief.get(self.policy.belief_character_id_key) == character_id
        ]
        # Strongest convictions first: those are what a character actually leads with.
        held.sort(key=self._belief_confidence, reverse=True)

        lines: List[str] = []
        for belief in held:
            content = str(belief.get(self.policy.belief_content_key) or "").strip()
            if not content:
                continue
            confidence = self._belief_confidence(belief)
            if confidence < self.policy.min_belief_confidence:
                continue
            doubted = belief.get(self.policy.belief_status_key) == self.policy.belief_doubted_status
            lines.append(self.policy.render_belief(content, confidence, doubted))
            if len(lines) >= self.policy.belief_limit:
                break
        return lines

    def _debt_lines(self, state: Dict[str, Any], character_id: str) -> List[str]:
        open_statuses = {self.policy.debt_pending_status, self.policy.debt_recalled_status}
        lines: List[str] = []
        for debt in self._entries(state, self.policy.help_debts_key):
            if debt.get(self.policy.debt_character_id_key) != character_id:
                continue
            status = debt.get(self.policy.debt_status_key)
            if status not in open_statuses:
                continue
            reason = str(debt.get(self.policy.debt_reason_key) or "").strip()
            if not reason:
                continue
            lines.append(self.policy.render_debt(reason, status))
            if len(lines) >= self.policy.debt_limit:
                break
        return lines

    def _incident_lines(self, state: Dict[str, Any], character_id: str) -> List[str]:
        lines: List[str] = []
        for incident in self._active_incidents(state):
            involved = incident.get(self.policy.incident_involved_character_ids_key) or []
            if not isinstance(involved, list) or character_id not in involved:
                continue
            line = self._incident_line(incident)
            if line:
                lines.append(line)
            if len(lines) >= self.policy.incident_limit:
                break
        return lines

    def _incident_line(self, incident: Dict[str, Any]) -> str:
        title = str(incident.get(self.policy.incident_title_key) or "").strip()
        description = str(incident.get(self.policy.incident_description_key) or "").strip()
        if not title and not description:
            return ""
        return self.policy.render_incident(title, description)

    def _active_incidents(self, state: Dict[str, Any]) -> List[Dict[str, Any]]:
        return [
            incident
            for incident in self._entries(state, self.policy.incidents_key)
            if incident.get(self.policy.incident_status_key, self.policy.incident_active_status)
            == self.policy.incident_active_status
        ]

    def _belief_confidence(self, belief: Dict[str, Any]) -> float:
        raw = belief.get(self.policy.belief_confidence_key)
        if raw is None:
            return self.policy.default_belief_confidence
        try:
            return float(raw)
        except (TypeError, ValueError):
            return self.policy.default_belief_confidence

    @staticmethod
    def _entries(state: Dict[str, Any], key: str) -> List[Dict[str, Any]]:
        return [item for item in (state.get(key) or []) if isinstance(item, dict)]
