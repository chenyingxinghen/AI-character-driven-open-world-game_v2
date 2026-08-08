from __future__ import annotations

import re
from copy import deepcopy
from dataclasses import dataclass, field as dataclass_field
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from app.core.runtime_config import RuntimeConfig
from app.core.serialization import dump_mapping
from app.services.causality import CAUSAL_STATE_KEY, CausalityService


class WorldTurnUpdate(BaseModel):
    """Visible and persistent consequences produced by one turn."""

    visible_fragments: List[str] = Field(default_factory=list)
    state_effects: List[Dict[str, Any]] = Field(default_factory=list)
    spawned_events: List[Dict[str, Any]] = Field(default_factory=list)


@dataclass(frozen=True)
class WorldTurnRuleConfig:
    help_recall_delay_turns: int
    mainline_ignore_threshold: int
    mainline_action_cooldown_turns: int
    default_player_id: str = dataclass_field(default_factory=RuntimeConfig.get_default_user_id)
    mainline_auto_action_modes: tuple[str, ...] = ("guided_free", "script")
    dialogue_completion_conditions: tuple[str, ...] = ("talk_to_npc", "talk_to_character")
    observation_completion_conditions: tuple[str, ...] = ("observe_location", "look_around")
    movement_completion_condition_prefixes: tuple[str, ...] = ("visit_",)
    quest_completion_conditions: tuple[str, ...] = ("receive_quest", "accept_quest")
    quest_alignment_keywords: tuple[str, ...] = (
        "任务", "任務", "委托", "委託", "接受", "接下", "答应", "答應", "承接", "领取", "領取",
        "quest", "mission", "errand", "accept", "take on", "agree",
    )
    denial_pattern: Optional[str] = None
    question_pattern: Optional[str] = None
    accusation_pattern: Optional[str] = None
    negative_interaction_pattern: Optional[str] = None
    positive_interaction_pattern: Optional[str] = None
    help_pattern: Optional[str] = None
    help_with_target_pattern: Optional[str] = None

    @classmethod
    def from_runtime(cls) -> "WorldTurnRuleConfig":
        return cls(
            help_recall_delay_turns=RuntimeConfig.get_world_turn_help_recall_delay_turns(),
            mainline_ignore_threshold=RuntimeConfig.get_world_turn_mainline_ignore_threshold(),
            mainline_action_cooldown_turns=RuntimeConfig.get_world_turn_mainline_action_cooldown_turns(),
            default_player_id=RuntimeConfig.get_default_user_id(),
        )


