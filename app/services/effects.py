from __future__ import annotations

import inspect
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, List, Mapping, Optional, Tuple

from app.core.runtime_config import RuntimeConfig
from app.core.serialization import dump_model


@dataclass(frozen=True)
class EffectApplyContract:
    effect_type_key: str
    effect_type: str
    handler_effect_type: str
    field_keys: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class EffectApplyPolicy:
    effect_type_key: str = "type"
    default_player_id: str = field(default_factory=RuntimeConfig.get_default_user_id)
    default_input_text: str = ""
    default_response_text: str = ""
    default_thought: str = ""
    default_tool_stats: Mapping[str, Any] = field(default_factory=dict)
    default_world_change_description: str = ""
    default_world_change_source: str = "world"
    default_world_change_payload: Mapping[str, Any] = field(default_factory=dict)
    default_session_metadata_updates: Mapping[str, Any] = field(default_factory=dict)
    default_intervention_type: str = "none"
    default_intervention_content: str = ""
    default_intervention_effectiveness: float = 0.5
    default_intervention_reason: str = ""
    default_advance_minutes: int = 0
    simulation_clock_source: str = "simulation_clock"
    world_time_triggered_event_kind: str = "world_time_triggered_event"
    advance_world_time_effect_type: str = "advance_world_time"
    advance_time_minutes_key: str = "minutes"
    advance_time_tick_index_key: str = "tick_index"
    advance_time_triggered_events_key: str = "triggered_events"
    advance_time_recorded_events_key: str = "recorded_events"
    advance_time_payload_kind_key: str = "kind"
    advance_time_payload_world_event_key: str = "world_event"
    advance_time_payload_tick_index_key: str = "tick_index"
    default_interaction_positive: bool = True
    default_interaction_description: str = ""
    default_interaction_intensity: float = 0.1
    default_character_name: str = "unnamed"
    default_character_archetype: str = "villager"
    default_character_context: str = ""
    default_establish_relationships: bool = True
    default_location_name: str = "unnamed"
    default_memory_content: str = ""
    default_memory_type: str = "episodic"
    default_memory_importance: float = 0.5
    default_memory_emotional_intensity: float = 0.3
    default_character_goals: List[str] = field(default_factory=list)
    move_player_effect_type: str = "move_player"
    move_player_target_location_id_key: str = "target_location_id"
    update_character_location_effect_type: str = "update_character_location"
    update_character_location_character_id_key: str = "character_id"
    update_character_location_target_location_id_key: str = "target_location_id"
    create_character_effect_type: str = "create_character"
    create_character_name_key: str = "name"
    create_character_archetype_key: str = "archetype"
    create_character_player_id_key: str = "player_id"
    create_character_location_id_key: str = "location_id"
    create_character_context_key: str = "context"
    create_character_establish_relationships_key: str = "establish_relationships"
    create_character_target_character_id_key: str = "target_character_id"
    create_character_result_id_key: str = "character_id"
    create_location_effect_type: str = "create_location"
    create_location_name_key: str = "name"
    create_location_target_location_id_key: str = "target_location_id"
    create_location_result_location_id_key: str = "target_location_id"
    process_interaction_effect_type: str = "process_interaction"
    interaction_source_id_key: str = "source_id"
    interaction_target_id_key: str = "target_id"
    interaction_positive_key: str = "positive"
    interaction_description_key: str = "description"
    interaction_intensity_key: str = "intensity"
    store_memory_effect_type: str = "store_memory"
    store_memory_character_id_key: str = "character_id"
    store_memory_content_key: str = "content"
    store_memory_type_key: str = "memory_type"
    store_memory_importance_key: str = "importance"
    store_memory_emotional_intensity_key: str = "emotional_intensity"
    store_memory_related_character_ids_key: str = "related_character_ids"
    store_memory_location_id_key: str = "location_id"
    store_memory_tags_key: str = "tags"
    apply_character_decay_effect_type: str = "apply_character_decay"
    apply_character_decay_character_id_key: str = "character_id"
    apply_character_decay_emotional_rate_key: str = "emotional_rate"
    apply_character_decay_memories_key: str = "decay_memories"
    apply_character_decay_result_memories_key: str = "decayed_memories"
    default_decay_emotional_rate: float = 0.1
    default_decay_memories: bool = True
    save_character_state_effect_type: str = "save_character_state"
    save_character_state_character_id_key: str = "character_id"
    save_character_state_emotional_state_key: str = "emotional_state"
    save_character_state_current_goals_key: str = "current_goals"
    save_character_state_last_action_key: str = "last_action"
    save_character_state_last_spoken_key: str = "last_spoken"
    record_player_action_effect_type: str = "record_player_action"
    record_player_action_player_id_key: str = "player_id"
    record_player_action_input_text_key: str = "input_text"
    record_player_action_intent_key: str = "intent"
    record_player_action_game_mode_plan_key: str = "game_mode_plan"
    mode_update_effect_type: str = "apply_mode_update"
    mode_update_game_mode_service_key: str = "game_mode_service"
    mode_update_db_key: str = "db"
    mode_update_plan_key: str = "plan"
    mode_update_intent_key: str = "intent"
    mode_update_input_text_key: str = "input_text"
    mode_update_director_service_key: str = "director_service"
    mode_update_result_key: str = "mode_update"
    record_npc_response_effect_type: str = "record_npc_response"
    record_npc_response_response_key: str = "response"
    record_npc_response_thought_key: str = "thought"
    record_npc_response_mode_update_key: str = "mode_update"
    record_npc_response_tool_stats_key: str = "tool_stats"
    record_npc_response_action_plan_key: str = "action_plan"
    record_npc_response_game_action_result_key: str = "game_action_result"
    record_action_world_effect_type: str = "record_action_world_effect"
    record_action_world_game_action_result_key: str = "game_action_result"
    recorded_event_key: str = "recorded_event"
    record_world_change_effect_type: str = "record_world_change"
    record_world_change_description_key: str = "description"
    record_world_change_source_key: str = "source"
    record_world_change_payload_key: str = "payload"
    save_director_intervention_effect_type: str = "save_director_intervention"
    director_intervention_payload_key: str = "intervention"
    director_intervention_service_key: str = "director_service"
    director_intervention_type_key: str = "intervention_type"
    director_intervention_content_key: str = "content"
    director_intervention_effectiveness_key: str = "effectiveness"
    director_intervention_reason_key: str = "reason"
    director_intervention_effect_reason_key: str = "reason"
    director_intervention_result_id_key: str = "intervention_id"
    update_session_metadata_effect_type: str = "update_session_metadata"
    session_metadata_db_key: str = "db"
    session_metadata_updates_key: str = "updates"
    extra_effect_contracts: Tuple[EffectApplyContract, ...] = field(default_factory=tuple)


