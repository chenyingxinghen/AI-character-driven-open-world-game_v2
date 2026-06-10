from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, List, Optional

from app.agent.core import AgentContext, GameAgentResult, process_player_input
from app.services.game_action import GameActionResult
from app.services.reaction_renderer import ReactionRenderer, RenderedReaction


PostCommitCallback = Callable[["TurnPipelineResult"], Awaitable[None]]
TurnProcessor = Callable[[str, AgentContext], Awaitable[GameAgentResult]]


@dataclass
class TurnPipelineResult:
    agent_result: GameAgentResult
    game_action_result: Optional[GameActionResult]
    committed_effects: List[Dict[str, Any]] = field(default_factory=list)
    mode_update: Any = None
    rendered_reaction: Optional[RenderedReaction] = None


class EffectApplier:
    """Single write boundary for per-turn state effects."""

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
            effect_type = effect.get("type")
            if effect_type == "record_player_action":
                if event_log_service:
                    event_log_service.record_player_action(
                        session_id=session_id,
                        player_id=effect.get("player_id", "player1"),
                        input_text=effect.get("input_text", ""),
                        intent=effect.get("intent"),
                        game_mode_plan=effect.get("game_mode_plan"),
                    )
                    applied.append(effect)
                continue

            if effect_type == "apply_mode_update":
                mode_service = effect.get("game_mode_service")
                db = effect.get("db")
                if mode_service and db:
                    mode_update = mode_service.apply_turn_result(
                        plan=effect.get("plan"),
                        intent=effect.get("intent"),
                        input_text=effect.get("input_text", ""),
                        session_id=session_id,
                        director_service=effect.get("director_service"),
                        db=db,
                        event_log_service=event_log_service,
                        persist=True,
                    )
                    applied.append({
                        **effect,
                        "mode_update": mode_update,
                    })
                continue

            if effect_type == "record_npc_response":
                if event_log_service:
                    event_log_service.record_npc_response(
                        session_id=session_id,
                        response=effect.get("response", ""),
                        thought=effect.get("thought", ""),
                        mode_update=effect.get("mode_update"),
                        tool_stats=effect.get("tool_stats", {}),
                        action_plan=effect.get("action_plan"),
                        game_action_result=effect.get("game_action_result"),
                    )
                    applied.append(effect)
                continue

            if effect_type == "record_action_world_effect":
                if event_log_service:
                    recorded = event_log_service.record_action_world_effect(
                        session_id=session_id,
                        game_action_result=effect.get("game_action_result"),
                    )
                    if recorded:
                        applied.append({
                            **effect,
                            "recorded_event": recorded,
                        })
                continue

            if effect_type == "record_world_change":
                if event_log_service:
                    recorded = event_log_service.record_world_change(
                        session_id=session_id,
                        description=effect.get("description", ""),
                        source=effect.get("source", "world"),
                        payload=effect.get("payload", {}),
                    )
                    applied.append({
                        **effect,
                        "recorded_event": recorded,
                    })
                continue

            if effect_type == "save_director_intervention":
                intervention = effect.get("intervention") or {}
                director_service = effect.get("director_service")
                db = (
                    getattr(director_service, "db", None)
                    if director_service
                    else getattr(world_service, "db", None)
                )
                if db and hasattr(db, "save_intervention"):
                    saved = db.save_intervention(
                        session_id=session_id,
                        intervention_type=intervention.get("intervention_type", "none"),
                        content=intervention.get("content", ""),
                        effectiveness=intervention.get("effectiveness", 0.5),
                        reason=effect.get("reason", intervention.get("reason", "")),
                    )
                    applied.append({
                        **effect,
                        "intervention_id": getattr(saved, "id", None),
                    })
                continue

            if effect_type == "move_player":
                target_location_id = effect.get("target_location_id")
                if target_location_id:
                    world_service.move_player(session_id, target_location_id)
                    applied.append(effect)
                continue

            if effect_type == "update_character_location":
                character_id = effect.get("character_id")
                target_location_id = effect.get("target_location_id")
                if (
                    character_id
                    and target_location_id
                    and hasattr(character_service, "db")
                    and hasattr(character_service.db, "update_character_location")
                ):
                    character_service.db.update_character_location(character_id, session_id, target_location_id)
                    applied.append(effect)
                continue

            if effect_type == "create_character":
                created = await character_service.generate_character(
                    name=effect.get("name", "unnamed"),
                    archetype=effect.get("archetype", "villager"),
                    session_id=session_id,
                    player_id=effect.get("player_id", "player1"),
                    location_id=effect.get("location_id"),
                    context=effect.get("context", ""),
                    establish_relationships=effect.get("establish_relationships", True),
                )
                if created:
                    applied.append({
                        **effect,
                        "character_id": getattr(created, "id", effect.get("name")),
                    })
                continue

            if effect_type == "create_location":
                created = await world_service.generate_location(
                    session_id,
                    effect.get("name") or effect.get("target_location_id") or "unnamed",
                )
                if created:
                    applied.append({
                        **effect,
                        "target_location_id": getattr(created, "id", effect.get("name")),
                    })
                continue

            if effect_type == "store_memory":
                memory_service = getattr(character_service, "memory_service", None)
                if memory_service and hasattr(memory_service, "store_memory"):
                    memory_service.store_memory(
                        character_id=effect.get("character_id"),
                        session_id=session_id,
                        content=effect.get("content", ""),
                        memory_type=effect.get("memory_type", "episodic"),
                        importance=effect.get("importance", 0.5),
                        emotional_intensity=effect.get("emotional_intensity", 0.3),
                        related_character_ids=effect.get("related_character_ids"),
                        location_id=effect.get("location_id"),
                        tags=effect.get("tags"),
                    )
                    applied.append(effect)
                continue

            if effect_type == "save_character_state":
                character_id = effect.get("character_id")
                if character_id and hasattr(character_service, "db"):
                    state = (
                        character_service.get_character_state(character_id, session_id)
                        if hasattr(character_service, "get_character_state")
                        else None
                    )
                    emotional_state = effect.get("emotional_state")
                    current_goals = effect.get("current_goals")
                    last_action = effect.get("last_action")
                    last_spoken = effect.get("last_spoken")

                    if state:
                        emotional_state = emotional_state or state.emotional_state.dict()
                        current_goals = current_goals if current_goals is not None else state.current_goals
                        last_action = last_action if last_action is not None else state.last_action
                        last_spoken = last_spoken if last_spoken is not None else state.last_spoken

                    if emotional_state is None:
                        from app.models.character import EmotionalState
                        emotional_state = EmotionalState().dict()
                    if current_goals is None:
                        current_goals = []

                    character_service.db.save_character_state(
                        character_id=character_id,
                        session_id=session_id,
                        emotional_state=emotional_state,
                        current_goals=current_goals,
                        last_action=last_action,
                        last_spoken=last_spoken,
                    )
                    applied.append(effect)
                continue

        return applied