@dataclass(frozen=True)
class WorldTurnEffectPolicy:
    effect_type_key: str = "type"
    process_interaction_effect_type: str = "process_interaction"
    process_interaction_source_id_key: str = "source_id"
    process_interaction_target_id_key: str = "target_id"
    process_interaction_positive_key: str = "positive"
    process_interaction_intensity_key: str = "intensity"
    process_interaction_description_key: str = "description"
    store_memory_effect_type: str = "store_memory"
    store_memory_character_id_key: str = "character_id"
    store_memory_content_key: str = "content"
    store_memory_type_key: str = "memory_type"
    store_memory_importance_key: str = "importance"
    store_memory_emotional_intensity_key: str = "emotional_intensity"
    store_memory_related_character_ids_key: str = "related_character_ids"
    store_memory_location_id_key: str = "location_id"
    store_memory_tags_key: str = "tags"
    record_world_change_effect_type: str = "record_world_change"
    record_world_change_description_key: str = "description"
    record_world_change_source_key: str = "source"
    record_world_change_payload_key: str = "payload"
    save_character_state_effect_type: str = "save_character_state"
    save_character_state_character_id_key: str = "character_id"
    save_character_state_last_action_key: str = "last_action"
    spawned_event_type_key: str = "type"
    spawned_event_description_key: str = "description"
    contradiction_event_claim_id_key: str = "claim_id"
    contradiction_event_listener_id_key: str = "listener_id"
    contradiction_event_verifier_id_key: str = "verifier_id"
    recall_event_character_id_key: str = "character_id"
    offscreen_event_character_id_key: str = "character_id"
    offscreen_event_beat_title_key: str = "beat_title"
    dialogue_interaction_description_template: str = "与玩家交谈：{message}"
    claim_accusation_type: str = "accusation"
    claim_statement_type: str = "statement"
    claim_memory_type: str = "semantic"
    claim_memory_content_template: str = "玩家声称：{message}"
    claim_memory_tags: tuple[str, ...] = ("claim", "player")
    claim_accusation_memory_importance: float = 0.65
    claim_statement_memory_importance: float = 0.5
    claim_accusation_emotional_intensity: float = 0.55
    claim_statement_emotional_intensity: float = 0.35
    contradiction_description_template: str = (
        "{verifier_name}否认了玩家此前告诉{listener_name}的说法："
        "「{claim_content}」。{listener_name}对玩家的信任下降。"
    )
    contradiction_visible_prefix: str = "【因果后果】"
    contradiction_event_type: str = "claim_contradiction"
    contradiction_memory_type: str = "relationship"
    contradiction_memory_tags: tuple[str, ...] = ("claim", "contradiction", "trust")
    contradiction_world_change_source: str = "social_causality"
    contradiction_world_change_kind: str = "claim_contradiction"
    contradiction_interaction_intensity: float = 0.35
    contradiction_memory_importance: float = 0.8
    contradiction_emotional_intensity: float = 0.75
    world_change_payload_kind_key: str = "kind"
    contradiction_world_change_claim_key: str = "claim"
    help_memory_type: str = "emotional"
    help_memory_content_template: str = "玩家帮助了我：{input_text}"
    help_memory_tags: tuple[str, ...] = ("help", "debt", "player")
    help_memory_importance: float = 0.75
    help_memory_emotional_intensity: float = 0.7
    help_interaction_intensity: float = 0.2
    help_interaction_description_template: str = "玩家帮助了{character_name}：{input_text}"
    recall_description_template: str = "{character_name}主动提起你先前帮过他的事，补了一条线索：{clue}"
    recall_visible_prefix: str = "【主动行动】"
    recall_event_type: str = "npc_proactive_recall"
    recall_memory_type: str = "episodic"
    recall_memory_tags: tuple[str, ...] = ("proactive_recall", "help", "clue")
    recall_world_change_kind: str = "npc_proactive_recall"
    recall_world_change_fallback_source: str = "npc_agenda"
    recall_world_change_help_debt_key: str = "help_debt"
    recall_world_change_session_id_key: str = "session_id"
    recall_memory_importance: float = 0.8
    recall_memory_emotional_intensity: float = 0.65
    offscreen_event_text_template: str = (
        "{actor_name}没有继续等待，在{location_name}先行动起来，推进「{title}」：{description}"
    )
    offscreen_visible_prefix: str = "【离屏推进】"
    offscreen_event_type: str = "npc_agenda_action"
    offscreen_memory_type: str = "episodic"
    offscreen_memory_tags: tuple[str, ...] = ("agenda", "offscreen", "mainline")
    offscreen_world_change_kind: str = "npc_agenda_action"
    offscreen_world_change_fallback_source: str = "npc_agenda"
    offscreen_world_change_beat_title_key: str = "beat_title"
    offscreen_world_change_turn_index_key: str = "turn_index"
    offscreen_memory_importance: float = 0.65
    offscreen_memory_emotional_intensity: float = 0.45
    negative_dialogue_intensity: float = 0.18
    positive_dialogue_intensity: float = 0.12
    neutral_dialogue_intensity: float = 0.03
    belief_content_template: str = "关于{subject_name}：{message}"
    belief_accusation_confidence: float = 0.65
    belief_statement_confidence: float = 0.5
    belief_contradiction_confidence_delta: float = -0.4
    belief_contradicted_status: str = "doubted"
    belief_metadata_subject_key: str = "subject_character_id"
    belief_metadata_speaker_key: str = "speaker_id"
    belief_metadata_turn_key: str = "created_turn"
    incident_title_template: str = "关于{subject_name}的说法争议"
    incident_description_template: str = (
        "{listener_name}听玩家说过「{claim_content}」，但{verifier_name}当面否认。这件事还没有定论。"
    )
    incident_dedupe_key_template: str = "claim_contradiction:{claim_id}"
    incident_metadata_claim_id_key: str = "claim_id"
    incident_metadata_kind_key: str = "kind"
    incident_metadata_kind: str = "claim_contradiction"
    incident_metadata_turn_key: str = "created_turn"

    def belief_content(self, subject_name: str, message: str) -> str:
        return self.belief_content_template.format(subject_name=subject_name, message=message)

    def belief_confidence(self, claim_type: str) -> float:
        return (
            self.belief_accusation_confidence
            if claim_type == self.claim_accusation_type
            else self.belief_statement_confidence
        )

    def incident_title(self, subject_name: str) -> str:
        return self.incident_title_template.format(subject_name=subject_name)

    def incident_description(
        self,
        listener_name: str,
        verifier_name: str,
        claim_content: str,
    ) -> str:
        return self.incident_description_template.format(
            listener_name=listener_name,
            verifier_name=verifier_name,
            claim_content=claim_content,
        )

    def incident_dedupe_key(self, claim_id: Optional[str]) -> str:
        return self.incident_dedupe_key_template.format(claim_id=claim_id or "")

    def dialogue_interaction_description(self, message: str) -> str:
        return self.dialogue_interaction_description_template.format(message=message)

    def claim_type(self, is_accusation: bool) -> str:
        return self.claim_accusation_type if is_accusation else self.claim_statement_type

    def claim_memory_content(
        self,
        message: str,
        player_id: str,
        listener: Dict[str, str],
        subject: Dict[str, str],
        claim: Dict[str, Any],
    ) -> str:
        return self.claim_memory_content_template.format(
            message=message,
            player_id=player_id,
            listener_id=listener.get("id"),
            listener_name=listener.get("name") or listener.get("id"),
            subject_id=subject.get("id"),
            subject_name=subject.get("name") or subject.get("id"),
            claim_type=claim.get("claim_type"),
        )

    def claim_memory_tag_list(self, subject_id: str) -> List[str]:
        return [*self.claim_memory_tags, subject_id]

    def claim_memory_importance(self, claim_type: str) -> float:
        return (
            self.claim_accusation_memory_importance
            if claim_type == self.claim_accusation_type
            else self.claim_statement_memory_importance
        )

    def claim_memory_emotional_intensity(self, claim_type: str) -> float:
        return (
            self.claim_accusation_emotional_intensity
            if claim_type == self.claim_accusation_type
            else self.claim_statement_emotional_intensity
        )

    def contradiction_description(
        self,
        verifier_name: str,
        listener_name: str,
        claim_content: str,
    ) -> str:
        return self.contradiction_description_template.format(
            verifier_name=verifier_name,
            listener_name=listener_name,
            claim_content=claim_content,
        )

    def visible_text(self, prefix: str, description: str) -> str:
        return f"{prefix}{description}"

    def process_interaction_effect(
        self,
        source_id: Optional[str],
        target_id: Optional[str],
        positive: bool,
        intensity: float,
        description: str,
    ) -> Dict[str, Any]:
        return {
            self.effect_type_key: self.process_interaction_effect_type,
            self.process_interaction_source_id_key: source_id,
            self.process_interaction_target_id_key: target_id,
            self.process_interaction_positive_key: positive,
            self.process_interaction_intensity_key: intensity,
            self.process_interaction_description_key: description,
        }

    def store_memory_effect(
        self,
        character_id: Optional[str],
        content: str,
        memory_type: str,
        importance: float,
        emotional_intensity: float,
        tags: List[str],
        related_character_ids: Optional[List[str]] = None,
        location_id: Optional[str] = None,
        include_location_id: bool = False,
    ) -> Dict[str, Any]:
        effect = {
            self.effect_type_key: self.store_memory_effect_type,
            self.store_memory_character_id_key: character_id,
            self.store_memory_content_key: content,
            self.store_memory_type_key: memory_type,
            self.store_memory_importance_key: importance,
            self.store_memory_emotional_intensity_key: emotional_intensity,
            self.store_memory_tags_key: tags,
        }
        if related_character_ids is not None:
            effect[self.store_memory_related_character_ids_key] = related_character_ids
        if include_location_id or location_id is not None:
            effect[self.store_memory_location_id_key] = location_id
        return effect

    def record_world_change_effect(
        self,
        description: str,
        source: Optional[str],
        payload: Dict[str, Any],
    ) -> Dict[str, Any]:
        return {
            self.effect_type_key: self.record_world_change_effect_type,
            self.record_world_change_description_key: description,
            self.record_world_change_source_key: source,
            self.record_world_change_payload_key: payload,
        }

    def save_character_state_effect(self, character_id: Optional[str], last_action: str) -> Dict[str, Any]:
        return {
            self.effect_type_key: self.save_character_state_effect_type,
            self.save_character_state_character_id_key: character_id,
            self.save_character_state_last_action_key: last_action,
        }

    def contradiction_spawned_event(
        self,
        description: str,
        claim_id: Optional[str],
        listener_id: Optional[str],
        verifier_id: Optional[str],
    ) -> Dict[str, Any]:
        return {
            self.spawned_event_type_key: self.contradiction_event_type,
            self.spawned_event_description_key: description,
            self.contradiction_event_claim_id_key: claim_id,
            self.contradiction_event_listener_id_key: listener_id,
            self.contradiction_event_verifier_id_key: verifier_id,
        }

    def recall_spawned_event(self, description: str, character_id: Optional[str]) -> Dict[str, Any]:
        return {
            self.spawned_event_type_key: self.recall_event_type,
            self.spawned_event_description_key: description,
            self.recall_event_character_id_key: character_id,
        }

    def offscreen_spawned_event(
        self,
        description: str,
        character_id: Optional[str],
        beat_title: str,
    ) -> Dict[str, Any]:
        return {
            self.spawned_event_type_key: self.offscreen_event_type,
            self.spawned_event_description_key: description,
            self.offscreen_event_character_id_key: character_id,
            self.offscreen_event_beat_title_key: beat_title,
        }

    def help_memory_content(self, input_text: str, character_id: str, character_name: str) -> str:
        return self.help_memory_content_template.format(
            input_text=input_text,
            character_id=character_id,
            character_name=character_name,
        )

    def help_interaction_description(self, input_text: str, character_id: str, character_name: str) -> str:
        return self.help_interaction_description_template.format(
            input_text=input_text,
            character_id=character_id,
            character_name=character_name,
        )

    def recall_description(self, character_id: str, character_name: str, clue: str) -> str:
        return self.recall_description_template.format(
            character_id=character_id,
            character_name=character_name,
            clue=clue,
        )

    def offscreen_event_text(
        self,
        actor_id: str,
        actor_name: str,
        location_name: str,
        title: str,
        description: str,
    ) -> str:
        return self.offscreen_event_text_template.format(
            actor_id=actor_id,
            actor_name=actor_name,
            location_name=location_name,
            title=title,
            description=description,
        )