@dataclass
class EffectApplyContext:
    session_id: str
    effect: Dict[str, Any]
    world_service: Any
    character_service: Any
    event_log_service: Any = None
    contract: Optional[EffectApplyContract] = None


EffectHandler = Callable[[EffectApplyContext], Awaitable[Optional[Dict[str, Any]]]]


class EffectApplier:
    """Single write boundary for committed state effects."""

    def __init__(
        self,
        handlers: Optional[Dict[str, EffectHandler]] = None,
        policy: Optional[EffectApplyPolicy] = None,
    ):
        self.policy = policy or EffectApplyPolicy()
        self.handlers: Dict[str, EffectHandler] = self._default_handlers()
        if handlers:
            self.handlers.update(handlers)
        self.contracts: List[EffectApplyContract] = self._default_contracts()
        self.contracts.extend(self.policy.extra_effect_contracts)

    def register_handler(self, effect_type: str, handler: EffectHandler) -> None:
        self.handlers[effect_type] = handler
        self.contracts.append(EffectApplyContract(
            effect_type_key=self.policy.effect_type_key,
            effect_type=effect_type,
            handler_effect_type=effect_type,
        ))

    async def apply(
        self,
        session_id: str,
        effects: List[Dict[str, Any]],
        world_service: Any,
        character_service: Any,
        event_log_service: Any = None,
    ) -> List[Dict[str, Any]]:
        applied: List[Dict[str, Any]] = []
        for effect in effects:
            contract = self._resolve_contract(effect)
            if not contract:
                continue
            handler = self.handlers.get(contract.handler_effect_type)
            if not handler:
                continue

            context = EffectApplyContext(
                session_id=session_id,
                effect=effect,
                world_service=world_service,
                character_service=character_service,
                event_log_service=event_log_service,
                contract=contract,
            )
            result = handler(context)
            if inspect.isawaitable(result):
                result = await result
            if result:
                applied.append(result)

        return applied

    def _default_contracts(self) -> List[EffectApplyContract]:
        return [
            EffectApplyContract(
                effect_type_key=self.policy.effect_type_key,
                effect_type=effect_type,
                handler_effect_type=effect_type,
            )
            for effect_type in self.handlers
        ]

    def _resolve_contract(self, effect: Dict[str, Any]) -> Optional[EffectApplyContract]:
        matches = [
            contract
            for contract in self.contracts
            if (
                effect.get(contract.effect_type_key) == contract.effect_type
                and contract.handler_effect_type in self.handlers
            )
        ]
        if not matches:
            return None
        for contract in matches:
            if contract.field_keys and any(field_key in effect for field_key in contract.field_keys.values()):
                return contract
        return matches[0]

    def _effect_key(self, context: EffectApplyContext, default_key: str) -> str:
        if context.contract:
            return context.contract.field_keys.get(default_key, default_key)
        return default_key

    def _effect_value(self, context: EffectApplyContext, default_key: str, default: Any = None) -> Any:
        return context.effect.get(self._effect_key(context, default_key), default)

    def _effect_contains(self, context: EffectApplyContext, default_key: str) -> bool:
        return self._effect_key(context, default_key) in context.effect

    def _default_handlers(self) -> Dict[str, EffectHandler]:
        return {
            self.policy.record_player_action_effect_type: self._apply_record_player_action,
            self.policy.mode_update_effect_type: self._apply_mode_update,
            self.policy.record_npc_response_effect_type: self._apply_record_npc_response,
            self.policy.record_action_world_effect_type: self._apply_record_action_world_effect,
            self.policy.record_world_change_effect_type: self._apply_record_world_change,
            self.policy.save_director_intervention_effect_type: self._apply_save_director_intervention,
            self.policy.update_session_metadata_effect_type: self._apply_update_session_metadata,
            self.policy.advance_world_time_effect_type: self._apply_advance_world_time,
            self.policy.process_interaction_effect_type: self._apply_process_interaction,
            self.policy.move_player_effect_type: self._apply_move_player,
            self.policy.update_character_location_effect_type: self._apply_update_character_location,
            self.policy.create_character_effect_type: self._apply_create_character,
            self.policy.create_location_effect_type: self._apply_create_location,
            self.policy.store_memory_effect_type: self._apply_store_memory,
            self.policy.save_character_state_effect_type: self._apply_save_character_state,
            self.policy.apply_character_decay_effect_type: self._apply_character_decay,
        }

    async def _apply_record_player_action(self, context: EffectApplyContext) -> Optional[Dict[str, Any]]:
        if not context.event_log_service:
            return None
        effect = context.effect
        context.event_log_service.record_player_action(
            session_id=context.session_id,
            player_id=effect.get(self.policy.record_player_action_player_id_key, self.policy.default_player_id),
            input_text=effect.get(self.policy.record_player_action_input_text_key, self.policy.default_input_text),
            intent=effect.get(self.policy.record_player_action_intent_key),
            game_mode_plan=effect.get(self.policy.record_player_action_game_mode_plan_key),
        )
        return effect

    async def _apply_mode_update(self, context: EffectApplyContext) -> Optional[Dict[str, Any]]:
        effect = context.effect
        mode_service = effect.get(self.policy.mode_update_game_mode_service_key)
        db = effect.get(self.policy.mode_update_db_key)
        if not mode_service or not db:
            return None
        mode_update = mode_service.apply_turn_result(
            plan=effect.get(self.policy.mode_update_plan_key),
            intent=effect.get(self.policy.mode_update_intent_key),
            input_text=effect.get(self.policy.mode_update_input_text_key, self.policy.default_input_text),
            session_id=context.session_id,
            director_service=effect.get(self.policy.mode_update_director_service_key),
            db=db,
            event_log_service=context.event_log_service,
            persist=True,
        )
        return {
            **effect,
            self.policy.mode_update_result_key: mode_update,
        }

    async def _apply_record_npc_response(self, context: EffectApplyContext) -> Optional[Dict[str, Any]]:
        if not context.event_log_service:
            return None
        effect = context.effect
        context.event_log_service.record_npc_response(
            session_id=context.session_id,
            response=effect.get(self.policy.record_npc_response_response_key, self.policy.default_response_text),
            thought=effect.get(self.policy.record_npc_response_thought_key, self.policy.default_thought),
            mode_update=effect.get(self.policy.record_npc_response_mode_update_key),
            tool_stats=effect.get(
                self.policy.record_npc_response_tool_stats_key,
                dict(self.policy.default_tool_stats),
            ),
            action_plan=effect.get(self.policy.record_npc_response_action_plan_key),
            game_action_result=effect.get(self.policy.record_npc_response_game_action_result_key),
        )
        return effect

    async def _apply_record_action_world_effect(self, context: EffectApplyContext) -> Optional[Dict[str, Any]]:
        if not context.event_log_service:
            return None
        effect = context.effect
        recorded = context.event_log_service.record_action_world_effect(
            session_id=context.session_id,
            game_action_result=effect.get(self.policy.record_action_world_game_action_result_key),
        )
        if not recorded:
            return None
        return {
            **effect,
            self.policy.recorded_event_key: recorded,
        }

    async def _apply_record_world_change(self, context: EffectApplyContext) -> Optional[Dict[str, Any]]:
        if not context.event_log_service:
            return None
        recorded = context.event_log_service.record_world_change(
            session_id=context.session_id,
            description=self._effect_value(
                context,
                self.policy.record_world_change_description_key,
                self.policy.default_world_change_description,
            ),
            source=self._effect_value(
                context,
                self.policy.record_world_change_source_key,
                self.policy.default_world_change_source,
            ),
            payload=self._effect_value(
                context,
                self.policy.record_world_change_payload_key,
                dict(self.policy.default_world_change_payload),
            ),
        )
        return {
            **context.effect,
            self.policy.recorded_event_key: recorded,
        }

    async def _apply_save_director_intervention(self, context: EffectApplyContext) -> Optional[Dict[str, Any]]:
        effect = context.effect
        intervention = effect.get(self.policy.director_intervention_payload_key) or {}
        director_service = effect.get(self.policy.director_intervention_service_key)
        db = (
            getattr(director_service, "db", None)
            if director_service
            else getattr(context.world_service, "db", None)
        )
        if not db or not hasattr(db, "save_intervention"):
            return None
        saved = db.save_intervention(
            session_id=context.session_id,
            intervention_type=intervention.get(
                self.policy.director_intervention_type_key,
                self.policy.default_intervention_type,
            ),
            content=intervention.get(
                self.policy.director_intervention_content_key,
                self.policy.default_intervention_content,
            ),
            effectiveness=intervention.get(
                self.policy.director_intervention_effectiveness_key,
                self.policy.default_intervention_effectiveness,
            ),
            reason=effect.get(
                self.policy.director_intervention_effect_reason_key,
                intervention.get(
                    self.policy.director_intervention_reason_key,
                    self.policy.default_intervention_reason,
                ),
            ),
        )
        return {
            **effect,
            self.policy.director_intervention_result_id_key: getattr(saved, "id", None),
        }

    async def _apply_update_session_metadata(self, context: EffectApplyContext) -> Optional[Dict[str, Any]]:
        effect = context.effect
        db = (
            effect.get(self.policy.session_metadata_db_key)
            or getattr(context.character_service, "db", None)
            or getattr(context.world_service, "db", None)
        )
        if not db or not hasattr(db, "update_session_metadata"):
            return None
        db.update_session_metadata(
            context.session_id,
            effect.get(
                self.policy.session_metadata_updates_key,
                dict(self.policy.default_session_metadata_updates),
            ),
        )
        return effect

    async def _apply_advance_world_time(self, context: EffectApplyContext) -> Optional[Dict[str, Any]]:
        effect = context.effect
        if not context.world_service or not hasattr(context.world_service, "advance_time"):
            return None
        minutes_key = self.policy.advance_time_minutes_key
        minutes = (
            effect.get(minutes_key)
            if minutes_key in effect and effect.get(minutes_key) is not None
            else self.policy.default_advance_minutes
        )
        triggered_events = context.world_service.advance_time(
            context.session_id,
            int(minutes or 0),
        )
        recorded_events = []
        if context.event_log_service:
            for event in triggered_events or []:
                description = getattr(event, "description", None) or getattr(event, "title", "")
                if not description:
                    continue
                recorded_events.append(context.event_log_service.record_world_change(
                    session_id=context.session_id,
                    description=description,
                    source=self.policy.simulation_clock_source,
                    payload={
                        self.policy.advance_time_payload_kind_key: self.policy.world_time_triggered_event_kind,
                        self.policy.advance_time_payload_world_event_key: dump_model(event),
                        self.policy.advance_time_payload_tick_index_key: effect.get(
                            self.policy.advance_time_tick_index_key,
                        ),
                    },
                ))
        return {
            **effect,
            self.policy.advance_time_triggered_events_key: [
                dump_model(event)
                for event in triggered_events or []
            ],
            self.policy.advance_time_recorded_events_key: recorded_events,
        }

    async def _apply_process_interaction(self, context: EffectApplyContext) -> Optional[Dict[str, Any]]:
        effect = context.effect
        source_id = self._effect_value(context, self.policy.interaction_source_id_key)
        target_id = self._effect_value(context, self.policy.interaction_target_id_key)
        if not source_id or not target_id:
            return None

        process_interaction = getattr(context.character_service, "process_interaction", None)
        if process_interaction:
            kwargs = {
                "source_id": source_id,
                "target_id": target_id,
                "session_id": context.session_id,
                "positive": self._effect_value(
                    context,
                    self.policy.interaction_positive_key,
                    self.policy.default_interaction_positive,
                ),
                "description": self._effect_value(
                    context,
                    self.policy.interaction_description_key,
                    self.policy.default_interaction_description,
                ),
            }
            try:
                signature = inspect.signature(process_interaction)
            except (TypeError, ValueError):
                signature = None
            accepts_kwargs = bool(
                signature
                and any(
                    parameter.kind == inspect.Parameter.VAR_KEYWORD
                    for parameter in signature.parameters.values()
                )
            )
            if signature and ("intensity" in signature.parameters or accepts_kwargs):
                kwargs["intensity"] = self._effect_value(
                    context,
                    self.policy.interaction_intensity_key,
                    self.policy.default_interaction_intensity,
                )
            process_interaction(**kwargs)
            return effect

        memory_service = getattr(context.character_service, "memory_service", None)
        if memory_service and hasattr(memory_service, "update_relationship"):
            memory_service.update_relationship(
                source_character_id=source_id,
                target_character_id=target_id,
                session_id=context.session_id,
                positive=self._effect_value(
                    context,
                    self.policy.interaction_positive_key,
                    self.policy.default_interaction_positive,
                ),
                intensity=self._effect_value(
                    context,
                    self.policy.interaction_intensity_key,
                    self.policy.default_interaction_intensity,
                ),
                experience=self._effect_value(context, self.policy.interaction_description_key),
            )
            return effect
        return None

    async def _apply_move_player(self, context: EffectApplyContext) -> Optional[Dict[str, Any]]:
        target_location_id = context.effect.get(self.policy.move_player_target_location_id_key)
        if not target_location_id:
            return None
        context.world_service.move_player(context.session_id, target_location_id)
        return context.effect

    async def _apply_update_character_location(self, context: EffectApplyContext) -> Optional[Dict[str, Any]]:
        effect = context.effect
        character_id = self._effect_value(context, self.policy.update_character_location_character_id_key)
        target_location_id = self._effect_value(
            context,
            self.policy.update_character_location_target_location_id_key,
        )
        if (
            character_id
            and target_location_id
            and hasattr(context.character_service, "db")
            and hasattr(context.character_service.db, "update_character_location")
        ):
            context.character_service.db.update_character_location(character_id, context.session_id, target_location_id)
            return effect
        return None

    async def _apply_create_character(self, context: EffectApplyContext) -> Optional[Dict[str, Any]]:
        effect = context.effect
        generate = context.character_service.generate_character
        kwargs = {
            "name": effect.get(self.policy.create_character_name_key, self.policy.default_character_name),
            "archetype": effect.get(
                self.policy.create_character_archetype_key,
                self.policy.default_character_archetype,
            ),
            "session_id": context.session_id,
            "player_id": effect.get(self.policy.create_character_player_id_key, self.policy.default_player_id),
            "location_id": effect.get(self.policy.create_character_location_id_key),
            "context": effect.get(self.policy.create_character_context_key, self.policy.default_character_context),
            "establish_relationships": effect.get(
                self.policy.create_character_establish_relationships_key,
                self.policy.default_establish_relationships,
            ),
        }
        try:
            signature = inspect.signature(generate)
        except (TypeError, ValueError):
            signature = None
        if signature and "character_id" in signature.parameters:
            kwargs["character_id"] = effect.get(self.policy.create_character_target_character_id_key)

        created = await generate(**kwargs)
        if not created:
            return None
        return {
            **effect,
            self.policy.create_character_result_id_key: getattr(
                created,
                "id",
                effect.get(self.policy.create_character_name_key),
            ),
        }

    async def _apply_create_location(self, context: EffectApplyContext) -> Optional[Dict[str, Any]]:
        effect = context.effect
        created = await context.world_service.generate_location(
            context.session_id,
            effect.get(self.policy.create_location_target_location_id_key)
            or effect.get(self.policy.create_location_name_key)
            or self.policy.default_location_name,
        )
        if not created:
            return None
        return {
            **effect,
            self.policy.create_location_result_location_id_key: getattr(
                created,
                "id",
                effect.get(self.policy.create_location_name_key),
            ),
        }

    async def _apply_store_memory(self, context: EffectApplyContext) -> Optional[Dict[str, Any]]:
        memory_service = getattr(context.character_service, "memory_service", None)
        if not memory_service or not hasattr(memory_service, "store_memory"):
            return None
        memory_service.store_memory(
            character_id=self._effect_value(context, self.policy.store_memory_character_id_key),
            session_id=context.session_id,
            content=self._effect_value(
                context,
                self.policy.store_memory_content_key,
                self.policy.default_memory_content,
            ),
            memory_type=self._effect_value(
                context,
                self.policy.store_memory_type_key,
                self.policy.default_memory_type,
            ),
            importance=self._effect_value(
                context,
                self.policy.store_memory_importance_key,
                self.policy.default_memory_importance,
            ),
            emotional_intensity=self._effect_value(
                context,
                self.policy.store_memory_emotional_intensity_key,
                self.policy.default_memory_emotional_intensity,
            ),
            related_character_ids=self._effect_value(context, self.policy.store_memory_related_character_ids_key),
            location_id=self._effect_value(context, self.policy.store_memory_location_id_key),
            tags=self._effect_value(context, self.policy.store_memory_tags_key),
        )
        return context.effect

    async def _apply_save_character_state(self, context: EffectApplyContext) -> Optional[Dict[str, Any]]:
        effect = context.effect
        character_id = self._effect_value(context, self.policy.save_character_state_character_id_key)
        if not character_id or not hasattr(context.character_service, "db"):
            return None
        state = (
            context.character_service.get_character_state(character_id, context.session_id)
            if hasattr(context.character_service, "get_character_state")
            else None
        )
        emotional_state = self._effect_value(context, self.policy.save_character_state_emotional_state_key)
        current_goals = self._effect_value(context, self.policy.save_character_state_current_goals_key)
        last_action = self._effect_value(context, self.policy.save_character_state_last_action_key)
        last_spoken = self._effect_value(context, self.policy.save_character_state_last_spoken_key)

        if state:
            emotional_state = emotional_state or dump_model(state.emotional_state)
            current_goals = current_goals if current_goals is not None else state.current_goals
            last_action = last_action if last_action is not None else state.last_action
            last_spoken = last_spoken if last_spoken is not None else state.last_spoken

        if emotional_state is None:
            from app.models.character import EmotionalState
            emotional_state = EmotionalState().model_dump()
        if current_goals is None:
            current_goals = list(self.policy.default_character_goals)

        context.character_service.db.save_character_state(
            character_id=character_id,
            session_id=context.session_id,
            emotional_state=emotional_state,
            current_goals=current_goals,
            last_action=last_action,
            last_spoken=last_spoken,
        )
        return effect

    async def _apply_character_decay(self, context: EffectApplyContext) -> Optional[Dict[str, Any]]:
        """Let one character's emotions drift back toward baseline and memories lose importance."""
        character_id = self._effect_value(context, self.policy.apply_character_decay_character_id_key)
        if not character_id:
            return None

        rate = self._effect_value(
            context,
            self.policy.apply_character_decay_emotional_rate_key,
            self.policy.default_decay_emotional_rate,
        )
        state = (
            context.character_service.get_character_state(character_id, context.session_id)
            if hasattr(context.character_service, "get_character_state")
            else None
        )
        decayed_emotional_state = None
        if state is not None and getattr(state, "emotional_state", None) is not None:
            emotional_state = state.emotional_state
            if hasattr(emotional_state, "apply_decay"):
                decayed = emotional_state.apply_decay(float(rate))
                decayed_emotional_state = dump_model(decayed)

        if decayed_emotional_state is not None and hasattr(context.character_service, "db"):
            context.character_service.db.save_character_state(
                character_id=character_id,
                session_id=context.session_id,
                emotional_state=decayed_emotional_state,
                current_goals=list(getattr(state, "current_goals", None) or []),
                last_action=getattr(state, "last_action", None),
                last_spoken=getattr(state, "last_spoken", None),
            )

        decayed_memories = 0
        should_decay_memories = self._effect_value(
            context,
            self.policy.apply_character_decay_memories_key,
            self.policy.default_decay_memories,
        )
        memory_service = getattr(context.character_service, "memory_service", None)
        if should_decay_memories and memory_service and hasattr(memory_service, "apply_memory_decay"):
            decayed_memories = memory_service.apply_memory_decay(character_id, context.session_id) or 0

        if decayed_emotional_state is None and not decayed_memories:
            return None
        return {
            **context.effect,
            self.policy.apply_character_decay_result_memories_key: decayed_memories,
        }
