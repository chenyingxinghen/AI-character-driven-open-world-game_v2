import inspect
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional

from pydantic import BaseModel, Field

from app.core.followup_actions import (
    CONTINUE_SUB_ACTION,
    SUGGEST_DIALOGUE,
    SUGGEST_GUIDANCE,
    SUGGEST_MOVEMENT,
    SUGGEST_OBSERVATION,
    SUGGEST_RELATIONSHIP,
    SUGGEST_STATUS,
)
from app.core.character_matching import CharacterMatchPolicy
from app.core.runtime_config import RuntimeConfig
from app.services.context_builder import get_context_builder_service
from app.services.intent import IntentClassification


class GameActionResult(BaseModel):
    handled: bool = False
    action: str = ""
    response: str = ""
    response_fragment: str = ""
    tools_used: List[str] = Field(default_factory=list)
    metadata: Dict[str, Any] = Field(default_factory=dict)
    observations: List[Dict[str, Any]] = Field(default_factory=list)
    state_effects: List[Dict[str, Any]] = Field(default_factory=list)
    spawned_events: List[Dict[str, Any]] = Field(default_factory=list)
    followup_actions: List[Dict[str, Any]] = Field(default_factory=list)


@dataclass
class GameActionContext:
    intent: IntentClassification
    session_id: str
    player_id: str
    world_service: Any
    character_service: Any
    memory_service: Any
    director_service: Any = None
    game_mode_plan: Any = None
    runtime_context: Optional[Dict[str, Any]] = None


GameActionHandler = Callable[[GameActionContext], Any]


@dataclass(frozen=True)
class GameActionLocationPolicy:
    fallback_location_id: Optional[str] = None

    def character_creation_location_id(self, current_location: Any) -> str:
        if current_location:
            return current_location.id
        return self.fallback_location_id or RuntimeConfig.get_fallback_location_id()


@dataclass(frozen=True)
class GameActionCreationPolicy:
    default_character_archetype: str = "villager"
    default_establish_relationships: bool = True
    default_creation_context: str = ""
    default_entity_name: str = "unnamed"
    no_nearby_characters_label: str = "无"
    id_space_replacement: str = "_"
    creation_tokens: tuple[str, ...] = (
        "创建",
        "生成",
        "召唤",
        "发现",
        "create",
        "generate",
        "summon",
        "discover",
    )

    def target_entity_id(self, name: str) -> str:
        return name.lower().replace(" ", self.id_space_replacement)

    def context_with_nearby_characters(self, creation_context: str, existing_names: List[str]) -> str:
        nearby_label = ", ".join(existing_names) if existing_names else self.no_nearby_characters_label
        return f"{creation_context} 当前地点已有角色: {nearby_label}".strip()

    def extract_creation_name(self, input_text: str) -> str:
        text = input_text.strip()
        for token in self.creation_tokens:
            if token in text:
                candidate = text.split(token, 1)[-1].strip(" ：:，,。.!！")
                if candidate:
                    return candidate
        return text or self.default_entity_name


@dataclass(frozen=True)
class GameActionRuntimePolicy:
    min_confidence: int = 80
    low_confidence_reason: str = "missing_or_low_confidence_intent"
    quick_character_followup_limit: int = 2
    observation_character_followup_limit: int = 2
    observation_movement_followup_limit: int = 2
    story_guidance_beat_limit: int = 3
    movement_choice_followup_limit: int = 4
    character_choice_followup_limit: int = 4
    compound_followup_limit: int = 3
    scene_character_followup_limit: int = 2
    scene_movement_followup_limit: int = 2
    scene_total_followup_limit: int = 4
    dialogue_memory_type: str = "episodic"
    dialogue_memory_importance: float = 0.4
    dialogue_memory_tags: tuple[str, ...] = ("conversation", "player")


@dataclass(frozen=True)
class GameActionEffectPolicy:
    effect_type_key: str = "type"
    store_memory_effect_type: str = "store_memory"
    store_memory_character_id_key: str = "character_id"
    store_memory_content_key: str = "content"
    store_memory_type_key: str = "memory_type"
    store_memory_importance_key: str = "importance"
    store_memory_tags_key: str = "tags"
    save_character_state_effect_type: str = "save_character_state"
    save_character_state_character_id_key: str = "character_id"
    save_character_state_last_spoken_key: str = "last_spoken"
    move_player_effect_type: str = "move_player"
    move_player_target_location_id_key: str = "target_location_id"
    move_player_target_location_name_key: str = "target_location_name"
    create_character_effect_type: str = "create_character"
    create_character_name_key: str = "name"
    create_character_target_character_id_key: str = "target_character_id"
    create_character_archetype_key: str = "archetype"
    create_character_player_id_key: str = "player_id"
    create_character_location_id_key: str = "location_id"
    create_character_context_key: str = "context"
    create_character_establish_relationships_key: str = "establish_relationships"
    create_location_effect_type: str = "create_location"
    create_location_name_key: str = "name"
    create_location_target_location_id_key: str = "target_location_id"
    create_location_from_location_key: str = "from_location"

    def store_memory_effect(
        self,
        character_id: str,
        content: str,
        memory_type: str,
        importance: float,
        tags: List[str],
    ) -> Dict[str, Any]:
        return {
            self.effect_type_key: self.store_memory_effect_type,
            self.store_memory_character_id_key: character_id,
            self.store_memory_content_key: content,
            self.store_memory_type_key: memory_type,
            self.store_memory_importance_key: importance,
            self.store_memory_tags_key: tags,
        }

    def save_last_spoken_effect(self, character_id: str, last_spoken: str) -> Dict[str, Any]:
        return {
            self.effect_type_key: self.save_character_state_effect_type,
            self.save_character_state_character_id_key: character_id,
            self.save_character_state_last_spoken_key: last_spoken,
        }

    def move_player_effect(self, target_location_id: str, target_location_name: str) -> Dict[str, Any]:
        return {
            self.effect_type_key: self.move_player_effect_type,
            self.move_player_target_location_id_key: target_location_id,
            self.move_player_target_location_name_key: target_location_name,
        }

    def create_character_effect(
        self,
        name: str,
        target_character_id: str,
        archetype: str,
        player_id: str,
        location_id: str,
        context: str,
        establish_relationships: bool,
    ) -> Dict[str, Any]:
        return {
            self.effect_type_key: self.create_character_effect_type,
            self.create_character_name_key: name,
            self.create_character_target_character_id_key: target_character_id,
            self.create_character_archetype_key: archetype,
            self.create_character_player_id_key: player_id,
            self.create_character_location_id_key: location_id,
            self.create_character_context_key: context,
            self.create_character_establish_relationships_key: establish_relationships,
        }

    def create_location_effect(
        self,
        name: str,
        target_location_id: str,
        from_location: Optional[str],
    ) -> Dict[str, Any]:
        return {
            self.effect_type_key: self.create_location_effect_type,
            self.create_location_name_key: name,
            self.create_location_target_location_id_key: target_location_id,
            self.create_location_from_location_key: from_location,
        }


