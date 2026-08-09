from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, List, Optional

from app.agent.core import AgentContext, GameAgentResult, process_player_input
from app.services.effects import EffectApplier, EffectApplyContext, EffectHandler
from app.services.game_action import GameActionResult
from app.services.reaction_renderer import ReactionRenderer, RenderedReaction
from app.services.simulation import SimulationPipeline, SimulationResult, utc_now
from app.services.world_turn import WorldTurnService, WorldTurnUpdate


PostCommitCallback = Callable[["TurnPipelineResult"], Awaitable[None]]
TurnProcessor = Callable[[str, AgentContext], Awaitable[GameAgentResult]]


@dataclass
class TurnPipelineResult:
    agent_result: GameAgentResult
    game_action_result: Optional[GameActionResult]
    committed_effects: List[Dict[str, Any]] = field(default_factory=list)
    simulation_result: Optional[SimulationResult] = None
    mode_update: Any = None
    rendered_reaction: Optional[RenderedReaction] = None


@dataclass(frozen=True)
class TurnPipelinePolicy:
    simulation_trigger: str = "player_turn"
    track_player_conversation: bool = True
    dialogue_intent_types: tuple = ("dialogue",)
    update_session_metadata_effect_type: str = "update_session_metadata"
    session_metadata_updates_key: str = "updates"
    engaged_character_metadata_key: str = "engaged_character_id"
    suppress_simulation_errors: bool = True
    suppress_world_turn_errors: bool = True
    record_player_action_effect_type: str = "record_player_action"
    player_action_player_id_key: str = "player_id"
    player_action_input_text_key: str = "input_text"
    player_action_intent_key: str = "intent"
    player_action_game_mode_plan_key: str = "game_mode_plan"
    record_npc_response_effect_type: str = "record_npc_response"
    npc_response_response_key: str = "response"
    npc_response_thought_key: str = "thought"
    npc_response_mode_update_key: str = "mode_update"
    npc_response_tool_stats_key: str = "tool_stats"
    npc_response_action_plan_key: str = "action_plan"
    npc_response_game_action_result_key: str = "game_action_result"
    record_action_world_effect_type: str = "record_action_world_effect"
    action_world_game_action_result_key: str = "game_action_result"
    director_intervention_type_key: str = "intervention_type"
    director_intervention_event_type: str = "event"
    director_intervention_content_key: str = "content"
    record_world_change_effect_type: str = "record_world_change"
    world_change_description_key: str = "description"
    world_change_source_key: str = "source"
    world_change_source: str = "director"
    world_change_payload_key: str = "payload"
    world_change_payload_kind_key: str = "kind"
    world_change_payload_kind: str = "director_world_event"
    world_change_payload_intervention_key: str = "intervention"

    def engaged_character_for_turn(self, context: AgentContext) -> Optional[str]:
        """Who this turn is talking to, resolved before any simulation runs.

        Needed because the marker persisted by the previous turn does not exist yet
        on the first turn of a conversation.
        """
        if not self.track_player_conversation:
            return None
        intent = getattr(context, "intent", None)
        if not intent:
            return None
        if getattr(intent, "intent_type", None) not in self.dialogue_intent_types:
            return None
        return getattr(intent, "target_character", None) or None

    def build_engagement_effect(self, context: AgentContext) -> Optional[Dict[str, Any]]:
        """Persist (or clear) the conversation marker for later idle ticks."""
        if not self.track_player_conversation:
            return None
        return {
            "type": self.update_session_metadata_effect_type,
            self.session_metadata_updates_key: {
                self.engaged_character_metadata_key: self.engaged_character_for_turn(context),
            },
        }

    def build_player_action_effect(self, context: AgentContext, input_text: str) -> Dict[str, Any]:
        return {
            "type": self.record_player_action_effect_type,
            self.player_action_player_id_key: context.player_id,
            self.player_action_input_text_key: input_text,
            self.player_action_intent_key: context.intent,
            self.player_action_game_mode_plan_key: context.game_mode_plan,
        }

    def build_npc_response_effect(self, agent_result: GameAgentResult, mode_update: Any) -> Dict[str, Any]:
        return {
            "type": self.record_npc_response_effect_type,
            self.npc_response_response_key: agent_result.response,
            self.npc_response_thought_key: agent_result.thought,
            self.npc_response_mode_update_key: mode_update,
            self.npc_response_tool_stats_key: getattr(agent_result, "tool_stats", {}),
            self.npc_response_action_plan_key: getattr(agent_result, "action_plan", None),
            self.npc_response_game_action_result_key: getattr(agent_result, "game_action_result", None),
        }

    def build_action_world_effect(self, agent_result: GameAgentResult) -> Dict[str, Any]:
        return {
            "type": self.record_action_world_effect_type,
            self.action_world_game_action_result_key: getattr(agent_result, "game_action_result", None),
        }

    def should_record_director_event(self, agent_result: GameAgentResult) -> bool:
        intervention = getattr(agent_result, "director_intervention", None)
        return bool(
            intervention
            and intervention.get(self.director_intervention_type_key) == self.director_intervention_event_type
        )

    def build_director_world_change_effect(self, agent_result: GameAgentResult) -> Dict[str, Any]:
        intervention = agent_result.director_intervention
        return {
            "type": self.record_world_change_effect_type,
            self.world_change_description_key: intervention.get(self.director_intervention_content_key, ""),
            self.world_change_source_key: self.world_change_source,
            self.world_change_payload_key: {
                self.world_change_payload_kind_key: self.world_change_payload_kind,
                self.world_change_payload_intervention_key: intervention,
            },
        }