@dataclass(frozen=True)
class WorldTurnStatePolicy:
    claim_id_key: str = "id"
    claim_status_key: str = "status"
    claim_active_status: str = "active"
    claim_contradicted_status: str = "contradicted"
    claim_speaker_id_key: str = "speaker_id"
    claim_listener_id_key: str = "listener_id"
    claim_listener_name_key: str = "listener_name"
    claim_subject_character_id_key: str = "subject_character_id"
    claim_subject_name_key: str = "subject_name"
    claim_location_id_key: str = "location_id"
    claim_content_key: str = "content"
    claim_normalized_content_key: str = "normalized_content"
    claim_type_key: str = "claim_type"
    claim_contradicted_by_key: str = "contradicted_by"
    claim_contradicted_turn_key: str = "contradicted_turn"
    claim_contradiction_response_key: str = "contradiction_response"
    help_debt_status_key: str = "status"
    help_debt_pending_status: str = "pending"
    help_debt_recalled_status: str = "recalled"
    help_debt_character_id_key: str = "character_id"
    help_debt_character_name_key: str = "character_name"
    help_debt_reason_key: str = "reason"
    help_debt_trigger_turn_key: str = "trigger_turn"
    help_debt_recalled_turn_key: str = "recalled_turn"
    agenda_last_action_turn_key: str = "last_action_turn"
    agenda_last_actor_id_key: str = "last_actor_id"
    agenda_last_beat_title_key: str = "last_beat_title"

    def _value(
        self,
        data: Dict[str, Any],
        key: str,
        legacy_key: str,
        default: Optional[Any] = None,
    ) -> Any:
        if key in data:
            return data.get(key)
        if key != legacy_key:
            return data.get(legacy_key, default)
        return data.get(key, default)

    def claim_id(self, claim: Dict[str, Any]) -> Optional[str]:
        return self._value(claim, self.claim_id_key, "id")

    def claim_status(self, claim: Dict[str, Any]) -> Optional[str]:
        return self._value(claim, self.claim_status_key, "status")

    def claim_is_active(self, claim: Dict[str, Any]) -> bool:
        return self.claim_status(claim) == self.claim_active_status

    def claim_speaker_id(self, claim: Dict[str, Any]) -> Optional[str]:
        return self._value(claim, self.claim_speaker_id_key, "speaker_id")

    def claim_listener_id(self, claim: Dict[str, Any]) -> Optional[str]:
        return self._value(claim, self.claim_listener_id_key, "listener_id")

    def claim_listener_name(self, claim: Dict[str, Any]) -> Optional[str]:
        return self._value(claim, self.claim_listener_name_key, "listener_name")

    def claim_subject_character_id(self, claim: Dict[str, Any]) -> Optional[str]:
        return self._value(claim, self.claim_subject_character_id_key, "subject_character_id")

    def claim_subject_name(self, claim: Dict[str, Any]) -> Optional[str]:
        return self._value(claim, self.claim_subject_name_key, "subject_name")

    def claim_location_id(self, claim: Dict[str, Any]) -> Optional[str]:
        return self._value(claim, self.claim_location_id_key, "location_id")

    def claim_content(self, claim: Dict[str, Any]) -> str:
        return self._value(claim, self.claim_content_key, "content", "") or ""

    def claim_normalized_content(self, claim: Dict[str, Any]) -> Optional[str]:
        return self._value(claim, self.claim_normalized_content_key, "normalized_content")

    def claim_type(self, claim: Dict[str, Any]) -> Optional[str]:
        return self._value(claim, self.claim_type_key, "claim_type")

    def mark_claim_contradicted(
        self,
        claim: Dict[str, Any],
        verifier_id: str,
        turn_index: int,
        response: str,
    ) -> None:
        claim[self.claim_status_key] = self.claim_contradicted_status
        claim[self.claim_contradicted_by_key] = verifier_id
        claim[self.claim_contradicted_turn_key] = turn_index
        claim[self.claim_contradiction_response_key] = response

    def debt_is_pending(self, debt: Dict[str, Any]) -> bool:
        return self._value(debt, self.help_debt_status_key, "status") == self.help_debt_pending_status

    def debt_character_id(self, debt: Dict[str, Any]) -> Optional[str]:
        return self._value(debt, self.help_debt_character_id_key, "character_id")

    def debt_character_name(self, debt: Dict[str, Any]) -> Optional[str]:
        return self._value(debt, self.help_debt_character_name_key, "character_name")

    def debt_reason(self, debt: Dict[str, Any]) -> str:
        return self._value(debt, self.help_debt_reason_key, "reason", "") or ""

    def debt_trigger_turn(self, debt: Dict[str, Any]) -> int:
        return int(self._value(debt, self.help_debt_trigger_turn_key, "trigger_turn", 0) or 0)

    def mark_debt_recalled(self, debt: Dict[str, Any], turn_index: int) -> None:
        debt[self.help_debt_status_key] = self.help_debt_recalled_status
        debt[self.help_debt_recalled_turn_key] = turn_index

    def agenda_last_action_turn(self, agenda: Dict[str, Any]) -> int:
        return int(self._value(agenda, self.agenda_last_action_turn_key, "last_action_turn", 0) or 0)

    def mark_agenda_action(
        self,
        agenda: Dict[str, Any],
        turn_index: int,
        actor_id: Optional[str],
        beat_title: str,
    ) -> None:
        agenda[self.agenda_last_action_turn_key] = turn_index
        agenda[self.agenda_last_actor_id_key] = actor_id
        agenda[self.agenda_last_beat_title_key] = beat_title