class TurnPipeline:
    def __init__(
        self,
        effect_applier: Optional[EffectApplier] = None,
        reaction_renderer: Optional[ReactionRenderer] = None,
    ):
        self.effect_applier = effect_applier or EffectApplier()
        self.reaction_renderer = reaction_renderer or ReactionRenderer()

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
        processor = process_func or process_player_input
        agent_result = await processor(input_text, context)
        game_action_result = (
            GameActionResult(**agent_result.game_action_result)
            if agent_result.game_action_result
            else None
        )

        rendered_reaction = self.reaction_renderer.render(
            agent_result=agent_result,
            game_action_result=game_action_result,
            mode_update=mode_update,
        )
        agent_result.response = rendered_reaction.response

        effects_to_commit = [
            {
                "type": "record_player_action",
                "player_id": context.player_id,
                "input_text": input_text,
                "intent": context.intent,
                "game_mode_plan": context.game_mode_plan,
            },
            *([mode_update_effect] if mode_update_effect else []),
            *list(context.pending_state_effects),
            {
                "type": "record_npc_response",
                "response": agent_result.response,
                "thought": agent_result.thought,
                "mode_update": mode_update,
                "tool_stats": getattr(agent_result, "tool_stats", {}),
                "action_plan": getattr(agent_result, "action_plan", None),
                "game_action_result": getattr(agent_result, "game_action_result", None),
            },
            {
                "type": "record_action_world_effect",
                "game_action_result": getattr(agent_result, "game_action_result", None),
            },
        ]
        if (
            getattr(agent_result, "director_intervention", None)
            and agent_result.director_intervention.get("intervention_type") == "event"
        ):
            effects_to_commit.append({
                "type": "record_world_change",
                "description": agent_result.director_intervention.get("content", ""),
                "source": "director",
                "payload": {
                    "kind": "director_world_event",
                    "intervention": agent_result.director_intervention,
                },
            })

        committed_effects = await self.effect_applier.apply(
            session_id=context.session_id,
            effects=effects_to_commit,
            world_service=world_service,
            character_service=character_service,
            event_log_service=event_log_service,
        )
        if hasattr(agent_result, "applied_state_effects"):
            agent_result.applied_state_effects = committed_effects

        result = TurnPipelineResult(
            agent_result=agent_result,
            game_action_result=game_action_result,
            committed_effects=committed_effects,
            mode_update=mode_update,
            rendered_reaction=rendered_reaction,
        )

        for callback in post_commit_callbacks or []:
            await callback(result)

        return result