@dataclass(frozen=True)
class GameActionOutputPolicy:
    handled_tool_name_template: str = "game_action_{action}"
    handled_metadata_intent_key: str = "intent"
    handled_metadata_confidence_key: str = "confidence"
    unhandled_metadata_reason_key: str = "reason"
    unhandled_metadata_intent_key: str = "intent"
    unhandled_metadata_player_id_key: str = "player_id"
    observation_type_key: str = "type"
    location_preview_observation_type: str = "location_preview"
    location_preview_location_id_key: str = "location_id"
    location_preview_location_name_key: str = "location_name"
    location_preview_description_key: str = "description"
    character_response_observation_type: str = "character_response"
    character_response_character_id_key: str = "character_id"
    character_response_character_name_key: str = "character_name"
    character_response_message_key: str = "message"
    creation_plan_observation_type: str = "creation_plan"
    creation_plan_entity_key: str = "entity"
    creation_plan_name_key: str = "name"
    creation_plan_location_id_key: str = "location_id"
    creation_plan_from_location_key: str = "from_location"
    spawned_event_type_key: str = "type"
    planned_spawn_event_type: str = "planned_spawn"
    planned_spawn_entity_key: str = "entity"
    planned_spawn_name_key: str = "name"
    planned_spawn_location_id_key: str = "location_id"
    planned_spawn_from_location_key: str = "from_location"
    followup_type_key: str = "type"
    followup_reason_key: str = "reason"
    followup_target_character_id_key: str = "target_character_id"
    followup_target_character_name_key: str = "target_character_name"
    followup_target_location_id_key: str = "target_location_id"
    followup_target_location_name_key: str = "target_location_name"
    continue_sub_action_type: str = CONTINUE_SUB_ACTION
    continue_sub_action_text_key: str = "text"
    continue_sub_action_intent_key: str = "intent"
    continue_sub_action_action_type_key: str = "action_type"
    continue_sub_action_priority_key: str = "priority"
    continue_sub_action_execution_order_key: str = "execution_order"

    def location_preview_observation(
        self,
        location_id: str,
        location_name: str,
        description: str,
    ) -> Dict[str, Any]:
        return {
            self.observation_type_key: self.location_preview_observation_type,
            self.location_preview_location_id_key: location_id,
            self.location_preview_location_name_key: location_name,
            self.location_preview_description_key: description,
        }

    def character_response_observation(
        self,
        character_id: str,
        character_name: str,
        message: str,
    ) -> Dict[str, Any]:
        return {
            self.observation_type_key: self.character_response_observation_type,
            self.character_response_character_id_key: character_id,
            self.character_response_character_name_key: character_name,
            self.character_response_message_key: message,
        }

    def character_creation_observation(self, name: str, location_id: str) -> Dict[str, Any]:
        return {
            self.observation_type_key: self.creation_plan_observation_type,
            self.creation_plan_entity_key: "character",
            self.creation_plan_name_key: name,
            self.creation_plan_location_id_key: location_id,
        }

    def location_creation_observation(self, name: str, from_location: Optional[str]) -> Dict[str, Any]:
        return {
            self.observation_type_key: self.creation_plan_observation_type,
            self.creation_plan_entity_key: "location",
            self.creation_plan_name_key: name,
            self.creation_plan_from_location_key: from_location,
        }

    def planned_character_spawn_event(self, name: str, location_id: str) -> Dict[str, Any]:
        return {
            self.spawned_event_type_key: self.planned_spawn_event_type,
            self.planned_spawn_entity_key: "character",
            self.planned_spawn_name_key: name,
            self.planned_spawn_location_id_key: location_id,
        }

    def planned_location_spawn_event(self, name: str, from_location: Optional[str]) -> Dict[str, Any]:
        return {
            self.spawned_event_type_key: self.planned_spawn_event_type,
            self.planned_spawn_entity_key: "location",
            self.planned_spawn_name_key: name,
            self.planned_spawn_from_location_key: from_location,
        }

    def simple_followup(self, action_type: str, reason: Optional[str] = None) -> Dict[str, Any]:
        followup = {self.followup_type_key: action_type}
        if reason is not None:
            followup[self.followup_reason_key] = reason
        return followup

    def character_followup(
        self,
        action_type: str,
        target_character_id: str,
        target_character_name: str,
        reason: Optional[str] = None,
    ) -> Dict[str, Any]:
        followup = {
            self.followup_type_key: action_type,
            self.followup_target_character_id_key: target_character_id,
            self.followup_target_character_name_key: target_character_name,
        }
        if reason is not None:
            followup[self.followup_reason_key] = reason
        return followup

    def movement_followup(
        self,
        target_location_id: str,
        target_location_name: str,
        reason: Optional[str] = None,
    ) -> Dict[str, Any]:
        followup = {
            self.followup_type_key: SUGGEST_MOVEMENT,
            self.followup_target_location_id_key: target_location_id,
            self.followup_target_location_name_key: target_location_name,
        }
        if reason is not None:
            followup[self.followup_reason_key] = reason
        return followup

    def continue_sub_action_followup(self, sub_action: Any) -> Dict[str, Any]:
        return {
            self.followup_type_key: self.continue_sub_action_type,
            self.continue_sub_action_text_key: sub_action.description.strip(),
            self.continue_sub_action_intent_key: sub_action.intent,
            self.continue_sub_action_action_type_key: sub_action.action_type,
            self.continue_sub_action_priority_key: sub_action.priority,
            self.continue_sub_action_execution_order_key: sub_action.execution_order,
        }

    def handled_tool_name(self, action: str) -> str:
        return self.handled_tool_name_template.format(action=action)

    def handled_metadata(
        self,
        intent: IntentClassification,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        return {
            self.handled_metadata_intent_key: intent.intent,
            self.handled_metadata_confidence_key: intent.confidence,
            **(metadata or {}),
        }

    def unhandled_metadata(
        self,
        reason: str,
        intent: Optional[str] = None,
        player_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        metadata = {self.unhandled_metadata_reason_key: reason}
        if intent is not None:
            metadata[self.unhandled_metadata_intent_key] = intent
        if player_id is not None:
            metadata[self.unhandled_metadata_player_id_key] = player_id
        return metadata


@dataclass(frozen=True)
class GameActionMetadataPolicy:
    movement_target_location_key: str = "target_location"
    movement_success_key: str = "success"
    movement_reason_key: str = "reason"
    movement_available_connections_key: str = "available_connections"
    movement_missing_target_reason: str = "missing_target"
    movement_not_connected_reason: str = "not_connected"
    movement_unknown_location_reason: str = "unknown_location"
    character_target_key: str = "target_character"
    character_found_key: str = "found"
    character_reason_key: str = "reason"
    character_missing_target_reason: str = "missing_target"
    relationship_target_key: str = "target_character"
    relationship_count_key: str = "relationship_count"
    relationship_reason_key: str = "reason"
    relationship_missing_target_reason: str = "missing_target"
    creation_allowed_key: str = "allowed"
    creation_mode_key: str = "mode"
    creation_created_key: str = "created"
    creation_target_character_key: str = "target_character"
    creation_target_character_id_key: str = "target_character_id"
    creation_location_id_key: str = "location_id"
    creation_archetype_key: str = "archetype"
    creation_context_key: str = "context"
    creation_establish_relationships_key: str = "establish_relationships"
    creation_target_location_key: str = "target_location"
    creation_target_location_id_key: str = "target_location_id"
    creation_from_location_key: str = "from_location"
    simple_reason_key: str = "reason"
    menu_selection_number_key: str = "selection_number"
    empty_input_reason: str = "empty_input"
    unresolved_menu_selection_reason: str = "unresolved_menu_selection"
    information_query_reason: str = "needs_in_world_discovery"

    def movement_metadata(
        self,
        target_location: Optional[str],
        success: bool,
        reason: Optional[str] = None,
        available_connections: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        metadata = {
            self.movement_target_location_key: target_location,
            self.movement_success_key: success,
        }
        if reason is not None:
            metadata[self.movement_reason_key] = reason
        if available_connections is not None:
            metadata[self.movement_available_connections_key] = available_connections
        return metadata

    def character_lookup_metadata(
        self,
        target_character: Optional[str],
        found: bool,
        reason: Optional[str] = None,
    ) -> Dict[str, Any]:
        metadata = {
            self.character_target_key: target_character,
            self.character_found_key: found,
        }
        if reason is not None:
            metadata[self.character_reason_key] = reason
        return metadata

    def relationship_metadata(
        self,
        target_character: Optional[str],
        relationship_count: int,
        reason: Optional[str] = None,
    ) -> Dict[str, Any]:
        metadata = {
            self.relationship_target_key: target_character,
            self.relationship_count_key: relationship_count,
        }
        if reason is not None:
            metadata[self.relationship_reason_key] = reason
        return metadata

    def creation_denied_metadata(self, mode: str) -> Dict[str, Any]:
        return {
            self.creation_allowed_key: False,
            self.creation_mode_key: mode,
        }

    def character_creation_metadata(
        self,
        name: str,
        target_character_id: str,
        location_id: str,
        archetype: str,
        context: str,
        establish_relationships: bool,
    ) -> Dict[str, Any]:
        return {
            self.creation_allowed_key: True,
            self.creation_created_key: True,
            self.creation_target_character_key: name,
            self.creation_target_character_id_key: target_character_id,
            self.creation_location_id_key: location_id,
            self.creation_archetype_key: archetype,
            self.creation_context_key: context,
            self.creation_establish_relationships_key: establish_relationships,
        }

    def location_creation_metadata(
        self,
        name: str,
        target_location_id: str,
        from_location: Optional[str],
    ) -> Dict[str, Any]:
        return {
            self.creation_allowed_key: True,
            self.creation_created_key: True,
            self.creation_target_location_key: name,
            self.creation_target_location_id_key: target_location_id,
            self.creation_from_location_key: from_location,
        }

    def reason_metadata(self, reason: str) -> Dict[str, Any]:
        return {self.simple_reason_key: reason}

    def menu_selection_metadata(self, selection_number: Any) -> Dict[str, Any]:
        return {
            self.simple_reason_key: self.unresolved_menu_selection_reason,
            self.menu_selection_number_key: selection_number,
        }


class GameActionService:
    """Deterministic execution layer for high-confidence game intents."""

    MIN_CONFIDENCE = GameActionRuntimePolicy.min_confidence

    def __init__(
        self,
        handlers: Optional[Dict[str, GameActionHandler]] = None,
        location_policy: Optional[GameActionLocationPolicy] = None,
        creation_policy: Optional[GameActionCreationPolicy] = None,
        character_match_policy: Optional[CharacterMatchPolicy] = None,
        runtime_policy: Optional[GameActionRuntimePolicy] = None,
        effect_policy: Optional[GameActionEffectPolicy] = None,
        output_policy: Optional[GameActionOutputPolicy] = None,
        metadata_policy: Optional[GameActionMetadataPolicy] = None,
    ):
        self.location_policy = location_policy or GameActionLocationPolicy()
        self.creation_policy = creation_policy or GameActionCreationPolicy()
        self.character_match_policy = character_match_policy or CharacterMatchPolicy()
        self.runtime_policy = runtime_policy or GameActionRuntimePolicy()
        self.effect_policy = effect_policy or GameActionEffectPolicy()
        self.output_policy = output_policy or GameActionOutputPolicy()
        self.metadata_policy = metadata_policy or GameActionMetadataPolicy()
        self.handlers: Dict[str, GameActionHandler] = self._default_handlers()
        if handlers:
            self.handlers.update(handlers)

    def register_handler(self, intent_name: str, handler: GameActionHandler) -> None:
        self.handlers[intent_name] = handler

    def _default_handlers(self) -> Dict[str, GameActionHandler]:
        return {
            "empty_input": self._handle_empty_input,
            "menu_selection": self._handle_menu_selection,
            "system_help": self._handle_system_help,
            "observation": self._handle_observation,
            "guidance_request": self._handle_guidance_request,
            "information_query": self._handle_information_query,
            "movement": self._handle_movement,
            "dialogue": self._handle_dialogue,
            "character_creation": self._handle_character_creation,
            "location_creation": self._handle_location_creation,
            "character_status": self._handle_character_status,
            "relationship_query": self._handle_relationship_query,
        }

    async def execute(
        self,
        intent: Optional[IntentClassification],
        session_id: str,
        player_id: str,
        world_service: Any,
        character_service: Any,
        memory_service: Any,
        director_service: Any = None,
        game_mode_plan: Any = None,
        runtime_context: Optional[Dict[str, Any]] = None,
    ) -> GameActionResult:
        if not intent or intent.confidence < self.runtime_policy.min_confidence:
            return GameActionResult(
                handled=False,
                metadata=self.output_policy.unhandled_metadata(self.runtime_policy.low_confidence_reason),
            )

        handler = self.handlers.get(intent.intent)
        if handler:
            context = GameActionContext(
                intent=intent,
                session_id=session_id,
                player_id=player_id,
                world_service=world_service,
                character_service=character_service,
                memory_service=memory_service,
                director_service=director_service,
                game_mode_plan=game_mode_plan,
                runtime_context=runtime_context or {},
            )
            result = handler(context)
            if inspect.isawaitable(result):
                result = await result
            return result

        return GameActionResult(
            handled=False,
            metadata=self.output_policy.unhandled_metadata(
                "intent_requires_agent",
                intent=intent.intent,
                player_id=player_id,
            ),
        )

    async def _handle_empty_input(self, context: GameActionContext) -> GameActionResult:
        intent = context.intent
        return self._handled(
            intent,
            "empty_input",
            "你还没有输入行动。可以观察周围、选择一个可选行动，或直接描述你想做什么。",
            self.metadata_policy.reason_metadata(self.metadata_policy.empty_input_reason),
            followup_actions=[
                *self._nearby_character_followups(
                    intent,
                    SUGGEST_DIALOGUE,
                )[: self.runtime_policy.quick_character_followup_limit],
                self.output_policy.simple_followup(SUGGEST_OBSERVATION, reason="empty_input"),
                self.output_policy.simple_followup(SUGGEST_GUIDANCE, reason="empty_input"),
            ],
        )

    async def _handle_menu_selection(self, context: GameActionContext) -> GameActionResult:
        intent = context.intent
        selection_number = intent.metadata.get("selection_number")
        return self._handled(
            intent,
            "invalid_menu_selection",
            (
                f"没有找到第 {selection_number} 个可选行动。"
                if selection_number
                else "没有找到对应的可选行动。"
            ) + "你可以重新输入选项编号，或先观察周围确认当前可做的事。",
            self.metadata_policy.menu_selection_metadata(selection_number),
            followup_actions=[
                self.output_policy.simple_followup(SUGGEST_OBSERVATION, reason="unresolved_menu_selection"),
                self.output_policy.simple_followup(SUGGEST_GUIDANCE, reason="unresolved_menu_selection"),
            ],
        )

    async def _handle_system_help(self, context: GameActionContext) -> GameActionResult:
        return self._handled(
            context.intent,
            "system_help",
            (
                "可用行动示例：观察周围、前往某地、与角色交谈、查看角色状态、"
                "询问剧情指引，或直接描述你想做的事。"
            ),
            followup_actions=[
                self.output_policy.simple_followup(SUGGEST_OBSERVATION, reason="system_help"),
                self.output_policy.simple_followup(SUGGEST_GUIDANCE, reason="system_help"),
            ],
        )

    async def _handle_observation(self, context: GameActionContext) -> GameActionResult:
        loc = await context.world_service.get_current_location(context.session_id)
        nearby = context.character_service.get_nearby_characters(loc.id, context.session_id) if loc else []
        followups = []
        for character in nearby[: self.runtime_policy.observation_character_followup_limit]:
            followups.append(self.output_policy.character_followup(
                SUGGEST_DIALOGUE,
                target_character_id=character.id,
                target_character_name=character.name,
            ))
        if loc and getattr(loc, "connections", None):
            for connection_id in loc.connections[: self.runtime_policy.observation_movement_followup_limit]:
                target = await context.world_service.get_location(context.session_id, connection_id)
                followups.append(self.output_policy.movement_followup(
                    target_location_id=connection_id,
                    target_location_name=target.name if target else connection_id,
                ))
        followups.append(self.output_policy.simple_followup(SUGGEST_GUIDANCE))
        return self._handled(
            context.intent,
            "observation",
            await self._format_world_state(
                context.session_id,
                context.world_service,
                context.character_service,
            ),
            followup_actions=followups,
        )

    async def _handle_guidance_request(self, context: GameActionContext) -> GameActionResult:
        return self._handled(
            context.intent,
            "guidance",
            self._format_story_guidance(context.session_id, context.director_service),
            followup_actions=await self._scene_followups(
                context.session_id,
                context.world_service,
                context.character_service,
                include_observation=True,
                reason="guidance_request",
            ),
        )

    async def _handle_information_query(self, context: GameActionContext) -> GameActionResult:
        intent = context.intent
        return self._handled(
            intent,
            "information_query",
            "这个问题需要在当前场景中寻找答案。你可以先观察周围，或询问附近角色来获得更可靠的线索。",
            self.metadata_policy.reason_metadata(self.metadata_policy.information_query_reason),
            followup_actions=[
                *self._nearby_character_followups(
                    intent,
                    SUGGEST_DIALOGUE,
                )[: self.runtime_policy.quick_character_followup_limit],
                self.output_policy.simple_followup(SUGGEST_OBSERVATION, reason="information_query"),
                self.output_policy.simple_followup(SUGGEST_GUIDANCE, reason="information_query"),
            ],
        )

    async def _handle_movement(self, context: GameActionContext) -> GameActionResult:
        return await self._execute_movement(
            context.intent,
            context.session_id,
            context.world_service,
        )

    async def _handle_dialogue(self, context: GameActionContext) -> GameActionResult:
        intent = context.intent
        if intent.target_character:
            return await self._execute_dialogue(
                intent,
                context.session_id,
                context.player_id,
                context.world_service,
                context.character_service,
                context.director_service,
                context.runtime_context or {},
            )

        followups = self._character_choice_followups(intent, SUGGEST_DIALOGUE)
        return self._handled(
            intent,
            "dialogue_choice",
            "你想和哪个角色交谈？请选择附近角色，或先观察周围确认当前可交谈对象。",
            self.metadata_policy.character_lookup_metadata(
                target_character=None,
                found=False,
                reason=self.metadata_policy.character_missing_target_reason,
            ),
            followup_actions=followups,
        )

    async def _handle_character_creation(self, context: GameActionContext) -> GameActionResult:
        return await self._execute_character_creation(
            context.intent,
            context.session_id,
            context.player_id,
            context.world_service,
            context.character_service,
            context.memory_service,
            context.game_mode_plan,
        )

    async def _handle_location_creation(self, context: GameActionContext) -> GameActionResult:
        return await self._execute_location_creation(
            context.intent,
            context.session_id,
            context.world_service,
            context.game_mode_plan,
        )

    async def _handle_character_status(self, context: GameActionContext) -> GameActionResult:
        return self._execute_character_status(
            context.intent,
            context.session_id,
            context.character_service,
        )

    async def _handle_relationship_query(self, context: GameActionContext) -> GameActionResult:
        return self._execute_relationship_query(
            context.intent,
            context.session_id,
            context.character_service,
            context.memory_service,
        )

    async def _format_world_state(self, session_id: str, world_service: Any, character_service: Any) -> str:
        loc = await world_service.get_current_location(session_id)
        if not loc:
            return "当前位置未知，世界状态尚未初始化。"

        chars = character_service.get_nearby_characters(loc.id, session_id)
        movement_targets = await self._available_movement_targets(
            session_id,
            world_service,
            list(getattr(loc, "connections", []) or []),
        )
        lines = [
            f"📍 {loc.name}",
            loc.description,
        ]
        if getattr(loc, "atmosphere", None):
            lines.append(f"氛围：{loc.atmosphere}")
        if movement_targets:
            lines.append(f"可前往：{', '.join(name for _, name in movement_targets)}")
        elif getattr(loc, "connections", None):
            lines.append(f"可前往：{', '.join(loc.connections)}")
        if chars:
            lines.append(f"附近角色：{', '.join(char.name for char in chars)}")
        else:
            lines.append("附近暂时没有可交谈的角色。")

        return "\n".join(lines)

    def _format_story_guidance(self, session_id: str, director_service: Any) -> str:
        if not director_service:
            return "剧情指导系统当前不可用。"

        outline = director_service.get_outline(session_id)
        beats = director_service.get_current_beats(session_id)
        lines = ["📖 当前剧情指导"]
        if outline:
            lines.append(f"主题：{outline.theme}")
            if outline.acts:
                current_index = max(0, min(outline.current_act - 1, len(outline.acts) - 1))
                lines.append(f"当前章节：{outline.acts[current_index].get('title', '未命名章节')}")
        if beats:
            lines.append("活跃剧情节点：")
            for beat in beats[: self.runtime_policy.story_guidance_beat_limit]:
                lines.append(f"- {beat.title}: {beat.description}")
        else:
            lines.append("当前没有活跃剧情节点，可以自由探索。")

        return "\n".join(lines)

    async def _execute_movement(
        self,
        intent: IntentClassification,
        session_id: str,
        world_service: Any,
    ) -> GameActionResult:
        current_location = await world_service.get_current_location(session_id)
        current_connections = list(getattr(current_location, "connections", []) or [])
        if not intent.target_location:
            movement_targets = await self._available_movement_targets(
                session_id,
                world_service,
                current_connections,
            )
            followups = [
                self.output_policy.movement_followup(
                    target_location_id=location_id,
                    target_location_name=location_name,
                    reason="choose_exit",
                )
                for location_id, location_name in movement_targets[
                    : self.runtime_policy.movement_choice_followup_limit
                ]
            ]
            if not followups:
                followups = [self.output_policy.simple_followup(SUGGEST_OBSERVATION, reason="no_known_exits")]

            current_name = current_location.name if current_location else "当前位置"
            exit_names = ", ".join(location_name for _, location_name in movement_targets)
            response = (
                f"{current_name} 可前往：{exit_names}。请选择一个目的地。"
                if exit_names
                else f"{current_name} 暂时没有明确出口。先观察周围，寻找可离开的路线。"
            )
            return self._handled(
                intent,
                "movement_choice",
                response,
                self.metadata_policy.movement_metadata(
                    target_location=None,
                    success=False,
                    reason=self.metadata_policy.movement_missing_target_reason,
                    available_connections=current_connections,
                ),
                followup_actions=followups,
            )

        target = await world_service.get_location(session_id, intent.target_location)
        is_connected = False
        if target:
            is_connected = not current_connections or target.id in current_connections

        if target and is_connected:
            return self._handled(
                intent,
                "movement",
                f"你前往 {target.name}。\n\n{target.description}",
                self.metadata_policy.movement_metadata(target_location=target.id, success=True),
                observations=[self.output_policy.location_preview_observation(
                    location_id=target.id,
                    location_name=target.name,
                    description=target.description,
                )],
                state_effects=[self.effect_policy.move_player_effect(
                    target_location_id=target.id,
                    target_location_name=target.name,
                )],
                followup_actions=[self.output_policy.simple_followup(
                    SUGGEST_OBSERVATION,
                    reason="new_location",
                )],
            )

        if target and not is_connected:
            followups = [
                self.output_policy.movement_followup(
                    target_location_id=location_id,
                    target_location_name=location_name,
                )
                for location_id, location_name in await self._available_movement_targets(
                    session_id,
                    world_service,
                    current_connections,
                )
            ]
            if not followups:
                followups = [self.output_policy.simple_followup(SUGGEST_OBSERVATION, reason="no_connected_exits")]

            current_name = current_location.name if current_location else "当前位置"
            return self._handled(
                intent,
                "movement",
                f"{current_name} 暂时没有通往 {target.name} 的直接路线。先观察周围，找出可用出口。",
                self.metadata_policy.movement_metadata(
                    target_location=target.id,
                    success=False,
                    reason=self.metadata_policy.movement_not_connected_reason,
                    available_connections=current_connections,
                ),
                followup_actions=followups,
            )

        return self._handled(
            intent,
            "movement",
            f"没有找到可前往的地点：{intent.target_location}。你可以先观察周围，确认可用出口。",
            self.metadata_policy.movement_metadata(
                target_location=intent.target_location,
                success=False,
                reason=self.metadata_policy.movement_unknown_location_reason,
            ),
            followup_actions=[self.output_policy.simple_followup(SUGGEST_OBSERVATION, reason="unknown_location")],
        )

    async def _execute_dialogue(
        self,
        intent: IntentClassification,
        session_id: str,
        player_id: str,
        world_service: Any,
        character_service: Any,
        director_service: Any,
        runtime_context: Dict[str, Any],
    ) -> GameActionResult:
        character = await self._resolve_character(
            intent.target_character,
            session_id,
            world_service,
            character_service,
        )
        if not character:
            nearby_names = await self._nearby_character_names(session_id, world_service, character_service)
            suffix = f"附近角色：{', '.join(nearby_names)}。" if nearby_names else "当前位置没有可交谈角色。"
            return self._handled(
                intent,
                "dialogue",
                f"没有找到角色：{intent.target_character}。{suffix}",
                self.metadata_policy.character_lookup_metadata(
                    target_character=intent.target_character,
                    found=False,
                ),
                followup_actions=[self.output_policy.simple_followup(SUGGEST_OBSERVATION, reason="missing_character")],
            )

        message = intent.metadata.get("message") or intent.input_text
        dialogue_context = get_context_builder_service().build_dialogue_context(
            session_id=session_id,
            character_id=character.id,
            player_input=message,
        )
        current_location = await world_service.get_current_location(session_id)
        context = {
            "player_id": player_id,
            "location": current_location,
            "director_guidance": getattr(director_service, "current_guidance", None),
            "available_locations": self._dialogue_available_locations(intent, current_location),
            "nearby_characters": intent.metadata.get("nearby_characters", []),
            **dialogue_context,
        }
        context.update({key: value for key, value in runtime_context.items() if value is not None})
        response = await self._generate_dialogue_response(
            character_service,
            character.id,
            message,
            session_id,
            context,
        )
        return self._handled(
            intent,
            "dialogue",
            f"🗣️ {character.name}: \"{response}\"",
            self.metadata_policy.character_lookup_metadata(
                target_character=character.id,
                found=True,
            ),
            observations=[self.output_policy.character_response_observation(
                character_id=character.id,
                character_name=character.name,
                message=response,
            )],
            state_effects=[
                self.effect_policy.store_memory_effect(
                    character_id=character.id,
                    content=f"玩家说: {message}。我回答了: {response}",
                    memory_type=self.runtime_policy.dialogue_memory_type,
                    importance=self.runtime_policy.dialogue_memory_importance,
                    tags=list(self.runtime_policy.dialogue_memory_tags),
                ),
                self.effect_policy.save_last_spoken_effect(
                    character_id=character.id,
                    last_spoken=response,
                ),
            ],
            followup_actions=[
                self.output_policy.character_followup(
                    SUGGEST_STATUS,
                    target_character_id=character.id,
                    target_character_name=character.name,
                ),
                self.output_policy.simple_followup(SUGGEST_GUIDANCE),
            ],
        )

    async def _execute_character_creation(
        self,
        intent: IntentClassification,
        session_id: str,
        player_id: str,
        world_service: Any,
        character_service: Any,
        memory_service: Any,
        game_mode_plan: Any = None,
    ) -> GameActionResult:
        if game_mode_plan and not getattr(game_mode_plan, "allow_dynamic_creation", True):
            return self._handled(
                intent,
                "character_creation",
                "当前游戏模式限制动态创建新角色。请先围绕当前剧情节点推进。",
                self.metadata_policy.creation_denied_metadata(
                    mode=getattr(game_mode_plan, "mode", "unknown"),
                ),
            )

        name = intent.target_character or intent.metadata.get("name") or self._extract_creation_name(intent)
        archetype = intent.metadata.get("archetype", self.creation_policy.default_character_archetype)
        establish_relationships = intent.metadata.get(
            "establish_relationships",
            self.creation_policy.default_establish_relationships,
        )
        current_location = await world_service.get_current_location(session_id)
        location_id = self.location_policy.character_creation_location_id(current_location)

        nearby_chars = character_service.get_nearby_characters(location_id, session_id)
        existing_names = [char.name for char in nearby_chars]
        creation_context = intent.metadata.get("context", self.creation_policy.default_creation_context)
        context_with_chars = self.creation_policy.context_with_nearby_characters(
            creation_context,
            existing_names,
        )

        target_character_id = self.creation_policy.target_entity_id(name)
        return self._handled(
            intent,
            "character_creation",
            (
                f"✨ 新角色创建计划已确认：{name} 将出现在 "
                f"{current_location.name if current_location else '附近'}。"
            ),
            self.metadata_policy.character_creation_metadata(
                name=name,
                target_character_id=target_character_id,
                location_id=location_id,
                archetype=archetype,
                context=context_with_chars,
                establish_relationships=establish_relationships,
            ),
            observations=[self.output_policy.character_creation_observation(
                name=name,
                location_id=location_id,
            )],
            state_effects=[self.effect_policy.create_character_effect(
                name=name,
                target_character_id=target_character_id,
                archetype=archetype,
                player_id=player_id,
                location_id=location_id,
                context=context_with_chars,
                establish_relationships=establish_relationships,
            )],
            spawned_events=[self.output_policy.planned_character_spawn_event(
                name=name,
                location_id=location_id,
            )],
            followup_actions=[
                self.output_policy.character_followup(
                    SUGGEST_DIALOGUE,
                    target_character_id=target_character_id,
                    target_character_name=name,
                    reason="new_character_created",
                ),
                self.output_policy.character_followup(
                    SUGGEST_STATUS,
                    target_character_id=target_character_id,
                    target_character_name=name,
                    reason="new_character_created",
                ),
            ],
        )

    async def _execute_location_creation(
        self,
        intent: IntentClassification,
        session_id: str,
        world_service: Any,
        game_mode_plan: Any = None,
    ) -> GameActionResult:
        if game_mode_plan and not getattr(game_mode_plan, "allow_dynamic_creation", True):
            return self._handled(
                intent,
                "location_creation",
                "当前游戏模式限制动态创建新地点。请先围绕当前剧情节点推进。",
                self.metadata_policy.creation_denied_metadata(
                    mode=getattr(game_mode_plan, "mode", "unknown"),
                ),
            )

        name = intent.target_location or intent.metadata.get("name") or self._extract_creation_name(intent)
        current_location = await world_service.get_current_location(session_id)
        target_location_id = self.creation_policy.target_entity_id(name)
        return self._handled(
            intent,
            "location_creation",
            (
                f"🌍 新地点创建计划已确认：{name} 将可以从 "
                f"{current_location.name if current_location else '当前位置'} 到达。"
            ),
            self.metadata_policy.location_creation_metadata(
                name=name,
                target_location_id=target_location_id,
                from_location=current_location.id if current_location else None,
            ),
            observations=[self.output_policy.location_creation_observation(
                name=name,
                from_location=current_location.id if current_location else None,
            )],
            state_effects=[self.effect_policy.create_location_effect(
                name=name,
                target_location_id=target_location_id,
                from_location=current_location.id if current_location else None,
            )],
            spawned_events=[self.output_policy.planned_location_spawn_event(
                name=name,
                from_location=current_location.id if current_location else None,
            )],
            followup_actions=[
                self.output_policy.movement_followup(
                    target_location_id=target_location_id,
                    target_location_name=name,
                    reason="new_location_created",
                ),
                self.output_policy.simple_followup(
                    SUGGEST_OBSERVATION,
                    reason="after_location_creation",
                ),
            ],
        )

    def _execute_character_status(
        self,
        intent: IntentClassification,
        session_id: str,
        character_service: Any,
    ) -> GameActionResult:
        if not intent.target_character:
            followups = self._character_choice_followups(intent, SUGGEST_STATUS)
            return self._handled(
                intent,
                "character_status",
                "你想查看哪个角色的状态？",
                self.metadata_policy.character_lookup_metadata(
                    target_character=None,
                    found=False,
                    reason=self.metadata_policy.character_missing_target_reason,
                ),
                followup_actions=followups,
            )

        character = character_service.get_character(intent.target_character, session_id=session_id)
        state = character_service.get_character_state(intent.target_character, session_id)
        if character and state:
            emotion = state.emotional_state.get_dominant_emotion()
            goals = ", ".join(state.current_goals) if state.current_goals else "暂无明确目标"
            response = (
                f"📋 {character.name}\n"
                f"{character.description}\n"
                f"当前主要情绪：{emotion}\n"
                f"当前目标：{goals}"
            )
        elif character:
            response = f"📋 {character.name}\n{character.description}\n当前没有可用状态记录。"
        else:
            response = f"没有找到角色：{intent.target_character}。"

        return self._handled(
            intent,
            "character_status",
            response,
            self.metadata_policy.character_lookup_metadata(
                target_character=intent.target_character,
                found=bool(character),
            ),
        )

    def _execute_relationship_query(
        self,
        intent: IntentClassification,
        session_id: str,
        character_service: Any,
        memory_service: Any,
    ) -> GameActionResult:
        if not intent.target_character:
            followups = self._character_choice_followups(intent, SUGGEST_RELATIONSHIP)
            return self._handled(
                intent,
                "relationship_query",
                "你想查看哪个角色的关系？",
                self.metadata_policy.relationship_metadata(
                    target_character=None,
                    relationship_count=0,
                    reason=self.metadata_policy.relationship_missing_target_reason,
                ),
                followup_actions=followups,
            )

        character = character_service.get_character(intent.target_character, session_id=session_id)
        relationships = memory_service.get_all_relationships(intent.target_character, session_id)
        if not character:
            response = f"没有找到角色：{intent.target_character}。"
        elif not relationships:
            response = f"{character.name} 还没有形成显著关系。"
        else:
            lines = [f"📊 {character.name} 的关系"]
            for target_id, rel in relationships.items():
                target = character_service.get_character(target_id, session_id=session_id)
                target_name = target.name if target else target_id
                lines.append(
                    f"- {target_name}: {rel.relationship_type} "
                    f"(信任 {rel.trust:.1f}, 好感 {rel.affection:.1f})"
                )
            response = "\n".join(lines)

        return self._handled(
            intent,
            "relationship_query",
            response,
            self.metadata_policy.relationship_metadata(
                target_character=intent.target_character,
                relationship_count=len(relationships or {}),
            ),
        )

    def _character_choice_followups(
        self,
        intent: IntentClassification,
        action_type: str,
    ) -> List[Dict[str, Any]]:
        followups = self._nearby_character_followups(intent, action_type)
        if not followups:
            followups.append(self.output_policy.simple_followup(
                SUGGEST_OBSERVATION,
                reason="missing_character_target",
            ))
        return followups

    def _nearby_character_followups(
        self,
        intent: IntentClassification,
        action_type: str,
    ) -> List[Dict[str, Any]]:
        followups: List[Dict[str, Any]] = []
        for character in intent.metadata.get("nearby_characters", [])[
            : self.runtime_policy.character_choice_followup_limit
        ]:
            character_id = character.get("id")
            character_name = character.get("name") or character_id
            if not character_id:
                continue
            followups.append(self.output_policy.character_followup(
                action_type,
                target_character_id=character_id,
                target_character_name=character_name,
                reason="clarify_character_target",
            ))
        return followups

    def _handled(
        self,
        intent: IntentClassification,
        action: str,
        response: str,
        metadata: Optional[Dict[str, Any]] = None,
        observations: Optional[List[Dict[str, Any]]] = None,
        state_effects: Optional[List[Dict[str, Any]]] = None,
        spawned_events: Optional[List[Dict[str, Any]]] = None,
        followup_actions: Optional[List[Dict[str, Any]]] = None,
    ) -> GameActionResult:
        combined_followups = [
            *self._compound_followups(intent),
            *(followup_actions or []),
        ]
        return GameActionResult(
            handled=True,
            action=action,
            response=response,
            response_fragment=response,
            tools_used=[self.output_policy.handled_tool_name(action)],
            metadata=self.output_policy.handled_metadata(intent, metadata),
            observations=observations or [],
            state_effects=state_effects or [],
            spawned_events=spawned_events or [],
            followup_actions=combined_followups,
        )

    def _compound_followups(self, intent: IntentClassification) -> List[Dict[str, Any]]:
        if not intent.is_compound_action or len(intent.sub_actions) <= 1:
            return []

        followups: List[Dict[str, Any]] = []
        for sub_action in sorted(intent.sub_actions[1:], key=lambda item: item.execution_order)[
            : self.runtime_policy.compound_followup_limit
        ]:
            text = sub_action.description.strip()
            if not text:
                continue
            followups.append(self.output_policy.continue_sub_action_followup(sub_action))
        return followups

    async def _resolve_character(
        self,
        character_name: str,
        session_id: str,
        world_service: Any,
        character_service: Any,
    ) -> Optional[Any]:
        if not character_name:
            return None

        match_policy = self.character_match_policy
        normalized = match_policy.normalize_name(character_name)
        candidate_id = match_policy.normalize_lookup_id(character_name)
        character = (
            character_service.get_character(candidate_id, session_id=session_id)
            or character_service.get_character(character_name, session_id=session_id)
        )
        if character:
            return character

        candidates: List[Any] = []
        loc = await world_service.get_current_location(session_id)
        if loc:
            candidates.extend(character_service.get_nearby_characters(loc.id, session_id))
        if hasattr(character_service, "db") and hasattr(character_service.db, "get_session_characters"):
            candidates.extend(character_service.db.get_session_characters(session_id))

        best_match = None
        best_score = 0
        for candidate in candidates:
            candidate_name = match_policy.normalize_name(candidate.name)
            score = match_policy.score(normalized, candidate_name)

            if score > best_score:
                best_score = score
                best_match = character_service.get_character(candidate.id, session_id=session_id) or candidate

        return best_match if match_policy.is_match(best_score) else None

    async def _nearby_character_names(
        self,
        session_id: str,
        world_service: Any,
        character_service: Any,
    ) -> List[str]:
        loc = await world_service.get_current_location(session_id)
        if not loc:
            return []
        return [character.name for character in character_service.get_nearby_characters(loc.id, session_id)]

    def _dialogue_available_locations(
        self,
        intent: IntentClassification,
        current_location: Any,
    ) -> List[Dict[str, Any]]:
        current_location_id = getattr(current_location, "id", None) or intent.metadata.get("current_location_id")
        locations: List[Dict[str, Any]] = []
        for location in intent.metadata.get("available_locations", []) or []:
            if not isinstance(location, dict):
                continue
            location_id = location.get("id")
            if not location_id or location_id == current_location_id:
                continue
            locations.append(location)
        return locations

    async def _available_movement_targets(
        self,
        session_id: str,
        world_service: Any,
        current_connections: List[str],
    ) -> List[tuple[str, str]]:
        available: List[tuple[str, str]] = []
        for location_id in current_connections:
            location = await world_service.get_location(session_id, location_id)
            if location:
                available.append((location.id, location.name))
        return available

    async def _scene_followups(
        self,
        session_id: str,
        world_service: Any,
        character_service: Any,
        include_observation: bool = False,
        reason: str = "scene_context",
    ) -> List[Dict[str, Any]]:
        followups: List[Dict[str, Any]] = []
        loc = await world_service.get_current_location(session_id)
        if loc:
            for character in character_service.get_nearby_characters(
                loc.id,
                session_id,
            )[: self.runtime_policy.scene_character_followup_limit]:
                followups.append(self.output_policy.character_followup(
                    SUGGEST_DIALOGUE,
                    target_character_id=character.id,
                    target_character_name=character.name,
                    reason=reason,
                ))
            movement_targets = await self._available_movement_targets(
                session_id,
                world_service,
                list(getattr(loc, "connections", []) or []),
            )
            for location_id, location_name in movement_targets[
                : self.runtime_policy.scene_movement_followup_limit
            ]:
                followups.append(self.output_policy.movement_followup(
                    target_location_id=location_id,
                    target_location_name=location_name,
                    reason=reason,
                ))

        if include_observation:
            followups.append(self.output_policy.simple_followup(SUGGEST_OBSERVATION, reason=reason))

        return followups[
            : self.runtime_policy.scene_total_followup_limit
        ] or [self.output_policy.simple_followup(SUGGEST_OBSERVATION, reason=reason)]

    async def _generate_dialogue_response(
        self,
        character_service: Any,
        character_id: str,
        message: str,
        session_id: str,
        context: Dict[str, Any],
    ) -> str:
        generate = character_service.generate_character_response
        try:
            signature = inspect.signature(generate)
        except (TypeError, ValueError):
            signature = None

        kwargs = {
            "character_id": character_id,
            "player_input": message,
            "session_id": session_id,
            "context": context,
        }
        if signature and "persist_effects" in signature.parameters:
            kwargs["persist_effects"] = False

        return await generate(**kwargs)

    def _extract_creation_name(self, intent: IntentClassification) -> str:
        return self.creation_policy.extract_creation_name(intent.input_text)