class WorldTurnService:
    """Lightweight causal progression layer for social and offscreen world state."""

    DENIAL_RE = re.compile(
        r"(没有|沒|沒有|沒做|不是|并未|並未|从未|從未|否认|否認|胡说|胡說|撒谎|撒謊|谎言|謊言|"
        r"\bno\b|\bnot\b|\bnever\b|\bdidn't\b|\bdid not\b|\bdeny\b|\blie\b)",
        re.IGNORECASE,
    )
    QUESTION_RE = re.compile(r"(\?|？|吗|嗎|么|麼|什么|什麼|为何|為何|为什么|為什麼|如何|是否)")
    ACCUSATION_RE = re.compile(
        r"(偷|杀|殺|抢|搶|骗|騙|背叛|出卖|出賣|袭击|襲擊|攻击|攻擊|破坏|破壞|"
        r"藏|拿走|stole|steal|kill|killed|betray|betrayed|attack|attacked|lie|lied)",
        re.IGNORECASE,
    )
    NEGATIVE_INTERACTION_RE = re.compile(
        r"(威胁|威脅|恐吓|恐嚇|侮辱|攻击你|攻擊你|闭嘴|閉嘴|滚|騙你|骗你|撒谎|撒謊|"
        r"threaten|insult|shut up|lie to you)",
        re.IGNORECASE,
    )
    POSITIVE_INTERACTION_RE = re.compile(
        r"(谢谢|謝謝|感谢|感謝|抱歉|对不起|對不起|帮助|幫助|帮你|幫你|救你|保护你|保護你|"
        r"给你|給你|送你|治疗你|治療你|thanks|thank you|sorry|help|protect|save)",
        re.IGNORECASE,
    )
    HELP_RE = re.compile(
        r"(帮你|幫你|帮助你|幫助你|帮了你|幫了你|救你|救了你|保护你|保護你|"
        r"给你|給你|送你|治疗你|治療你|修好|协助你|協助你|helped you|help you|saved you)",
        re.IGNORECASE,
    )
    HELP_WITH_TARGET_RE = re.compile(
        r"(帮助|幫助|救|保护|保護|给|給|送|治疗|治療|修好|协助|協助|help|save|protect|give)",
        re.IGNORECASE,
    )

    def __init__(
        self,
        causality_service: Optional[CausalityService] = None,
        rule_config: Optional[WorldTurnRuleConfig] = None,
        effect_policy: Optional[WorldTurnEffectPolicy] = None,
        state_policy: Optional[WorldTurnStatePolicy] = None,
    ):
        self.causality_service = causality_service or CausalityService()
        self.rule_config = rule_config or WorldTurnRuleConfig.from_runtime()
        self.effect_policy = effect_policy or WorldTurnEffectPolicy()
        self.state_policy = state_policy or WorldTurnStatePolicy()
        # Detection vocabularies stay overridable via rule_config; the class-level regexes are the
        # defaults so existing callers keep working.
        self.DENIAL_RE = self._compile(self.rule_config.denial_pattern, WorldTurnService.DENIAL_RE)
        self.QUESTION_RE = self._compile(self.rule_config.question_pattern, WorldTurnService.QUESTION_RE)
        self.ACCUSATION_RE = self._compile(
            self.rule_config.accusation_pattern,
            WorldTurnService.ACCUSATION_RE,
        )
        self.NEGATIVE_INTERACTION_RE = self._compile(
            self.rule_config.negative_interaction_pattern,
            WorldTurnService.NEGATIVE_INTERACTION_RE,
        )
        self.POSITIVE_INTERACTION_RE = self._compile(
            self.rule_config.positive_interaction_pattern,
            WorldTurnService.POSITIVE_INTERACTION_RE,
        )
        self.HELP_RE = self._compile(self.rule_config.help_pattern, WorldTurnService.HELP_RE)
        self.HELP_WITH_TARGET_RE = self._compile(
            self.rule_config.help_with_target_pattern,
            WorldTurnService.HELP_WITH_TARGET_RE,
        )

    @staticmethod
    def _compile(pattern: Optional[str], default: re.Pattern) -> re.Pattern:
        return re.compile(pattern, re.IGNORECASE) if pattern else default

    async def analyze_turn(
        self,
        input_text: str,
        context: Any,
        game_action_result: Optional[Any],
        world_service: Any,
        character_service: Any,
    ) -> WorldTurnUpdate:
        session_id = getattr(context, "session_id", "")
        player_id = getattr(context, "player_id", self.rule_config.default_player_id)
        db = self._resolve_db(world_service, character_service)
        causal_state = self.causality_service.load_state(db, session_id)
        turn_index = self.causality_service.advance_turn(causal_state)

        update = WorldTurnUpdate()
        current_location = await self._safe_current_location(world_service, session_id)
        current_location_id = getattr(current_location, "id", None)
        nearby_characters = self._nearby_characters(character_service, current_location_id, session_id)
        session_characters = self._session_characters(character_service, session_id)
        known_characters = self._merge_characters(nearby_characters, session_characters)
        active_beats = self._active_beats(getattr(context, "director_service", None), session_id)

        dialogue = self._dialogue_payload(input_text, context, game_action_result, character_service, session_id)
        if dialogue:
            self._append_dialogue_social_effects(
                update=update,
                state=causal_state,
                dialogue=dialogue,
                player_id=player_id,
                known_characters=known_characters,
                turn_index=turn_index,
                current_location_id=current_location_id,
            )

        self._append_help_debt_if_any(
            update=update,
            state=causal_state,
            input_text=input_text,
            player_id=player_id,
            target_character=dialogue.get("target_character") if dialogue else None,
            known_characters=known_characters,
            turn_index=turn_index,
            current_location_id=current_location_id,
        )
        self._append_due_help_recall(
            update=update,
            state=causal_state,
            turn_index=turn_index,
            session_id=session_id,
            player_id=player_id,
            current_location=current_location,
            active_beats=active_beats,
        )
        self._append_offscreen_agenda(
            update=update,
            state=causal_state,
            input_text=input_text,
            context=context,
            intent=getattr(context, "intent", None),
            current_location=current_location,
            nearby_characters=nearby_characters,
            known_characters=known_characters,
            active_beats=active_beats,
            turn_index=turn_index,
        )

        update.state_effects.append(self.causality_service.metadata_effect(causal_state))
        return update

    def _append_dialogue_social_effects(
        self,
        update: WorldTurnUpdate,
        state: Dict[str, Any],
        dialogue: Dict[str, Any],
        player_id: str,
        known_characters: List[Dict[str, str]],
        turn_index: int,
        current_location_id: Optional[str],
    ) -> None:
        target = dialogue["target_character"]
        message = dialogue["message"]
        response = dialogue.get("response", "")
        positive, intensity = self._classify_dialogue_interaction(message)
        update.state_effects.append(self.effect_policy.process_interaction_effect(
            source_id=target["id"],
            target_id=player_id,
            positive=positive,
            intensity=intensity,
            description=self.effect_policy.dialogue_interaction_description(message),
        ))

        self._append_new_claims(
            update=update,
            state=state,
            message=message,
            player_id=player_id,
            listener=target,
            known_characters=known_characters,
            turn_index=turn_index,
            current_location_id=current_location_id,
        )
        self._append_claim_contradictions(
            update=update,
            state=state,
            response=response,
            player_id=player_id,
            verifier=target,
            turn_index=turn_index,
        )

    def _append_new_claims(
        self,
        update: WorldTurnUpdate,
        state: Dict[str, Any],
        message: str,
        player_id: str,
        listener: Dict[str, str],
        known_characters: List[Dict[str, str]],
        turn_index: int,
        current_location_id: Optional[str],
    ) -> None:
        if self._looks_like_question(message):
            return

        claims = self.causality_service.claims(state)
        for subject in known_characters:
            subject_id = subject.get("id")
            subject_name = subject.get("name") or subject_id
            if not subject_id or subject_id == listener["id"] or subject_id == player_id:
                continue
            if not self._mentions_character(message, subject):
                continue

            normalized = self._normalize_text(message)
            duplicate = any(
                self.state_policy.claim_is_active(claim)
                and self.state_policy.claim_listener_id(claim) == listener["id"]
                and self.state_policy.claim_subject_character_id(claim) == subject_id
                and self.state_policy.claim_normalized_content(claim) == normalized
                for claim in claims
            )
            if duplicate:
                continue

            claim = self.causality_service.append_claim(
                state=state,
                speaker_id=player_id,
                listener_id=listener["id"],
                listener_name=listener.get("name") or listener["id"],
                subject_character_id=subject_id,
                subject_name=subject_name,
                content=message,
                normalized_content=normalized,
                claim_type=self.effect_policy.claim_type(bool(self.ACCUSATION_RE.search(message))),
                created_turn=turn_index,
                location_id=current_location_id,
            )
            update.state_effects.append(self.effect_policy.store_memory_effect(
                character_id=listener["id"],
                content=self.effect_policy.claim_memory_content(
                    message=message,
                    player_id=player_id,
                    listener=listener,
                    subject=subject,
                    claim=claim,
                ),
                memory_type=self.effect_policy.claim_memory_type,
                importance=self.effect_policy.claim_memory_importance(self.state_policy.claim_type(claim) or ""),
                emotional_intensity=self.effect_policy.claim_memory_emotional_intensity(
                    self.state_policy.claim_type(claim) or "",
                ),
                related_character_ids=[player_id, subject_id],
                location_id=current_location_id,
                include_location_id=True,
                tags=self.effect_policy.claim_memory_tag_list(subject_id),
            ))

            # Hearing a claim forms a belief in the listener, tracked back to its source claim
            # so a later contradiction can shake that specific belief's confidence.
            claim_type = self.state_policy.claim_type(claim) or ""
            self.causality_service.append_belief(
                state=state,
                character_id=listener["id"],
                content=self.effect_policy.belief_content(
                    subject_name=subject_name or subject_id,
                    message=message,
                ),
                confidence=self.effect_policy.belief_confidence(claim_type),
                source_claim_id=self.state_policy.claim_id(claim),
                metadata={
                    self.effect_policy.belief_metadata_subject_key: subject_id,
                    self.effect_policy.belief_metadata_speaker_key: player_id,
                    self.effect_policy.belief_metadata_turn_key: turn_index,
                },
            )

    def _append_claim_contradictions(
        self,
        update: WorldTurnUpdate,
        state: Dict[str, Any],
        response: str,
        player_id: str,
        verifier: Dict[str, str],
        turn_index: int,
    ) -> None:
        if not response or not self.DENIAL_RE.search(response):
            return

        for claim in state.get("claims") or []:
            if not self.state_policy.claim_is_active(claim):
                continue
            if self.state_policy.claim_speaker_id(claim) != player_id:
                continue
            if self.state_policy.claim_subject_character_id(claim) != verifier["id"]:
                continue
            listener_id = self.state_policy.claim_listener_id(claim)
            if not listener_id or listener_id == verifier["id"]:
                continue

            listener_name = self.state_policy.claim_listener_name(claim) or listener_id
            verifier_name = verifier.get("name") or verifier["id"]
            description = self.effect_policy.contradiction_description(
                verifier_name=verifier_name,
                listener_name=listener_name,
                claim_content=self.state_policy.claim_content(claim),
            )
            claim_id = self.state_policy.claim_id(claim)
            self.state_policy.mark_claim_contradicted(
                claim=claim,
                verifier_id=verifier["id"],
                turn_index=turn_index,
                response=response,
            )

            # The listener's belief in this claim is now shaken, and the open dispute becomes an
            # incident the NPC planner can pick up and advance on later simulation ticks.
            self.causality_service.adjust_beliefs_for_claim(
                state=state,
                source_claim_id=claim_id,
                delta=self.effect_policy.belief_contradiction_confidence_delta,
                status=self.effect_policy.belief_contradicted_status,
            )
            self.causality_service.append_incident(
                state=state,
                title=self.effect_policy.incident_title(
                    self.state_policy.claim_subject_name(claim)
                    or self.state_policy.claim_subject_character_id(claim)
                    or verifier_name,
                ),
                description=self.effect_policy.incident_description(
                    listener_name=listener_name,
                    verifier_name=verifier_name,
                    claim_content=self.state_policy.claim_content(claim),
                ),
                involved_character_ids=[listener_id, verifier["id"], player_id],
                location_id=self.state_policy.claim_location_id(claim),
                metadata={
                    self.effect_policy.incident_metadata_kind_key: (
                        self.effect_policy.incident_metadata_kind
                    ),
                    self.effect_policy.incident_metadata_claim_id_key: claim_id,
                    self.effect_policy.incident_metadata_turn_key: turn_index,
                },
                dedupe_key=self.effect_policy.incident_dedupe_key(claim_id),
            )

            update.visible_fragments.append(
                self.effect_policy.visible_text(
                    self.effect_policy.contradiction_visible_prefix,
                    description,
                )
            )
            update.spawned_events.append(self.effect_policy.contradiction_spawned_event(
                description=description,
                claim_id=self.state_policy.claim_id(claim),
                listener_id=listener_id,
                verifier_id=verifier["id"],
            ))
            update.state_effects.extend([
                self.effect_policy.process_interaction_effect(
                    source_id=listener_id,
                    target_id=player_id,
                    positive=False,
                    intensity=self.effect_policy.contradiction_interaction_intensity,
                    description=description,
                ),
                self.effect_policy.store_memory_effect(
                    character_id=listener_id,
                    content=description,
                    memory_type=self.effect_policy.contradiction_memory_type,
                    importance=self.effect_policy.contradiction_memory_importance,
                    emotional_intensity=self.effect_policy.contradiction_emotional_intensity,
                    related_character_ids=[player_id, verifier["id"]],
                    tags=list(self.effect_policy.contradiction_memory_tags),
                ),
                self.effect_policy.record_world_change_effect(
                    description=description,
                    source=self.effect_policy.contradiction_world_change_source,
                    payload={
                        self.effect_policy.world_change_payload_kind_key: (
                            self.effect_policy.contradiction_world_change_kind
                        ),
                        self.effect_policy.contradiction_world_change_claim_key: deepcopy(claim),
                    },
                ),
            ])

    def _append_help_debt_if_any(
        self,
        update: WorldTurnUpdate,
        state: Dict[str, Any],
        input_text: str,
        player_id: str,
        target_character: Optional[Dict[str, str]],
        known_characters: List[Dict[str, str]],
        turn_index: int,
        current_location_id: Optional[str],
    ) -> None:
        target = target_character
        if not target:
            target = self._mentioned_help_target(input_text, known_characters)
        if not target or target.get("id") == player_id:
            return
        if not self._looks_like_help(input_text, target):
            return

        debts = self.causality_service.help_debts(state)
        duplicate = any(
            self.state_policy.debt_is_pending(debt)
            and self.state_policy.debt_character_id(debt) == target["id"]
            and self._normalize_text(self.state_policy.debt_reason(debt)) == self._normalize_text(input_text)
            for debt in debts
        )
        if duplicate:
            return

        debt = self.causality_service.append_help_debt(
            state=state,
            character_id=target["id"],
            character_name=target.get("name") or target["id"],
            created_turn=turn_index,
            trigger_turn=turn_index + self.rule_config.help_recall_delay_turns,
            reason=input_text,
            location_id=current_location_id,
        )
        update.state_effects.extend([
            self.effect_policy.store_memory_effect(
                character_id=target["id"],
                content=self.effect_policy.help_memory_content(
                    input_text=input_text,
                    character_id=target["id"],
                    character_name=target.get("name") or target["id"],
                ),
                memory_type=self.effect_policy.help_memory_type,
                importance=self.effect_policy.help_memory_importance,
                emotional_intensity=self.effect_policy.help_memory_emotional_intensity,
                related_character_ids=[player_id],
                location_id=current_location_id,
                include_location_id=True,
                tags=list(self.effect_policy.help_memory_tags),
            ),
            self.effect_policy.process_interaction_effect(
                source_id=target["id"],
                target_id=player_id,
                positive=True,
                intensity=self.effect_policy.help_interaction_intensity,
                description=self.effect_policy.help_interaction_description(
                    input_text=input_text,
                    character_id=target["id"],
                    character_name=target.get("name") or target["id"],
                ),
            ),
        ])

    def _append_due_help_recall(
        self,
        update: WorldTurnUpdate,
        state: Dict[str, Any],
        turn_index: int,
        session_id: str,
        player_id: str,
        current_location: Any,
        active_beats: List[Any],
    ) -> None:
        for debt in state.get("help_debts") or []:
            if not self.state_policy.debt_is_pending(debt):
                continue
            if self.state_policy.debt_trigger_turn(debt) > turn_index:
                continue

            character_id = self.state_policy.debt_character_id(debt)
            character_name = self.state_policy.debt_character_name(debt) or character_id
            clue = self._build_help_clue(current_location, active_beats)
            description = self.effect_policy.recall_description(
                character_id=character_id,
                character_name=character_name,
                clue=clue,
            )
            self.state_policy.mark_debt_recalled(debt, turn_index)

            update.visible_fragments.append(
                self.effect_policy.visible_text(
                    self.effect_policy.recall_visible_prefix,
                    description,
                )
            )
            update.spawned_events.append(self.effect_policy.recall_spawned_event(
                description=description,
                character_id=character_id,
            ))
            update.state_effects.extend([
                self.effect_policy.store_memory_effect(
                    character_id=character_id,
                    content=description,
                    memory_type=self.effect_policy.recall_memory_type,
                    importance=self.effect_policy.recall_memory_importance,
                    emotional_intensity=self.effect_policy.recall_memory_emotional_intensity,
                    related_character_ids=[player_id],
                    tags=list(self.effect_policy.recall_memory_tags),
                ),
                self.effect_policy.record_world_change_effect(
                    description=description,
                    source=character_id or self.effect_policy.recall_world_change_fallback_source,
                    payload={
                        self.effect_policy.world_change_payload_kind_key: (
                            self.effect_policy.recall_world_change_kind
                        ),
                        self.effect_policy.recall_world_change_help_debt_key: deepcopy(debt),
                        self.effect_policy.recall_world_change_session_id_key: session_id,
                    },
                ),
            ])
            return

    def _append_offscreen_agenda(
        self,
        update: WorldTurnUpdate,
        state: Dict[str, Any],
        input_text: str,
        context: Any,
        intent: Any,
        current_location: Any,
        nearby_characters: List[Dict[str, str]],
        known_characters: List[Dict[str, str]],
        active_beats: List[Any],
        turn_index: int,
    ) -> None:
        if not active_beats:
            self.causality_service.set_mainline_ignore_streak(state, 0)
            return

        plan = getattr(context, "game_mode_plan", None)
        mode = getattr(plan, "mode", "")
        if mode not in self.rule_config.mainline_auto_action_modes:
            return

        primary_beat = active_beats[0]
        if self._intent_aligns_with_beat(intent, input_text, primary_beat):
            self.causality_service.set_mainline_ignore_streak(state, 0)
            return

        streak = self.causality_service.get_mainline_ignore_streak(state) + 1
        self.causality_service.set_mainline_ignore_streak(state, streak)
        agenda = self.causality_service.mainline_agenda(state)
        last_action_turn = self.state_policy.agenda_last_action_turn(agenda)
        if (
            streak < self.rule_config.mainline_ignore_threshold
            or turn_index - last_action_turn < self.rule_config.mainline_action_cooldown_turns
        ):
            return

        actor = (nearby_characters or known_characters or [None])[0]
        if not actor:
            return

        actor_id = actor.get("id")
        actor_name = actor.get("name") or actor_id
        title = getattr(primary_beat, "title", "当前主线")
        description = getattr(primary_beat, "description", "")
        location_name = getattr(current_location, "name", "当前位置")
        event_text = self.effect_policy.offscreen_event_text(
            actor_id=actor_id,
            actor_name=actor_name,
            location_name=location_name,
            title=title,
            description=description,
        )

        self.state_policy.mark_agenda_action(
            agenda=agenda,
            turn_index=turn_index,
            actor_id=actor_id,
            beat_title=title,
        )
        self.causality_service.set_mainline_ignore_streak(state, 0)

        update.visible_fragments.append(
            self.effect_policy.visible_text(
                self.effect_policy.offscreen_visible_prefix,
                event_text,
            )
        )
        update.spawned_events.append(self.effect_policy.offscreen_spawned_event(
            description=event_text,
            character_id=actor_id,
            beat_title=title,
        ))
        update.state_effects.extend([
            self.effect_policy.save_character_state_effect(
                character_id=actor_id,
                last_action=event_text,
            ),
            self.effect_policy.store_memory_effect(
                character_id=actor_id,
                content=event_text,
                memory_type=self.effect_policy.offscreen_memory_type,
                importance=self.effect_policy.offscreen_memory_importance,
                emotional_intensity=self.effect_policy.offscreen_memory_emotional_intensity,
                tags=list(self.effect_policy.offscreen_memory_tags),
            ),
            self.effect_policy.record_world_change_effect(
                description=event_text,
                source=actor_id or self.effect_policy.offscreen_world_change_fallback_source,
                payload={
                    self.effect_policy.world_change_payload_kind_key: self.effect_policy.offscreen_world_change_kind,
                    self.effect_policy.offscreen_world_change_beat_title_key: title,
                    self.effect_policy.offscreen_world_change_turn_index_key: turn_index,
                },
            ),
        ])

    def _dialogue_payload(
        self,
        input_text: str,
        context: Any,
        game_action_result: Optional[Any],
        character_service: Any,
        session_id: str,
    ) -> Optional[Dict[str, Any]]:
        action = dump_mapping(game_action_result)
        if action.get("action") != "dialogue":
            return None
        metadata = action.get("metadata") or {}
        target_id = metadata.get("target_character")
        if not target_id or metadata.get("found") is False:
            return None

        observation = next(
            (
                item
                for item in action.get("observations") or []
                if isinstance(item, dict) and item.get("type") == "character_response"
            ),
            {},
        )
        target_name = observation.get("character_name")
        if not target_name:
            character = self._safe_get_character(character_service, target_id, session_id)
            target_name = getattr(character, "name", None) or target_id

        intent = getattr(context, "intent", None)
        intent_metadata = getattr(intent, "metadata", {}) or {}
        message = intent_metadata.get("message") or getattr(intent, "input_text", None) or input_text
        return {
            "message": message,
            "response": observation.get("message") or action.get("response_fragment") or action.get("response") or "",
            "target_character": {"id": target_id, "name": target_name},
        }

    def _classify_dialogue_interaction(self, message: str) -> tuple[bool, float]:
        if self.NEGATIVE_INTERACTION_RE.search(message):
            return False, self.effect_policy.negative_dialogue_intensity
        if self.POSITIVE_INTERACTION_RE.search(message):
            return True, self.effect_policy.positive_dialogue_intensity
        return True, self.effect_policy.neutral_dialogue_intensity

    def _build_help_clue(self, current_location: Any, active_beats: List[Any]) -> str:
        if active_beats:
            beat = active_beats[0]
            return f"可以关注「{getattr(beat, 'title', '当前线索')}」：{getattr(beat, 'description', '')}"
        if current_location:
            return f"{getattr(current_location, 'name', '附近')}最近的异常并不是偶然，先查与此地相连的人和出口。"
        return "真正有价值的线索在最近被忽略的角色和地点之间。"

    def _intent_aligns_with_beat(self, intent: Any, input_text: str, beat: Any) -> bool:
        intent_name = getattr(intent, "intent", None)
        target_character = getattr(intent, "target_character", None)
        conditions = list(getattr(beat, "completion_conditions", []) or [])
        lowered = input_text.lower()
        for condition in conditions:
            normalized = str(condition).lower()
            if (
                normalized in self.rule_config.dialogue_completion_conditions
                and intent_name == "dialogue"
                and target_character
            ):
                return True
            if normalized in self.rule_config.observation_completion_conditions and intent_name == "observation":
                return True
            if (
                any(
                    normalized.startswith(prefix)
                    for prefix in self.rule_config.movement_completion_condition_prefixes
                )
                and intent_name == "movement"
            ):
                return True
            if normalized in self.rule_config.quest_completion_conditions and any(
                token in lowered for token in self.rule_config.quest_alignment_keywords
            ):
                return True
            if normalized and normalized in lowered:
                return True
        return False

    def _looks_like_question(self, text: str) -> bool:
        return bool(self.QUESTION_RE.search(text))

    def _looks_like_help(self, text: str, target: Dict[str, str]) -> bool:
        if self.HELP_RE.search(text):
            return True
        return bool(self.HELP_WITH_TARGET_RE.search(text) and self._mentions_character(text, target))

    def _mentioned_help_target(self, text: str, characters: List[Dict[str, str]]) -> Optional[Dict[str, str]]:
        if not self.HELP_WITH_TARGET_RE.search(text):
            return None
        for character in characters:
            if self._mentions_character(text, character):
                return character
        return None

    def _mentions_character(self, text: str, character: Dict[str, str]) -> bool:
        lowered = text.lower()
        char_id = (character.get("id") or "").lower()
        name = (character.get("name") or "").lower()
        return bool((char_id and char_id in lowered) or (name and name in lowered))

    def _normalize_text(self, text: str) -> str:
        return re.sub(r"\s+", "", text.lower().strip())[:120]

    def _resolve_db(self, world_service: Any, character_service: Any) -> Any:
        return getattr(character_service, "db", None) or getattr(world_service, "db", None)

    async def _safe_current_location(self, world_service: Any, session_id: str) -> Any:
        if not world_service or not hasattr(world_service, "get_current_location"):
            return None
        try:
            return await world_service.get_current_location(session_id)
        except Exception:
            return None

    def _nearby_characters(self, character_service: Any, location_id: Optional[str], session_id: str) -> List[Dict[str, str]]:
        if not location_id or not hasattr(character_service, "get_nearby_characters"):
            return []
        try:
            return [self._character_ref(item) for item in character_service.get_nearby_characters(location_id, session_id)]
        except Exception:
            return []

    def _session_characters(self, character_service: Any, session_id: str) -> List[Dict[str, str]]:
        db = getattr(character_service, "db", None)
        if not db or not hasattr(db, "get_session_characters"):
            return []
        try:
            return [self._character_ref(item) for item in db.get_session_characters(session_id)]
        except Exception:
            return []

    def _merge_characters(self, *groups: List[Dict[str, str]]) -> List[Dict[str, str]]:
        merged: List[Dict[str, str]] = []
        seen = set()
        for group in groups:
            for character in group:
                character_id = character.get("id")
                if not character_id or character_id in seen:
                    continue
                seen.add(character_id)
                merged.append(character)
        return merged

    def _character_ref(self, item: Any) -> Dict[str, str]:
        if isinstance(item, dict):
            return {"id": item.get("id"), "name": item.get("name") or item.get("id")}
        character_id = getattr(item, "id", None)
        return {"id": character_id, "name": getattr(item, "name", None) or character_id}

    def _safe_get_character(self, character_service: Any, character_id: str, session_id: str) -> Any:
        if not hasattr(character_service, "get_character"):
            return None
        try:
            return character_service.get_character(character_id, session_id=session_id)
        except TypeError:
            return character_service.get_character(character_id)
        except Exception:
            return None

    def _active_beats(self, director_service: Any, session_id: str) -> List[Any]:
        if not director_service or not hasattr(director_service, "get_current_beats"):
            return []
        try:
            return list(director_service.get_current_beats(session_id) or [])
        except Exception:
            return []