class TurnPipeline:
    def __init__(
        self,
        effect_applier: Optional[EffectApplier] = None,
        reaction_renderer: Optional[ReactionRenderer] = None,
        world_turn_service: Optional[WorldTurnService] = None,
        simulation_pipeline: Optional[SimulationPipeline] = None,
        policy: Optional[TurnPipelinePolicy] = None,
    ):
        self.policy = policy or TurnPipelinePolicy()
        self.effect_applier = effect_applier or EffectApplier()
        self.reaction_renderer = reaction_renderer or ReactionRenderer()
        self.world_turn_service = world_turn_service or WorldTurnService()
        self.simulation_pipeline = simulation_pipeline or SimulationPipeline(effect_applier=self.effect_applier)
        if getattr(self.simulation_pipeline, "effect_applier", None) is None:
            self.simulation_pipeline.effect_applier = self.effect_applier

    async def run(
        self,
        input_text: str,
        context: AgentContext,
        world_service: Any,
        character_service: Any,
        event_log_service: Any = None,
        mode_update: Any = None,
        mode_update_effect: Optional[Dict[str, Any]] = None,
        post_commit_callbacks: Optional[List[PostCommitCallback]] = None,
        process_func: Optional[TurnProcessor] = None,
    ) -> TurnPipelineResult:
        simulation_result = await self._advance_due_simulation(
            context=context,
            world_service=world_service,
            character_service=character_service,
            event_log_service=event_log_service,
            engaged_character_id=self.policy.engaged_character_for_turn(context),
        )
        processor = process_func or process_player_input
        agent_result = await processor(input_text, context)
        game_action_result = (
            GameActionResult(**agent_result.game_action_result)
            if agent_result.game_action_result
            else None
        )
        world_turn_update = await self._analyze_world_turn(
            input_text=input_text,
            context=context,
            game_action_result=game_action_result,
            world_service=world_service,
            character_service=character_service,
        )
        self._merge_world_turn_update(agent_result, game_action_result, world_turn_update)

        rendered_reaction = self.reaction_renderer.render(
            agent_result=agent_result,
            game_action_result=game_action_result,
            mode_update=mode_update,
        )
        agent_result.response = rendered_reaction.response

        engagement_effect = self.policy.build_engagement_effect(context)
        effects_to_commit = [
            self.policy.build_player_action_effect(context, input_text),
            *([mode_update_effect] if mode_update_effect else []),
            *list(context.pending_state_effects),
            *world_turn_update.state_effects,
            self.policy.build_npc_response_effect(agent_result, mode_update),
            self.policy.build_action_world_effect(agent_result),
        ]
        if self.policy.should_record_director_event(agent_result):
            effects_to_commit.append(self.policy.build_director_world_change_effect(agent_result))
        if engagement_effect:
            effects_to_commit.append(engagement_effect)

        turn_committed_effects = await self.effect_applier.apply(
            session_id=context.session_id,
            effects=effects_to_commit,
            world_service=world_service,
            character_service=character_service,
            event_log_service=event_log_service,
        )
        committed_effects = [
            *(simulation_result.committed_effects if simulation_result else []),
            *turn_committed_effects,
        ]
        if hasattr(agent_result, "applied_state_effects"):
            agent_result.applied_state_effects = committed_effects

        result = TurnPipelineResult(
            agent_result=agent_result,
            game_action_result=game_action_result,
            committed_effects=committed_effects,
            simulation_result=simulation_result,
            mode_update=mode_update,
            rendered_reaction=rendered_reaction,
        )

        for callback in post_commit_callbacks or []:
            await callback(result)

        return result

    async def _advance_due_simulation(
        self,
        context: AgentContext,
        world_service: Any,
        character_service: Any,
        event_log_service: Any = None,
        engaged_character_id: Optional[str] = None,
    ) -> SimulationResult:
        try:
            return await self.simulation_pipeline.advance_due_ticks(
                session_id=context.session_id,
                wall_clock_now=utc_now(),
                trigger=self.policy.simulation_trigger,
                world_service=world_service,
                character_service=character_service,
                event_log_service=event_log_service,
                commit=True,
                engaged_character_id=engaged_character_id,
            )
        except Exception:
            if not self.policy.suppress_simulation_errors:
                raise
            return SimulationResult(
                session_id=context.session_id,
                trigger=self.policy.simulation_trigger,
            )

    async def _analyze_world_turn(
        self,
        input_text: str,
        context: AgentContext,
        game_action_result: Optional[GameActionResult],
        world_service: Any,
        character_service: Any,
    ) -> WorldTurnUpdate:
        try:
            return await self.world_turn_service.analyze_turn(
                input_text=input_text,
                context=context,
                game_action_result=game_action_result,
                world_service=world_service,
                character_service=character_service,
            )
        except Exception:
            if not self.policy.suppress_world_turn_errors:
                raise
            return WorldTurnUpdate()

    def _merge_world_turn_update(
        self,
        agent_result: GameAgentResult,
        game_action_result: Optional[GameActionResult],
        world_turn_update: WorldTurnUpdate,
    ) -> None:
        if not world_turn_update.visible_fragments and not game_action_result:
            return

        visible_suffix = "\n\n".join(
            fragment.strip()
            for fragment in world_turn_update.visible_fragments
            if fragment and fragment.strip()
        )

        if game_action_result:
            if visible_suffix:
                base = (
                    game_action_result.response_fragment
                    or game_action_result.response
                    or agent_result.response
                    or ""
                ).strip()
                merged_response = "\n\n".join(part for part in [base, visible_suffix] if part)
                game_action_result.response = merged_response
                game_action_result.response_fragment = merged_response
            game_action_result.spawned_events.extend(world_turn_update.spawned_events)
            agent_result.game_action_result = game_action_result.model_dump()
        elif visible_suffix:
            agent_result.response = "\n\n".join(
                part for part in [str(agent_result.response).strip(), visible_suffix] if part
            )
