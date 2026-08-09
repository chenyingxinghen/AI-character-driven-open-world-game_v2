from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field as dataclass_field
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple

from pydantic import BaseModel, Field

from app.core.runtime_config import RuntimeConfig
from app.core.serialization import dump_model
from app.models.world import GameTime
from app.services.causality import CausalityService


SESSION_CLOCK_KEY = "session_clock"


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class SessionClockPolicy:
    metadata_key: str = SESSION_CLOCK_KEY
    effect_type_key: str = "type"
    metadata_effect_type: str = "update_session_metadata"
    metadata_updates_key: str = "updates"
    session_id_key: str = "session_id"
    world_time_key: str = "world_time"
    tick_index_key: str = "tick_index"
    last_simulated_at_key: str = "last_simulated_at"
    tick_interval_seconds_key: str = "tick_interval_seconds"
    paused_key: str = "paused"
    world_minutes_per_tick_key: str = "world_minutes_per_tick"
    max_catchup_ticks_key: str = "max_catchup_ticks"

    def raw_clock(self, metadata: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        raw = (metadata or {}).get(self.metadata_key) or {}
        return raw if isinstance(raw, dict) else {}

    def clock_payload(self, clock: "SessionClock") -> Dict[str, Any]:
        return {
            self.session_id_key: clock.session_id,
            self.world_time_key: clock.world_time,
            self.tick_index_key: clock.tick_index,
            self.last_simulated_at_key: clock.last_simulated_at,
            self.tick_interval_seconds_key: clock.tick_interval_seconds,
            self.paused_key: clock.paused,
            self.world_minutes_per_tick_key: clock.world_minutes_per_tick,
            self.max_catchup_ticks_key: clock.max_catchup_ticks,
        }

    def metadata_effect(self, clock: "SessionClock") -> Dict[str, Any]:
        return {
            self.effect_type_key: self.metadata_effect_type,
            self.metadata_updates_key: {
                self.metadata_key: self.clock_payload(clock),
            },
        }


class SessionClock(BaseModel):
    """Logical simulation clock persisted in session metadata."""

    session_id: str
    world_time: Dict[str, Any] = Field(default_factory=dict)
    tick_index: int = 0
    last_simulated_at: Optional[str] = None
    tick_interval_seconds: int = Field(default_factory=RuntimeConfig.get_simulation_tick_interval_seconds)
    paused: bool = False
    world_minutes_per_tick: int = Field(default_factory=RuntimeConfig.get_simulation_world_minutes_per_tick)
    max_catchup_ticks: int = Field(default_factory=RuntimeConfig.get_simulation_max_catchup_ticks)

    @classmethod
    def from_metadata(
        cls,
        session_id: str,
        metadata: Optional[Dict[str, Any]],
        world_time: Optional[Dict[str, Any]] = None,
        policy: Optional[SessionClockPolicy] = None,
    ) -> "SessionClock":
        clock_policy = policy or SessionClockPolicy()
        raw = clock_policy.raw_clock(metadata)

        clock = cls(
            session_id=raw.get(clock_policy.session_id_key) or session_id,
            world_time=raw.get(clock_policy.world_time_key) or world_time or {},
            tick_index=int(raw.get(clock_policy.tick_index_key) or 0),
            last_simulated_at=raw.get(clock_policy.last_simulated_at_key),
            tick_interval_seconds=int(
                raw.get(clock_policy.tick_interval_seconds_key)
                or RuntimeConfig.get_simulation_tick_interval_seconds()
            ),
            paused=bool(raw.get(clock_policy.paused_key, False)),
            world_minutes_per_tick=int(
                raw.get(clock_policy.world_minutes_per_tick_key)
                or RuntimeConfig.get_simulation_world_minutes_per_tick()
            ),
            max_catchup_ticks=int(
                raw.get(clock_policy.max_catchup_ticks_key)
                or RuntimeConfig.get_simulation_max_catchup_ticks()
            ),
        )
        if not clock.world_time and world_time:
            clock.world_time = world_time
        return clock

    def due_tick_count(self, wall_clock_now: datetime, trigger: str) -> int:
        if self.paused:
            return 0
        if trigger == "manual":
            return 1

        last_simulated = self._last_simulated_datetime()
        if last_simulated is None:
            return 0

        elapsed_seconds = max(0.0, (wall_clock_now - last_simulated).total_seconds())
        return min(int(elapsed_seconds // max(1, self.tick_interval_seconds)), self.max_catchup_ticks)

    def mark_seen(self, wall_clock_now: datetime) -> None:
        if self.last_simulated_at is None:
            self.last_simulated_at = wall_clock_now.isoformat()

    def mark_advanced(self, wall_clock_now: datetime, world_time: Dict[str, Any]) -> None:
        self.last_simulated_at = wall_clock_now.isoformat()
        self.world_time = world_time

    def metadata_effect(self, policy: Optional[SessionClockPolicy] = None) -> Dict[str, Any]:
        return (policy or SessionClockPolicy()).metadata_effect(self)

    def _last_simulated_datetime(self) -> Optional[datetime]:
        if not self.last_simulated_at:
            return None
        try:
            parsed = datetime.fromisoformat(self.last_simulated_at)
        except ValueError:
            return None
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)


class SimulationResult(BaseModel):
    session_id: str
    trigger: str
    due_ticks: int = 0
    effects: List[Dict[str, Any]] = Field(default_factory=list)
    committed_effects: List[Dict[str, Any]] = Field(default_factory=list)


@dataclass(frozen=True)
class SimulationPipelinePolicy:
    effect_type_key: str = "type"
    session_clock_policy: SessionClockPolicy = dataclass_field(default_factory=SessionClockPolicy)
    advance_world_time_effect_type: str = "advance_world_time"
    advance_world_time_minutes_key: str = "minutes"
    advance_world_time_trigger_key: str = "trigger"
    advance_world_time_tick_index_key: str = "tick_index"
    world_change_effect_type: str = "record_world_change"
    world_change_description_key: str = "description"
    world_change_source_key: str = "source"
    world_change_payload_key: str = "payload"
    npc_fact_source_fallback: str = "simulation"
    npc_fact_location_id_key: str = "location_id"
    fact_payload_kind_key: str = "kind"
    fact_metadata_kind_key: str = "kind"
    clock_fact_source: str = "simulation_clock"
    clock_fact_trigger_metadata_key: str = "trigger"
    clock_world_change_source: str = "simulation_clock"
    clock_world_change_kind: str = "simulation_tick"
    clock_world_change_payload_kind_key: str = "kind"
    clock_world_change_payload_tick_index_key: str = "tick_index"
    engaged_character_metadata_key: str = "engaged_character_id"
    clock_world_change_payload_trigger_key: str = "trigger"
    clock_world_change_payload_world_time_key: str = "world_time"
    character_decay_effect_type: str = "apply_character_decay"
    character_decay_character_id_key: str = "character_id"
    character_decay_emotional_rate_key: str = "emotional_rate"
    character_decay_memories_key: str = "decay_memories"
    character_decay_enabled: bool = True
    character_decay_memories: bool = True
    character_decay_session_scope: bool = False
    character_decay_emotional_rate: float = dataclass_field(
        default_factory=RuntimeConfig.get_simulation_decay_emotional_rate,
    )
    character_decay_tick_interval: int = dataclass_field(
        default_factory=RuntimeConfig.get_simulation_decay_tick_interval,
    )
    clock_description_template: str = "World time advances to {world_time}."
    fallback_world_time_label: str = "the next moment"
    fallback_game_time: GameTime = dataclass_field(default_factory=GameTime)

    def fact_metadata(self, payload: Dict[str, Any], npc_rule_config: Optional[Any] = None) -> Dict[str, Any]:
        kind = payload.get(self.fact_payload_kind_key)
        if kind is None and npc_rule_config is not None:
            kind = payload.get(getattr(npc_rule_config, "payload_kind_key", self.fact_payload_kind_key))
        return {
            self.fact_metadata_kind_key: kind
        }

    def fact_location_id(self, payload: Dict[str, Any], npc_rule_config: Optional[Any] = None) -> Optional[str]:
        location_id = payload.get(self.npc_fact_location_id_key)
        if location_id is None and npc_rule_config is not None:
            location_id = payload.get(getattr(npc_rule_config, "payload_location_id_key", self.npc_fact_location_id_key))
        return location_id

    def build_character_decay_effect(self, character_id: str) -> Dict[str, Any]:
        return {
            self.effect_type_key: self.character_decay_effect_type,
            self.character_decay_character_id_key: character_id,
            self.character_decay_emotional_rate_key: self.character_decay_emotional_rate,
            self.character_decay_memories_key: self.character_decay_memories,
        }

    def build_advance_time_effect(self, world_minutes: int, trigger: str, tick_index: int) -> Dict[str, Any]:
        return {
            self.effect_type_key: self.advance_world_time_effect_type,
            self.advance_world_time_minutes_key: world_minutes,
            self.advance_world_time_trigger_key: trigger,
            self.advance_world_time_tick_index_key: tick_index,
        }

    def is_world_change_effect(self, effect: Dict[str, Any]) -> bool:
        return effect.get(self.effect_type_key) == self.world_change_effect_type

    def effect_payload(self, effect: Dict[str, Any]) -> Dict[str, Any]:
        payload = effect.get(self.world_change_payload_key) or {}
        return payload if isinstance(payload, dict) else {}

    def effect_description(self, effect: Dict[str, Any]) -> str:
        return effect.get(self.world_change_description_key, "")

    def effect_source(self, effect: Dict[str, Any]) -> str:
        return effect.get(self.world_change_source_key, self.npc_fact_source_fallback)

    def clock_fact_metadata(self, trigger: str) -> Dict[str, Any]:
        return {self.clock_fact_trigger_metadata_key: trigger}

    def build_clock_world_change_effect(
        self,
        description: str,
        tick_index: int,
        trigger: str,
        world_time: Dict[str, Any],
    ) -> Dict[str, Any]:
        return {
            self.effect_type_key: self.world_change_effect_type,
            self.world_change_description_key: description,
            self.world_change_source_key: self.clock_world_change_source,
            self.world_change_payload_key: {
                self.clock_world_change_payload_kind_key: self.clock_world_change_kind,
                self.clock_world_change_payload_tick_index_key: tick_index,
                self.clock_world_change_payload_trigger_key: trigger,
                self.clock_world_change_payload_world_time_key: world_time,
            },
        }

    def build_effect_apply_policy(self, npc_rule_config: Optional[Any] = None) -> Any:
        from dataclasses import replace

        from app.services.effects import EffectApplyContract, EffectApplyPolicy

        policy = EffectApplyPolicy(
            effect_type_key=self.effect_type_key,
            advance_world_time_effect_type=self.advance_world_time_effect_type,
            advance_time_minutes_key=self.advance_world_time_minutes_key,
            advance_time_tick_index_key=self.advance_world_time_tick_index_key,
            record_world_change_effect_type=self.world_change_effect_type,
            record_world_change_description_key=self.world_change_description_key,
            record_world_change_source_key=self.world_change_source_key,
            record_world_change_payload_key=self.world_change_payload_key,
            update_session_metadata_effect_type=self.session_clock_policy.metadata_effect_type,
            session_metadata_updates_key=self.session_clock_policy.metadata_updates_key,
        )
        if npc_rule_config is None:
            return policy

        npc_effect_type_key = getattr(npc_rule_config, "effect_type_key", policy.effect_type_key)
        npc_contracts = (
            EffectApplyContract(
                effect_type_key=npc_effect_type_key,
                effect_type=getattr(
                    npc_rule_config,
                    "update_character_location_effect_type",
                    policy.update_character_location_effect_type,
                ),
                handler_effect_type=policy.update_character_location_effect_type,
                field_keys={
                    policy.update_character_location_character_id_key: getattr(
                        npc_rule_config,
                        "update_character_location_character_id_key",
                        policy.update_character_location_character_id_key,
                    ),
                    policy.update_character_location_target_location_id_key: getattr(
                        npc_rule_config,
                        "update_character_location_target_location_id_key",
                        policy.update_character_location_target_location_id_key,
                    ),
                },
            ),
            EffectApplyContract(
                effect_type_key=npc_effect_type_key,
                effect_type=getattr(
                    npc_rule_config,
                    "process_interaction_effect_type",
                    policy.process_interaction_effect_type,
                ),
                handler_effect_type=policy.process_interaction_effect_type,
                field_keys={
                    policy.interaction_source_id_key: getattr(
                        npc_rule_config,
                        "process_interaction_source_id_key",
                        policy.interaction_source_id_key,
                    ),
                    policy.interaction_target_id_key: getattr(
                        npc_rule_config,
                        "process_interaction_target_id_key",
                        policy.interaction_target_id_key,
                    ),
                    policy.interaction_positive_key: getattr(
                        npc_rule_config,
                        "process_interaction_positive_key",
                        policy.interaction_positive_key,
                    ),
                    policy.interaction_description_key: getattr(
                        npc_rule_config,
                        "process_interaction_description_key",
                        policy.interaction_description_key,
                    ),
                    policy.interaction_intensity_key: getattr(
                        npc_rule_config,
                        "process_interaction_intensity_key",
                        policy.interaction_intensity_key,
                    ),
                },
            ),
            EffectApplyContract(
                effect_type_key=npc_effect_type_key,
                effect_type=getattr(
                    npc_rule_config,
                    "save_character_state_effect_type",
                    policy.save_character_state_effect_type,
                ),
                handler_effect_type=policy.save_character_state_effect_type,
                field_keys={
                    policy.save_character_state_character_id_key: getattr(
                        npc_rule_config,
                        "save_character_state_character_id_key",
                        policy.save_character_state_character_id_key,
                    ),
                    policy.save_character_state_current_goals_key: getattr(
                        npc_rule_config,
                        "save_character_state_current_goals_key",
                        policy.save_character_state_current_goals_key,
                    ),
                    policy.save_character_state_last_action_key: getattr(
                        npc_rule_config,
                        "save_character_state_last_action_key",
                        policy.save_character_state_last_action_key,
                    ),
                },
            ),
            EffectApplyContract(
                effect_type_key=npc_effect_type_key,
                effect_type=getattr(npc_rule_config, "store_memory_effect_type", policy.store_memory_effect_type),
                handler_effect_type=policy.store_memory_effect_type,
                field_keys={
                    policy.store_memory_character_id_key: getattr(
                        npc_rule_config,
                        "store_memory_character_id_key",
                        policy.store_memory_character_id_key,
                    ),
                    policy.store_memory_content_key: getattr(
                        npc_rule_config,
                        "store_memory_content_key",
                        policy.store_memory_content_key,
                    ),
                    policy.store_memory_type_key: getattr(
                        npc_rule_config,
                        "store_memory_type_key",
                        policy.store_memory_type_key,
                    ),
                    policy.store_memory_importance_key: getattr(
                        npc_rule_config,
                        "store_memory_importance_key",
                        policy.store_memory_importance_key,
                    ),
                    policy.store_memory_emotional_intensity_key: getattr(
                        npc_rule_config,
                        "store_memory_emotional_intensity_key",
                        policy.store_memory_emotional_intensity_key,
                    ),
                    policy.store_memory_related_character_ids_key: getattr(
                        npc_rule_config,
                        "store_memory_related_character_ids_key",
                        policy.store_memory_related_character_ids_key,
                    ),
                    policy.store_memory_location_id_key: getattr(
                        npc_rule_config,
                        "store_memory_location_id_key",
                        policy.store_memory_location_id_key,
                    ),
                    policy.store_memory_tags_key: getattr(
                        npc_rule_config,
                        "store_memory_tags_key",
                        policy.store_memory_tags_key,
                    ),
                },
            ),
            EffectApplyContract(
                effect_type_key=npc_effect_type_key,
                effect_type=getattr(
                    npc_rule_config,
                    "record_world_change_effect_type",
                    policy.record_world_change_effect_type,
                ),
                handler_effect_type=policy.record_world_change_effect_type,
                field_keys={
                    policy.record_world_change_description_key: getattr(
                        npc_rule_config,
                        "record_world_change_description_key",
                        policy.record_world_change_description_key,
                    ),
                    policy.record_world_change_source_key: getattr(
                        npc_rule_config,
                        "record_world_change_source_key",
                        policy.record_world_change_source_key,
                    ),
                    policy.record_world_change_payload_key: getattr(
                        npc_rule_config,
                        "record_world_change_payload_key",
                        policy.record_world_change_payload_key,
                    ),
                },
            ),
        )
        return replace(policy, extra_effect_contracts=(*policy.extra_effect_contracts, *npc_contracts))

    def npc_world_change_effect_parts(
        self,
        effect: Dict[str, Any],
        npc_rule_config: Optional[Any] = None,
    ) -> Optional[Tuple[str, str, Dict[str, Any], Optional[Any]]]:
        if self.is_world_change_effect(effect):
            return (
                self.effect_description(effect),
                self.effect_source(effect),
                self.effect_payload(effect),
                None,
            )
        if npc_rule_config is None:
            return None

        effect_type_key = getattr(npc_rule_config, "effect_type_key", self.effect_type_key)
        effect_type = getattr(npc_rule_config, "record_world_change_effect_type", self.world_change_effect_type)
        if effect.get(effect_type_key) != effect_type:
            return None

        payload_key = getattr(npc_rule_config, "record_world_change_payload_key", self.world_change_payload_key)
        payload = effect.get(payload_key) or {}
        if not isinstance(payload, dict):
            payload = {}
        return (
            effect.get(getattr(
                npc_rule_config,
                "record_world_change_description_key",
                self.world_change_description_key,
            ), ""),
            effect.get(getattr(
                npc_rule_config,
                "record_world_change_source_key",
                self.world_change_source_key,
            ), self.npc_fact_source_fallback),
            payload,
            npc_rule_config,
        )

    def clock_description(
        self,
        formatted_world_time: str,
        world_time: Dict[str, Any],
        tick_index: int,
        trigger: str,
    ) -> str:
        return self.clock_description_template.format(
            world_time=formatted_world_time,
            tick_index=tick_index,
            trigger=trigger,
            day=world_time.get("day", ""),
            hour=world_time.get("hour", ""),
            minute=world_time.get("minute", ""),
        )


@dataclass(frozen=True)
class NPCPlannerRuleConfig:
    default_goal: str = "rest"
    fallback_actor_name: str = "NPC"
    # An NPC the player is currently talking to must not wander off mid-conversation.
    respect_player_conversation: bool = True
    conversation_stationary_templates: Tuple[str, ...] = (
        "{actor} 留在原地，继续和你说话。",
        "{actor} 没有走开，注意力仍在你身上。",
    )
    move_action: str = "npc_move"
    investigate_action: str = "npc_investigate_claim"
    claim_investigation_action: str = "npc_investigate_claim"
    incident_progression_action: str = "npc_advance_incident"
    help_debt_approach_action: str = "npc_approach_player"
    help_debt_repayment_action: str = "npc_repay_help"
    help_player_action: str = "npc_help_player"
    pursue_goal_action: str = "npc_pursue_goal"
    rest_action: str = "npc_rest"
    autonomous_event_kind: str = "npc_autonomous_action"
    effect_type_key: str = "type"
    update_character_location_effect_type: str = "update_character_location"
    update_character_location_character_id_key: str = "character_id"
    update_character_location_target_location_id_key: str = "target_location_id"
    update_character_location_reason_key: str = "reason"
    process_interaction_effect_type: str = "process_interaction"
    process_interaction_source_id_key: str = "source_id"
    process_interaction_target_id_key: str = "target_id"
    process_interaction_positive_key: str = "positive"
    process_interaction_intensity_key: str = "intensity"
    process_interaction_description_key: str = "description"
    save_character_state_effect_type: str = "save_character_state"
    save_character_state_character_id_key: str = "character_id"
    save_character_state_current_goals_key: str = "current_goals"
    save_character_state_last_action_key: str = "last_action"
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
    payload_kind_key: str = "kind"
    payload_action_key: str = "action"
    payload_tick_index_key: str = "tick_index"
    payload_world_time_key: str = "world_time"
    payload_goal_key: str = "goal"
    payload_location_id_key: str = "location_id"
    payload_causality_key: str = "causality"
    payload_active_claims_key: str = "active_claims"
    payload_active_incidents_key: str = "active_incidents"
    claim_payload_key: str = "claim"
    claim_payload_reason_key: str = "reason"
    incident_payload_key: str = "incident"
    incident_payload_reason_key: str = "reason"
    help_debt_payload_key: str = "help_debt"
    help_debt_payload_reason_key: str = "reason"
    help_debt_payload_outcome_key: str = "outcome"
    trace_actor_id_key: str = "actor_id"
    trace_tick_index_key: str = "tick_index"
    trace_status_key: str = "status"
    claim_investigations_key: str = "investigations"
    claim_last_investigated_by_key: str = "last_investigated_by"
    claim_last_investigated_tick_key: str = "last_investigated_tick"
    incident_progressions_key: str = "progressions"
    incident_last_advanced_by_key: str = "last_advanced_by"
    incident_last_advanced_tick_key: str = "last_advanced_tick"
    help_debt_followups_key: str = "followups"
    help_debt_last_followed_up_by_key: str = "last_followed_up_by"
    help_debt_last_followed_up_tick_key: str = "last_followed_up_tick"
    help_debt_repaid_tick_key: str = "repaid_tick"
    move_reason: str = "npc_planner"
    default_memory_type: str = "episodic"
    default_memory_tags_template: Tuple[str, ...] = ("simulation", "npc_action", "{action_type}")
    claim_investigation_reason: str = "claim_investigation"
    claim_investigation_status: str = "investigating"
    claim_investigation_memory_tags_template: Tuple[str, ...] = (
        "simulation",
        "npc_action",
        "{action_type}",
        "claim",
        "{claim_id}",
    )
    incident_progression_reason: str = "incident_progression"
    incident_progression_status: str = "advanced"
    incident_progression_memory_tags_template: Tuple[str, ...] = (
        "simulation",
        "npc_action",
        "{action_type}",
        "incident",
        "{incident_id}",
    )
    help_debt_followup_reason: str = "help_debt_followup"
    help_debt_approaching_outcome: str = "approaching"
    help_debt_repaid_outcome: str = "repaid"
    help_debt_memory_tags_template: Tuple[str, ...] = (
        "simulation",
        "npc_action",
        "help_debt",
        "{debt_id}",
    )
    memory_importance: float = 0.45
    memory_emotional_intensity: float = 0.25
    claim_investigation_enabled: bool = True
    claim_investigation_cooldown_ticks: int = 3
    claim_investigation_history_limit: int = 5
    claim_investigation_memory_importance: float = 0.65
    claim_investigation_emotional_intensity: float = 0.45
    incident_progression_enabled: bool = True
    incident_progression_cooldown_ticks: int = 3
    incident_progression_history_limit: int = 5
    incident_progression_memory_importance: float = 0.6
    incident_progression_emotional_intensity: float = 0.4
    help_debt_followup_enabled: bool = True
    help_debt_followup_cooldown_ticks: int = 3
    help_debt_followup_history_limit: int = 5
    help_debt_memory_importance: float = 0.7
    help_debt_emotional_intensity: float = 0.55
    help_debt_interaction_intensity: float = 0.2
    help_debt_player_id: str = dataclass_field(default_factory=RuntimeConfig.get_default_user_id)
    seek_player_keywords: Tuple[str, ...] = (
        "seek", "find player", "help player", "look for", "search for", "meet", "approach",
        "寻找", "尋找", "找玩家", "找到", "帮助玩家", "幫助玩家", "投奔", "求见", "求見", "会面", "會面",
    )
    avoid_keywords: Tuple[str, ...] = (
        "avoid", "hide", "flee", "escape", "stay away", "keep away", "evade", "lay low",
        "躲", "躲避", "躲开", "躲開", "避开", "避開", "回避", "逃", "逃走", "逃离", "逃離", "远离", "遠離",
    )
    investigate_keywords: Tuple[str, ...] = (
        "claim", "investigate", "verify", "look into", "check", "inquire", "ask around", "confirm",
        "调查", "調查", "查明", "查证", "查證", "核实", "核實", "打听", "打聽", "追查", "求证", "求證",
    )
    help_keywords: Tuple[str, ...] = (
        "help", "assist", "aid", "support", "repay", "return the favor",
        "帮助", "幫助", "帮忙", "幫忙", "协助", "協助", "支援", "报答", "報答", "还人情", "還人情",
    )
    move_description_template: str = "{actor_name} moves toward {target_name} to pursue: {goal}."
    stationary_description_template: str = "{actor_name} keeps working on: {goal}."
    claim_investigation_description_template: str = (
        "{actor_name} investigates a claim about {subject_name}: {claim_content}"
    )
    incident_progression_description_template: str = (
        "{actor_name} pushes the incident forward: {incident_title} - {incident_description}"
    )
    help_debt_approach_description_template: str = (
        "{actor_name} heads toward {target_name} to repay the player's help: {debt_reason}"
    )
    help_debt_repayment_description_template: str = (
        "{actor_name} repays the player's earlier help: {debt_reason}"
    )

    def default_memory_tags(self, action_type: str) -> List[str]:
        return self.render_tags(self.default_memory_tags_template, action_type=action_type)

    def claim_investigation_memory_tags(self, action_type: str, claim: Dict[str, Any]) -> List[str]:
        return self.render_tags(
            self.claim_investigation_memory_tags_template,
            action_type=action_type,
            claim_id=claim.get("id"),
        )

    def incident_progression_memory_tags(self, action_type: str, incident: Dict[str, Any]) -> List[str]:
        return self.render_tags(
            self.incident_progression_memory_tags_template,
            action_type=action_type,
            incident_id=incident.get("id"),
        )

    def help_debt_memory_tags(self, help_debt: Dict[str, Any]) -> List[str]:
        return self.render_tags(
            self.help_debt_memory_tags_template,
            debt_id=help_debt.get("id"),
        )

    def render_tags(self, template: Tuple[str, ...], **values: Any) -> List[str]:
        tags: List[str] = []
        normalized_values = {
            key: "" if value is None else str(value)
            for key, value in values.items()
        }
        for tag in template:
            try:
                rendered = tag.format(**normalized_values)
            except (KeyError, ValueError):
                rendered = tag
            if rendered:
                tags.append(rendered)
        return tags


@dataclass
class NPCPlanningContext:
    session_id: str
    tick_index: int
    world_time: Dict[str, Any]
    world_service: Any
    character_service: Any
    causality_state: Optional[Dict[str, Any]]
    actor: Any
    actor_id: str
    actor_name: str
    current_location_id: Optional[str]
    session_location_id: Optional[str]
    goals: List[str]
    goal: str
    engaged_character_id: Optional[str] = None


NPCPlanningStrategy = Callable[[NPCPlanningContext], Awaitable[Optional[List[Dict[str, Any]]]]]


class NPCPlanner:
    """Rule-first NPC planner that emits intent-level effects, not prose turns."""

    def __init__(
        self,
        rule_config: Optional[NPCPlannerRuleConfig] = None,
        strategies: Optional[List[NPCPlanningStrategy]] = None,
    ):
        self.rule_config = rule_config or NPCPlannerRuleConfig()
        self.strategies = strategies or [
            self._plan_claim_investigation,
            self._plan_help_debt_followup,
            self._plan_incident_progression,
            self._plan_goal_action,
        ]

    def select_actor(
        self,
        characters: List[Any],
        tick_index: int,
        engaged_character_id: Optional[str] = None,
    ) -> Any:
        """Round-robin the acting NPC so every character gets ticks in turn.

        When the player is mid-conversation, hand the tick to someone else if
        anyone is available, so the world still moves without yanking the
        conversation partner away.
        """
        candidate = characters[(tick_index - 1) % len(characters)]
        if not (self.rule_config.respect_player_conversation and engaged_character_id):
            return candidate
        if self._actor_id(candidate) != engaged_character_id:
            return candidate

        for offset in range(1, len(characters)):
            alternative = characters[(tick_index - 1 + offset) % len(characters)]
            if self._actor_id(alternative) != engaged_character_id:
                return alternative
        # Engaged NPC is the only character present; _plan_goal_action keeps it put.
        return candidate

    @staticmethod
    def _actor_id(actor: Any) -> Optional[str]:
        return actor.get("id") if isinstance(actor, dict) else getattr(actor, "id", None)

    async def plan_tick(
        self,
        session_id: str,
        tick_index: int,
        world_time: Dict[str, Any],
        world_service: Any,
        character_service: Any,
        causality_state: Optional[Dict[str, Any]] = None,
        engaged_character_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        characters = self._session_characters(character_service, session_id)
        if not characters:
            return []

        actor = self.select_actor(
            characters,
            tick_index,
            engaged_character_id=engaged_character_id,
        )
        actor_id = actor.get("id") if isinstance(actor, dict) else getattr(actor, "id", None)
        if not actor_id:
            return []

        actor_name = self._name(actor)
        actor_location_id = self._location_id(actor)
        session_location_id = self._session_location_id(character_service, world_service, session_id)
        current_location_id = actor_location_id or session_location_id
        state = self._character_state(character_service, actor_id, session_id)
        goals = list(getattr(state, "current_goals", None) or [])
        goal = goals[0] if goals else self.rule_config.default_goal

        context = NPCPlanningContext(
            session_id=session_id,
            tick_index=tick_index,
            world_time=world_time,
            world_service=world_service,
            character_service=character_service,
            causality_state=causality_state,
            actor=actor,
            actor_id=actor_id,
            actor_name=actor_name,
            current_location_id=current_location_id,
            session_location_id=session_location_id,
            goals=goals,
            goal=goal,
            engaged_character_id=engaged_character_id,
        )
        for strategy in self.strategies:
            effects = await strategy(context)
            if effects is not None:
                return effects
        return []

    async def _plan_claim_investigation(
        self,
        context: NPCPlanningContext,
    ) -> Optional[List[Dict[str, Any]]]:
        claim = self._claim_to_investigate(
            context.causality_state,
            context.actor_id,
            context.tick_index,
        )
        if claim:
            description = self._render_claim_investigation_description(context.actor_name, claim)
            self._mark_claim_investigation(claim, context.actor_id, context.tick_index)
            return self._build_action_effects(
                actor_id=context.actor_id,
                description=description,
                goals=context.goals,
                action_type=self.rule_config.claim_investigation_action,
                target_location_id=context.current_location_id,
                tick_index=context.tick_index,
                world_time=context.world_time,
                goal=claim.get("content") or context.goal,
                causality_state=context.causality_state,
                memory_importance=self.rule_config.claim_investigation_memory_importance,
                emotional_intensity=self.rule_config.claim_investigation_emotional_intensity,
                memory_tags=self.rule_config.claim_investigation_memory_tags(
                    self.rule_config.claim_investigation_action,
                    claim,
                ),
                extra_payload={
                    self.rule_config.claim_payload_key: deepcopy(claim),
                    self.rule_config.claim_payload_reason_key: self.rule_config.claim_investigation_reason,
                },
            )
        return None

    async def _plan_help_debt_followup(
        self,
        context: NPCPlanningContext,
    ) -> Optional[List[Dict[str, Any]]]:
        help_debt = self._help_debt_to_follow_up(
            context.causality_state,
            context.actor_id,
            context.tick_index,
        )
        if help_debt:
            should_move_to_player = bool(
                context.session_location_id
                and context.session_location_id != context.current_location_id
            )
            target_location_id = context.session_location_id if should_move_to_player else context.current_location_id
            target_name = (
                await self._location_name(context.world_service, context.session_id, target_location_id)
                if target_location_id
                else ""
            )
            outcome = (
                self.rule_config.help_debt_approaching_outcome
                if should_move_to_player
                else self.rule_config.help_debt_repaid_outcome
            )
            description = (
                self._render_help_debt_approach_description(context.actor_name, target_name, help_debt)
                if should_move_to_player
                else self._render_help_debt_repayment_description(context.actor_name, help_debt)
            )
            self._mark_help_debt_followup(help_debt, context.actor_id, context.tick_index, outcome)
            effects: List[Dict[str, Any]] = []
            if should_move_to_player and target_location_id:
                effects.append({
                    self.rule_config.effect_type_key: self.rule_config.update_character_location_effect_type,
                    self.rule_config.update_character_location_character_id_key: context.actor_id,
                    self.rule_config.update_character_location_target_location_id_key: target_location_id,
                    self.rule_config.update_character_location_reason_key: self.rule_config.help_debt_followup_reason,
                })
            else:
                effects.append({
                    self.rule_config.effect_type_key: self.rule_config.process_interaction_effect_type,
                    self.rule_config.process_interaction_source_id_key: context.actor_id,
                    self.rule_config.process_interaction_target_id_key: self.rule_config.help_debt_player_id,
                    self.rule_config.process_interaction_positive_key: True,
                    self.rule_config.process_interaction_intensity_key: (
                        self.rule_config.help_debt_interaction_intensity
                    ),
                    self.rule_config.process_interaction_description_key: description,
                })
            effects.extend(self._build_action_effects(
                actor_id=context.actor_id,
                description=description,
                goals=context.goals,
                action_type=(
                    self.rule_config.help_debt_approach_action
                    if should_move_to_player
                    else self.rule_config.help_debt_repayment_action
                ),
                target_location_id=target_location_id,
                tick_index=context.tick_index,
                world_time=context.world_time,
                goal=help_debt.get("reason") or context.goal,
                causality_state=context.causality_state,
                memory_importance=self.rule_config.help_debt_memory_importance,
                emotional_intensity=self.rule_config.help_debt_emotional_intensity,
                memory_tags=self.rule_config.help_debt_memory_tags(help_debt),
                memory_related_character_ids=[self.rule_config.help_debt_player_id],
                extra_payload={
                    self.rule_config.help_debt_payload_key: deepcopy(help_debt),
                    self.rule_config.help_debt_payload_reason_key: self.rule_config.help_debt_followup_reason,
                    self.rule_config.help_debt_payload_outcome_key: outcome,
                },
            ))
            return effects
        return None

    async def _plan_incident_progression(
        self,
        context: NPCPlanningContext,
    ) -> Optional[List[Dict[str, Any]]]:
        incident = self._incident_to_advance(
            context.causality_state,
            context.actor_id,
            context.current_location_id,
            context.tick_index,
        )
        if incident:
            description = self._render_incident_progression_description(context.actor_name, incident)
            self._mark_incident_progression(incident, context.actor_id, context.tick_index)
            return self._build_action_effects(
                actor_id=context.actor_id,
                description=description,
                goals=context.goals,
                action_type=self.rule_config.incident_progression_action,
                target_location_id=context.current_location_id,
                tick_index=context.tick_index,
                world_time=context.world_time,
                goal=incident.get("title") or context.goal,
                causality_state=context.causality_state,
                memory_importance=self.rule_config.incident_progression_memory_importance,
                emotional_intensity=self.rule_config.incident_progression_emotional_intensity,
                memory_tags=self.rule_config.incident_progression_memory_tags(
                    self.rule_config.incident_progression_action,
                    incident,
                ),
                extra_payload={
                    self.rule_config.incident_payload_key: deepcopy(incident),
                    self.rule_config.incident_payload_reason_key: self.rule_config.incident_progression_reason,
                },
            )
        return None

    async def _plan_goal_action(
        self,
        context: NPCPlanningContext,
    ) -> Optional[List[Dict[str, Any]]]:
        target_location_id = await self._choose_destination(
            session_id=context.session_id,
            tick_index=context.tick_index,
            goal=context.goal,
            actor_location_id=context.current_location_id,
            session_location_id=context.session_location_id,
            world_service=context.world_service,
        )
        action_type = self._intent_for_goal(
            context.goal,
            target_location_id,
            context.current_location_id,
            context.session_location_id,
        )

        # Never relocate the NPC the player is mid-conversation with.
        engaged = (
            self.rule_config.respect_player_conversation
            and context.engaged_character_id
            and context.engaged_character_id == context.actor_id
        )

        if engaged:
            description = self._render_conversation_stationary_description(context.actor_name, context.tick_index)
            target_location_id = context.current_location_id
            effects = []
        elif target_location_id and target_location_id != context.current_location_id:
            target_name = await self._location_name(context.world_service, context.session_id, target_location_id)
            description = self._render_move_description(context.actor_name, target_name, context.goal)
            effects = [{
                self.rule_config.effect_type_key: self.rule_config.update_character_location_effect_type,
                self.rule_config.update_character_location_character_id_key: context.actor_id,
                self.rule_config.update_character_location_target_location_id_key: target_location_id,
                self.rule_config.update_character_location_reason_key: self.rule_config.move_reason,
            }]
        else:
            description = self._render_stationary_description(context.actor_name, context.goal)
            target_location_id = context.current_location_id
            effects = []

        effects.extend(self._build_action_effects(
            actor_id=context.actor_id,
            description=description,
            goals=context.goals,
            action_type=action_type,
            target_location_id=target_location_id,
            tick_index=context.tick_index,
            world_time=context.world_time,
            goal=context.goal,
            causality_state=context.causality_state,
        ))
        return effects

    def _build_action_effects(
        self,
        actor_id: str,
        description: str,
        goals: List[str],
        action_type: str,
        target_location_id: Optional[str],
        tick_index: int,
        world_time: Dict[str, Any],
        goal: str,
        causality_state: Optional[Dict[str, Any]],
        memory_importance: Optional[float] = None,
        emotional_intensity: Optional[float] = None,
        memory_tags: Optional[List[Optional[str]]] = None,
        memory_related_character_ids: Optional[List[str]] = None,
        extra_payload: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        payload = {
            self.rule_config.payload_kind_key: self.rule_config.autonomous_event_kind,
            self.rule_config.payload_action_key: action_type,
            self.rule_config.payload_tick_index_key: tick_index,
            self.rule_config.payload_world_time_key: world_time,
            self.rule_config.payload_goal_key: goal,
            self.rule_config.payload_location_id_key: target_location_id,
            self.rule_config.payload_causality_key: {
                self.rule_config.payload_active_claims_key: len(self._active_claims(causality_state)),
                self.rule_config.payload_active_incidents_key: len(self._active_incidents(causality_state)),
            },
        }
        if extra_payload:
            payload.update(extra_payload)

        tags = memory_tags or self.rule_config.default_memory_tags(action_type)
        return [
            {
                self.rule_config.effect_type_key: self.rule_config.save_character_state_effect_type,
                self.rule_config.save_character_state_character_id_key: actor_id,
                self.rule_config.save_character_state_current_goals_key: goals,
                self.rule_config.save_character_state_last_action_key: description,
            },
            {
                self.rule_config.effect_type_key: self.rule_config.store_memory_effect_type,
                self.rule_config.store_memory_character_id_key: actor_id,
                self.rule_config.store_memory_content_key: description,
                self.rule_config.store_memory_type_key: self.rule_config.default_memory_type,
                self.rule_config.store_memory_importance_key: (
                    memory_importance if memory_importance is not None else self.rule_config.memory_importance
                ),
                self.rule_config.store_memory_emotional_intensity_key: (
                    emotional_intensity
                    if emotional_intensity is not None
                    else self.rule_config.memory_emotional_intensity
                ),
                self.rule_config.store_memory_related_character_ids_key: memory_related_character_ids,
                self.rule_config.store_memory_location_id_key: target_location_id,
                self.rule_config.store_memory_tags_key: [tag for tag in tags if tag],
            },
            {
                self.rule_config.effect_type_key: self.rule_config.record_world_change_effect_type,
                self.rule_config.record_world_change_description_key: description,
                self.rule_config.record_world_change_source_key: actor_id,
                self.rule_config.record_world_change_payload_key: payload,
            },
        ]

    def _session_characters(self, character_service: Any, session_id: str) -> List[Any]:
        db = getattr(character_service, "db", None)
        if not db or not hasattr(db, "get_session_characters"):
            return []
        try:
            characters = list(db.get_session_characters(session_id) or [])
        except Exception:
            return []
        return [
            character
            for character in characters
            if not bool(getattr(character, "is_player", False))
        ]

    def _character_state(self, character_service: Any, character_id: str, session_id: str) -> Any:
        if hasattr(character_service, "get_character_state"):
            try:
                state = character_service.get_character_state(character_id, session_id)
                if state:
                    return state
            except Exception:
                pass

        db = getattr(character_service, "db", None)
        if db and hasattr(db, "get_character_state"):
            try:
                return db.get_character_state(character_id, session_id)
            except Exception:
                return None
        return None

    def _session_location_id(self, character_service: Any, world_service: Any, session_id: str) -> Optional[str]:
        db = getattr(world_service, "db", None) or getattr(character_service, "db", None)
        if not db or not hasattr(db, "get_game_session"):
            return None
        try:
            session = db.get_game_session(session_id)
            return getattr(session, "current_location_id", None) if session else None
        except Exception:
            return None

    async def _choose_destination(
        self,
        session_id: str,
        tick_index: int,
        goal: str,
        actor_location_id: Optional[str],
        session_location_id: Optional[str],
        world_service: Any,
    ) -> Optional[str]:
        goal_lower = str(goal).lower()
        if self._matches_any(goal_lower, self.rule_config.seek_player_keywords):
            if session_location_id and session_location_id != actor_location_id:
                return session_location_id

        location = await self._safe_get_location(world_service, session_id, actor_location_id)
        connections = list(getattr(location, "connections", []) or [])
        if not connections:
            return None

        if self._matches_any(goal_lower, self.rule_config.avoid_keywords):
            return connections[-1]
        return connections[(tick_index - 1) % len(connections)]

    async def _safe_get_location(self, world_service: Any, session_id: str, location_id: Optional[str]) -> Any:
        if not location_id or not hasattr(world_service, "get_location"):
            return None
        try:
            return await world_service.get_location(session_id, location_id)
        except Exception:
            return None

    async def _location_name(self, world_service: Any, session_id: str, location_id: str) -> str:
        location = await self._safe_get_location(world_service, session_id, location_id)
        return getattr(location, "name", None) or location_id

    def _intent_for_goal(
        self,
        goal: str,
        target_location_id: Optional[str],
        current_location_id: Optional[str],
        session_location_id: Optional[str],
    ) -> str:
        goal_lower = str(goal).lower()
        if target_location_id and target_location_id != current_location_id:
            return self.rule_config.move_action
        if self._matches_any(goal_lower, self.rule_config.investigate_keywords):
            return self.rule_config.investigate_action
        if session_location_id and self._matches_any(goal_lower, self.rule_config.help_keywords):
            return self.rule_config.help_player_action
        return self.rule_config.pursue_goal_action if goal else self.rule_config.rest_action

    def _name(self, character: Any) -> str:
        if isinstance(character, dict):
            return character.get("name") or character.get("id") or self.rule_config.fallback_actor_name
        return getattr(character, "name", None) or getattr(character, "id", None) or self.rule_config.fallback_actor_name

    def _location_id(self, character: Any) -> Optional[str]:
        if isinstance(character, dict):
            return character.get("current_location_id")
        return getattr(character, "current_location_id", None)

    def _claim_to_investigate(
        self,
        causality_state: Optional[Dict[str, Any]],
        actor_id: str,
        tick_index: int,
    ) -> Optional[Dict[str, Any]]:
        if not self.rule_config.claim_investigation_enabled:
            return None
        for claim in self._active_claims(causality_state):
            if claim.get("listener_id") != actor_id:
                continue
            if self._claim_investigation_due(claim, actor_id, tick_index):
                return claim
        return None

    def _claim_investigation_due(self, claim: Dict[str, Any], actor_id: str, tick_index: int) -> bool:
        cooldown = max(0, int(self.rule_config.claim_investigation_cooldown_ticks))
        for investigation in reversed(list(claim.get(self.rule_config.claim_investigations_key) or [])):
            if investigation.get(self.rule_config.trace_actor_id_key) != actor_id:
                continue
            last_tick = int(investigation.get(self.rule_config.trace_tick_index_key) or 0)
            return tick_index - last_tick >= cooldown
        return True

    def _mark_claim_investigation(self, claim: Dict[str, Any], actor_id: str, tick_index: int) -> None:
        investigation = {
            self.rule_config.trace_actor_id_key: actor_id,
            self.rule_config.trace_tick_index_key: tick_index,
            self.rule_config.trace_status_key: self.rule_config.claim_investigation_status,
        }
        investigations = list(claim.get(self.rule_config.claim_investigations_key) or [])
        investigations.append(investigation)
        limit = max(1, int(self.rule_config.claim_investigation_history_limit))
        claim[self.rule_config.claim_investigations_key] = investigations[-limit:]
        claim[self.rule_config.claim_last_investigated_by_key] = actor_id
        claim[self.rule_config.claim_last_investigated_tick_key] = tick_index

    def _active_claims(self, causality_state: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
        if not isinstance(causality_state, dict):
            return []
        return [
            claim
            for claim in causality_state.get("claims") or []
            if isinstance(claim, dict) and claim.get("status", "active") == "active"
        ]

    def _active_incidents(self, causality_state: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
        if not isinstance(causality_state, dict):
            return []
        return [
            incident
            for incident in causality_state.get("incidents") or []
            if isinstance(incident, dict) and incident.get("status", "active") == "active"
        ]

    def _due_help_debts(self, causality_state: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
        if not isinstance(causality_state, dict):
            return []
        turn_count = int(causality_state.get("turn_count") or 0)
        return [
            debt
            for debt in causality_state.get("help_debts") or []
            if (
                isinstance(debt, dict)
                and debt.get("status", "pending") == "pending"
                and int(debt.get("trigger_turn") or 0) <= turn_count
            )
        ]

    def _help_debt_to_follow_up(
        self,
        causality_state: Optional[Dict[str, Any]],
        actor_id: str,
        tick_index: int,
    ) -> Optional[Dict[str, Any]]:
        if not self.rule_config.help_debt_followup_enabled:
            return None
        for debt in self._due_help_debts(causality_state):
            if debt.get("character_id") != actor_id:
                continue
            if self._help_debt_followup_due(debt, actor_id, tick_index):
                return debt
        return None

    def _help_debt_followup_due(self, debt: Dict[str, Any], actor_id: str, tick_index: int) -> bool:
        cooldown = max(0, int(self.rule_config.help_debt_followup_cooldown_ticks))
        for followup in reversed(list(debt.get(self.rule_config.help_debt_followups_key) or [])):
            if followup.get(self.rule_config.trace_actor_id_key) != actor_id:
                continue
            last_tick = int(followup.get(self.rule_config.trace_tick_index_key) or 0)
            return tick_index - last_tick >= cooldown
        return True

    def _mark_help_debt_followup(
        self,
        debt: Dict[str, Any],
        actor_id: str,
        tick_index: int,
        outcome: str,
    ) -> None:
        followup = {
            self.rule_config.trace_actor_id_key: actor_id,
            self.rule_config.trace_tick_index_key: tick_index,
            self.rule_config.trace_status_key: outcome,
        }
        followups = list(debt.get(self.rule_config.help_debt_followups_key) or [])
        followups.append(followup)
        limit = max(1, int(self.rule_config.help_debt_followup_history_limit))
        debt[self.rule_config.help_debt_followups_key] = followups[-limit:]
        debt[self.rule_config.help_debt_last_followed_up_by_key] = actor_id
        debt[self.rule_config.help_debt_last_followed_up_tick_key] = tick_index
        if outcome == self.rule_config.help_debt_repaid_outcome:
            debt["status"] = self.rule_config.help_debt_repaid_outcome
            debt[self.rule_config.help_debt_repaid_tick_key] = tick_index

    def _incident_to_advance(
        self,
        causality_state: Optional[Dict[str, Any]],
        actor_id: str,
        actor_location_id: Optional[str],
        tick_index: int,
    ) -> Optional[Dict[str, Any]]:
        if not self.rule_config.incident_progression_enabled:
            return None
        for incident in self._active_incidents(causality_state):
            if not self._incident_relevant_to_actor(incident, actor_id, actor_location_id):
                continue
            if self._incident_progression_due(incident, actor_id, tick_index):
                return incident
        return None

    def _incident_relevant_to_actor(
        self,
        incident: Dict[str, Any],
        actor_id: str,
        actor_location_id: Optional[str],
    ) -> bool:
        involved = set(incident.get("involved_character_ids") or [])
        if actor_id in involved:
            return True
        return bool(actor_location_id and incident.get("location_id") == actor_location_id)

    def _incident_progression_due(self, incident: Dict[str, Any], actor_id: str, tick_index: int) -> bool:
        cooldown = max(0, int(self.rule_config.incident_progression_cooldown_ticks))
        for progression in reversed(list(incident.get(self.rule_config.incident_progressions_key) or [])):
            if progression.get(self.rule_config.trace_actor_id_key) != actor_id:
                continue
            last_tick = int(progression.get(self.rule_config.trace_tick_index_key) or 0)
            return tick_index - last_tick >= cooldown
        return True

    def _mark_incident_progression(self, incident: Dict[str, Any], actor_id: str, tick_index: int) -> None:
        progression = {
            self.rule_config.trace_actor_id_key: actor_id,
            self.rule_config.trace_tick_index_key: tick_index,
            self.rule_config.trace_status_key: self.rule_config.incident_progression_status,
        }
        progressions = list(incident.get(self.rule_config.incident_progressions_key) or [])
        progressions.append(progression)
        limit = max(1, int(self.rule_config.incident_progression_history_limit))
        incident[self.rule_config.incident_progressions_key] = progressions[-limit:]
        incident[self.rule_config.incident_last_advanced_by_key] = actor_id
        incident[self.rule_config.incident_last_advanced_tick_key] = tick_index

    def _matches_any(self, text: str, keywords: Tuple[str, ...]) -> bool:
        return any(token and token.lower() in text for token in keywords)

    def _render_move_description(self, actor_name: str, target_name: str, goal: str) -> str:
        return self._render_template(
            self.rule_config.move_description_template,
            actor_name=actor_name,
            target_name=target_name,
            goal=goal,
        )

    def _render_stationary_description(self, actor_name: str, goal: str) -> str:
        return self._render_template(
            self.rule_config.stationary_description_template,
            actor_name=actor_name,
            target_name="",
            goal=goal,
        )

    def _render_conversation_stationary_description(self, actor_name: str, tick_index: int) -> str:
        templates = self.rule_config.conversation_stationary_templates
        if not templates:
            return self._render_stationary_description(actor_name, self.rule_config.default_goal)
        template = templates[(max(tick_index, 1) - 1) % len(templates)]
        return self._render_template(template, actor_name=actor_name, target_name="", goal="")

    def _render_claim_investigation_description(self, actor_name: str, claim: Dict[str, Any]) -> str:
        return self._render_template(
            self.rule_config.claim_investigation_description_template,
            actor_name=actor_name,
            target_name="",
            goal=claim.get("content", ""),
            subject_name=claim.get("subject_name") or claim.get("subject_character_id") or "unknown",
            claim_content=claim.get("content", ""),
        )

    def _render_incident_progression_description(self, actor_name: str, incident: Dict[str, Any]) -> str:
        return self._render_template(
            self.rule_config.incident_progression_description_template,
            actor_name=actor_name,
            target_name="",
            goal=incident.get("title", ""),
            incident_title=incident.get("title") or incident.get("id") or "incident",
            incident_description=incident.get("description", ""),
        )

    def _render_help_debt_approach_description(
        self,
        actor_name: str,
        target_name: str,
        debt: Dict[str, Any],
    ) -> str:
        return self._render_template(
            self.rule_config.help_debt_approach_description_template,
            actor_name=actor_name,
            target_name=target_name,
            goal=debt.get("reason", ""),
            debt_reason=debt.get("reason", ""),
        )

    def _render_help_debt_repayment_description(self, actor_name: str, debt: Dict[str, Any]) -> str:
        return self._render_template(
            self.rule_config.help_debt_repayment_description_template,
            actor_name=actor_name,
            target_name="",
            goal=debt.get("reason", ""),
            debt_reason=debt.get("reason", ""),
        )

    def _render_template(self, template: str, **values: str) -> str:
        try:
            return template.format(**values)
        except (KeyError, ValueError):
            return NPCPlannerRuleConfig().stationary_description_template.format(
                actor_name=values.get("actor_name", self.rule_config.fallback_actor_name),
                goal=values.get("goal", self.rule_config.default_goal),
            )


class SimulationPipeline:
    """Advances offscreen world simulation and commits effects through EffectApplier."""

    def __init__(
        self,
        effect_applier: Optional[Any] = None,
        npc_planner: Optional[NPCPlanner] = None,
        causality_service: Optional[CausalityService] = None,
        pipeline_policy: Optional[SimulationPipelinePolicy] = None,
    ):
        self.effect_applier = effect_applier
        self.npc_planner = npc_planner or NPCPlanner()
        self.causality_service = causality_service or CausalityService()
        self.pipeline_policy = pipeline_policy or SimulationPipelinePolicy()

    async def advance_one_tick(
        self,
        session_id: str,
        world_service: Any,
        character_service: Any,
        event_log_service: Any = None,
        wall_clock_now: Optional[datetime] = None,
        trigger: str = "manual",
        commit: bool = True,
    ) -> SimulationResult:
        return await self.advance_until(
            session_id=session_id,
            wall_clock_now=wall_clock_now or utc_now(),
            trigger=trigger,
            world_service=world_service,
            character_service=character_service,
            event_log_service=event_log_service,
            force_ticks=1,
            commit=commit,
        )

    async def advance_due_ticks(
        self,
        session_id: str,
        wall_clock_now: Optional[datetime],
        trigger: str,
        world_service: Any,
        character_service: Any,
        event_log_service: Any = None,
        commit: bool = True,
    ) -> SimulationResult:
        return await self.advance_until(
            session_id=session_id,
            wall_clock_now=wall_clock_now or utc_now(),
            trigger=trigger,
            world_service=world_service,
            character_service=character_service,
            event_log_service=event_log_service,
            force_ticks=None,
            commit=commit,
        )

    async def advance_until(
        self,
        session_id: str,
        wall_clock_now: datetime,
        trigger: str,
        world_service: Any,
        character_service: Any,
        event_log_service: Any = None,
        force_ticks: Optional[int] = None,
        commit: bool = True,
        engaged_character_id: Optional[str] = None,
    ) -> SimulationResult:
        db = self._resolve_db(world_service, character_service)
        if not db or not hasattr(db, "get_game_session") or not db.get_game_session(session_id):
            return SimulationResult(session_id=session_id, trigger=trigger)

        metadata = self._session_metadata(db, session_id)
        # The caller's live intent wins; otherwise fall back to the marker persisted
        # last turn, which is what keeps idle heartbeat ticks from stealing the NPC.
        if engaged_character_id is None:
            engaged_character_id = self._persisted_engaged_character_id(metadata)
        clock = SessionClock.from_metadata(
            session_id=session_id,
            metadata=metadata,
            world_time=self._current_world_time(world_service, session_id),
            policy=self.pipeline_policy.session_clock_policy,
        )
        due_ticks = force_ticks if force_ticks is not None else clock.due_tick_count(wall_clock_now, trigger)
        if due_ticks <= 0:
            initialized = clock.last_simulated_at is None
            clock.mark_seen(wall_clock_now)
            effects = [
                clock.metadata_effect(policy=self.pipeline_policy.session_clock_policy)
            ] if initialized else []
            committed = await self._commit(session_id, effects, world_service, character_service, event_log_service, commit)
            return SimulationResult(
                session_id=session_id,
                trigger=trigger,
                due_ticks=0,
                effects=effects,
                committed_effects=committed,
            )

        effects: List[Dict[str, Any]] = []
        causal_state = self.causality_service.load_state(db, session_id)
        projected_time = self._current_game_time(world_service, session_id)

        for _ in range(due_ticks):
            clock.tick_index += 1
            projected_time.advance(clock.world_minutes_per_tick)
            world_time = projected_time.model_dump()
            effects.extend(await self._tick_effects(
                session_id=session_id,
                tick_index=clock.tick_index,
                trigger=trigger,
                world_minutes=clock.world_minutes_per_tick,
                world_time=world_time,
                world_service=world_service,
                character_service=character_service,
                causal_state=causal_state,
                engaged_character_id=engaged_character_id,
            ))

        clock.mark_advanced(wall_clock_now, projected_time.model_dump())
        effects.append(self.causality_service.metadata_effect(causal_state))
        effects.append(clock.metadata_effect(policy=self.pipeline_policy.session_clock_policy))

        committed = await self._commit(session_id, effects, world_service, character_service, event_log_service, commit)
        return SimulationResult(
            session_id=session_id,
            trigger=trigger,
            due_ticks=due_ticks,
            effects=effects,
            committed_effects=committed,
        )

    async def _tick_effects(
        self,
        session_id: str,
        tick_index: int,
        trigger: str,
        world_minutes: int,
        world_time: Dict[str, Any],
        world_service: Any,
        character_service: Any,
        causal_state: Dict[str, Any],
        engaged_character_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        effects: List[Dict[str, Any]] = [
            self.pipeline_policy.build_advance_time_effect(world_minutes, trigger, tick_index),
        ]
        # Time passing decays emotions and memory importance before the NPC acts, so this tick's
        # own action is not immediately faded by its own decay step.
        effects.extend(self._decay_effects(session_id, tick_index, character_service, world_service))
        npc_effects = await self.npc_planner.plan_tick(
            session_id=session_id,
            tick_index=tick_index,
            world_time=world_time,
            world_service=world_service,
            character_service=character_service,
            causality_state=causal_state,
            engaged_character_id=engaged_character_id,
        )
        if npc_effects:
            effects.extend(npc_effects)
            npc_rule_config = getattr(self.npc_planner, "rule_config", None)
            for effect in npc_effects:
                world_change = self.pipeline_policy.npc_world_change_effect_parts(effect, npc_rule_config)
                if world_change:
                    description, source, payload, world_change_rule_config = world_change
                    self.causality_service.add_fact(
                        causal_state,
                        content=description,
                        source=source,
                        tick_index=tick_index,
                        location_id=self.pipeline_policy.fact_location_id(payload, world_change_rule_config),
                        metadata=self.pipeline_policy.fact_metadata(payload, world_change_rule_config),
                    )
            return effects

        description = self.pipeline_policy.clock_description(
            formatted_world_time=self._format_world_time(world_time),
            world_time=world_time,
            tick_index=tick_index,
            trigger=trigger,
        )
        self.causality_service.add_fact(
            causal_state,
            content=description,
            source=self.pipeline_policy.clock_fact_source,
            tick_index=tick_index,
            metadata=self.pipeline_policy.clock_fact_metadata(trigger),
        )
        effects.append(
            self.pipeline_policy.build_clock_world_change_effect(
                description=description,
                tick_index=tick_index,
                trigger=trigger,
                world_time=world_time,
            )
        )
        return effects

    def _decay_effects(
        self,
        session_id: str,
        tick_index: int,
        character_service: Any,
        world_service: Any,
    ) -> List[Dict[str, Any]]:
        policy = self.pipeline_policy
        if not policy.character_decay_enabled:
            return []
        interval = max(1, int(policy.character_decay_tick_interval))
        if tick_index % interval != 0:
            return []

        characters = self.npc_planner._session_characters(character_service, session_id)
        if not characters:
            return []
        if not policy.character_decay_session_scope:
            characters = [self.npc_planner.select_actor(characters, tick_index)]

        effects: List[Dict[str, Any]] = []
        for character in characters:
            character_id = (
                character.get("id") if isinstance(character, dict) else getattr(character, "id", None)
            )
            if character_id:
                effects.append(policy.build_character_decay_effect(character_id))
        return effects

    async def _commit(
        self,
        session_id: str,
        effects: List[Dict[str, Any]],
        world_service: Any,
        character_service: Any,
        event_log_service: Any,
        commit: bool,
    ) -> List[Dict[str, Any]]:
        if not commit or not effects:
            return []
        if self.effect_applier is None:
            from app.services.effects import EffectApplier
            self.effect_applier = EffectApplier(policy=self.pipeline_policy.build_effect_apply_policy(
                getattr(self.npc_planner, "rule_config", None),
            ))
        return await self.effect_applier.apply(
            session_id=session_id,
            effects=effects,
            world_service=world_service,
            character_service=character_service,
            event_log_service=event_log_service,
        )

    def _resolve_db(self, world_service: Any, character_service: Any) -> Any:
        return getattr(world_service, "db", None) or getattr(character_service, "db", None)

    def _session_metadata(self, db: Any, session_id: str) -> Dict[str, Any]:
        session = db.get_game_session(session_id)
        return dict(getattr(session, "session_metadata", None) or {}) if session else {}

    def _persisted_engaged_character_id(self, metadata: Dict[str, Any]) -> Optional[str]:
        raw = metadata.get(self.pipeline_policy.engaged_character_metadata_key)
        return str(raw) if raw else None

    def _current_game_time(self, world_service: Any, session_id: str) -> GameTime:
        if world_service and hasattr(world_service, "get_game_time"):
            try:
                current = world_service.get_game_time(session_id)
                if isinstance(current, GameTime):
                    return current.model_copy(deep=True)
                dumped = dump_model(current)
                if isinstance(dumped, dict):
                    return GameTime(**deepcopy(dumped))
            except Exception:
                pass
        return self.pipeline_policy.fallback_game_time.model_copy(deep=True)

    def _current_world_time(self, world_service: Any, session_id: str) -> Dict[str, Any]:
        return self._current_game_time(world_service, session_id).model_dump()

    def _format_world_time(self, world_time: Dict[str, Any]) -> str:
        try:
            return GameTime(**world_time).format_time()
        except Exception:
            return self.pipeline_policy.fallback_world_time_label
