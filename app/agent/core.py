import os
from dataclasses import dataclass
from typing import Callable, List, Any, Dict, Optional
from dotenv import load_dotenv
from loguru import logger
from pydantic import BaseModel, Field
from pydantic_ai import Agent, RunContext, ModelRequest, UserPromptPart, ModelResponse, TextPart, ModelMessage

# Load environment variables at the very beginning
current_dir = os.path.dirname(os.path.abspath(__file__))
env_path = os.path.abspath(os.path.join(current_dir, "../../../.env"))
if os.path.exists(env_path):
    load_dotenv(dotenv_path=env_path)
else:
    env_path = os.path.abspath(os.path.join(current_dir, "../../../../.env"))
    load_dotenv(dotenv_path=env_path)


class GameAgentResult(BaseModel):
    response: str
    thought: str
    tools_used: List[str]
    debug_info: List[Dict[str, Any]] = Field(default_factory=list)
    tool_stats: Dict[str, Any] = Field(default_factory=dict)
    director_intervention: Dict[str, Any] | None = None
    pipeline_events: List[Dict[str, str]] = Field(default_factory=list)
    action_plan: Dict[str, Any] | None = None
    game_action_result: Dict[str, Any] | None = None
    applied_state_effects: List[Dict[str, Any]] = Field(default_factory=list)


from app.services.llm import LLMService

def _default_agent_model_provider(model_type: str) -> Any:
    return LLMService.get_model(model_type=model_type)


from app.prompts import GAME_AGENT_SYSTEM_PROMPT
from app.core.character_matching import CharacterMatchPolicy
from app.services.game_action import GameActionService
from app.services.game_mode import GameModePlan
from app.services.intent import IntentClassification
from app.services.context_builder import get_context_builder_service
from app.services.action_plan import append_planned_tool_call, build_action_plan


@dataclass(frozen=True)
class ResponseBudget:
    max_chars: int
    style: str

    def as_tuple(self) -> tuple[int, str]:
        return self.max_chars, self.style


class ResponseBudgetPolicy:
    def __init__(
        self,
        intent_budgets: Optional[Dict[str, ResponseBudget | tuple[int, str]]] = None,
        default_budget: ResponseBudget | tuple[int, str] = ResponseBudget(320, "concise"),
    ):
        self.default_budget = self._coerce_budget(default_budget)
        self.intent_budgets: Dict[str, ResponseBudget] = self._default_intent_budgets()
        if intent_budgets:
            for intent_name, budget in intent_budgets.items():
                self.register_intent_budget(intent_name, budget)

    def register_intent_budget(
        self,
        intent_name: str,
        budget: ResponseBudget | tuple[int, str],
    ) -> None:
        normalized = (intent_name or "").strip()
        if normalized:
            self.intent_budgets[normalized] = self._coerce_budget(budget)

    def resolve(self, intent: IntentClassification | None) -> ResponseBudget:
        if not intent:
            return self.default_budget
        return self.intent_budgets.get(intent.intent, self.default_budget)

    def _default_intent_budgets(self) -> Dict[str, ResponseBudget]:
        return {
            "menu_selection": ResponseBudget(520, "structured"),
            "guidance_request": ResponseBudget(520, "structured"),
            "system_help": ResponseBudget(520, "structured"),
            "observation": ResponseBudget(420, "immersive"),
            "movement": ResponseBudget(420, "immersive"),
            "character_status": ResponseBudget(520, "informational"),
            "relationship_query": ResponseBudget(520, "informational"),
            "character_creation": ResponseBudget(420, "celebratory"),
            "location_creation": ResponseBudget(420, "celebratory"),
            "dialogue": ResponseBudget(360, "character"),
        }

    def _coerce_budget(self, budget: ResponseBudget | tuple[int, str]) -> ResponseBudget:
        if isinstance(budget, ResponseBudget):
            return budget
        max_chars, style = budget
        return ResponseBudget(max_chars=max_chars, style=style)


_response_budget_policy = ResponseBudgetPolicy()


@dataclass(frozen=True)
class AgentOutputPolicy:
    terminal_tools: tuple[str, ...] = (
        "talk_to",
        "look_around",
        "get_world_state",
        "move_to",
        "check_character_status",
        "check_relationships",
        "get_story_guidance",
        "create_character",
        "create_location",
    )
    empty_response_text: str = "..."
    response_cleaner: Callable[[str], str] = LLMService.clean_response

    def is_terminal_tool(self, tool_name: Any) -> bool:
        return str(tool_name or "") in self.terminal_tools

    def clean_response(self, output: str) -> str:
        return self.response_cleaner(output).strip()


_agent_output_policy = AgentOutputPolicy()


@dataclass(frozen=True)
class AgentOrchestrationPolicy:
    deterministic_confidence_threshold: int = 80
    agent_tool_confidence: int = 100
    story_guidance_beat_limit: int = 3
    default_game_mode: str = "unknown"
    default_story_adherence: float = 0.5
    default_pacing: str = "normal"
    default_tension_level: float = 0.5
    deterministic_tool_success_rate: int = 100
    lightweight_history_event_limit: int = 6
    duplicate_history_preview_chars: int = 20
    tool_success_rate_with_tools: int = 100
    tool_success_rate_without_tools: int = 0
    reasoning_disabled_text: str = "Reasoning disabled"
    fallback_processing_thought: str = "Processing completed successfully"
    agent_error_response: str = "I encountered an error while processing your request. Please try again."
    agent_error_stage: str = "intent"
    agent_error_status: str = "error"
    stage_intent: str = "intent"
    stage_director: str = "director"
    stage_domain: str = "domain"
    stage_narrative: str = "narrative"
    status_processing: str = "processing"
    status_completed: str = "completed"
    intent_analyzing_message: str = "Analyzing player intent"
    intent_classified_message_template: str = "Intent classified as {intent} ({confidence}%)"
    director_initial_message: str = "Evaluating narrative direction"
    director_skipped_deterministic_message: str = "Director skipped for deterministic action"
    director_evaluation_completed_message: str = "Director evaluation completed"
    director_skipped_mode_message_template: str = "Director skipped for {mode} mode"
    director_unavailable_message: str = "Director unavailable"
    domain_processing_message: str = "Running world and character tools"
    domain_deterministic_message: str = "Handled by deterministic game logic"
    domain_completed_message: str = "Domain execution completed"
    narrative_rendered_message: str = "Narrative rendered"
    deterministic_thought_template: str = "Deterministic game action handled: {action}"
    debug_game_action_resolution_type: str = "game_action_resolution"

    def tool_success_rate(self, total_executions: int) -> int:
        return (
            self.tool_success_rate_with_tools
            if total_executions > 0
            else self.tool_success_rate_without_tools
        )

    def reasoning_summary(
        self,
        thoughts: List[str],
        final_response: str,
        reasoning_enabled: bool,
    ) -> str:
        if not reasoning_enabled:
            return self.reasoning_disabled_text
        summary = " | ".join([thought for thought in thoughts if thought != final_response])
        return summary or self.fallback_processing_thought

    def pipeline_event(self, stage: str, status: str, message: str) -> Dict[str, str]:
        return {"stage": stage, "status": status, "message": message}

    def intent_message(self, intent: Optional[IntentClassification]) -> str:
        if not intent:
            return self.intent_analyzing_message
        return self.intent_classified_message_template.format(
            intent=intent.intent,
            confidence=intent.confidence,
        )

    def deterministic_thought(self, action: str) -> str:
        return self.deterministic_thought_template.format(action=action)

    def director_skip_message(self, mode: Optional[str]) -> str:
        if mode:
            return self.director_skipped_mode_message_template.format(mode=mode)
        return self.director_unavailable_message


_agent_orchestration_policy = AgentOrchestrationPolicy()


@dataclass(frozen=True)
class AgentToolPolicy:
    tool_source: str = "agent_tool"
    fallback_tool_name: str = "agent_tool"
    action_plan_source: str = "agent_tool"
    unhandled_response: str = "该动作需要进一步叙事处理。"
    get_world_state_tool_name: str = "get_world_state"
    move_to_tool_name: str = "move_to"
    talk_to_tool_name: str = "talk_to"
    check_character_status_tool_name: str = "check_character_status"
    check_relationships_tool_name: str = "check_relationships"
    create_character_tool_name: str = "create_character"
    create_location_tool_name: str = "create_location"
    get_story_guidance_tool_name: str = "get_story_guidance"
    look_around_input_text: str = "look around"
    move_to_input_template: str = "move to {destination}"
    character_status_input_template: str = "status {character_name}"
    relationships_input_template: str = "relationships {character_name}"
    create_character_input_template: str = "create character {name}"
    create_location_input_template: str = "create location {name}"
    story_guidance_input_text: str = "story guidance"
    default_character_archetype: str = "villager"
    default_creation_context: str = ""
    default_establish_relationships: bool = True
    default_location_context: str = ""

    def metadata(self, tool_name: str, **values: Any) -> Dict[str, Any]:
        return {
            "source": self.tool_source,
            "tool": tool_name,
            **values,
        }

    def render(self, template: str, **values: Any) -> str:
        try:
            return template.format(**values)
        except (KeyError, ValueError):
            return template

    def move_to_input_text(self, destination: str) -> str:
        return self.render(self.move_to_input_template, destination=destination)

    def character_status_input_text(self, character_name: str) -> str:
        return self.render(self.character_status_input_template, character_name=character_name)

    def relationships_input_text(self, character_name: str) -> str:
        return self.render(self.relationships_input_template, character_name=character_name)

    def create_character_input_text(self, name: str) -> str:
        return self.render(self.create_character_input_template, name=name)

    def create_location_input_text(self, name: str) -> str:
        return self.render(self.create_location_input_template, name=name)


_agent_tool_policy = AgentToolPolicy()


_character_match_policy = CharacterMatchPolicy()


def _orchestration_policy(
    context: Any = None,
    policy: Optional[AgentOrchestrationPolicy] = None,
) -> AgentOrchestrationPolicy:
    if policy is not None:
        return policy
    context_policy = getattr(context, "orchestration_policy", None)
    return context_policy or _agent_orchestration_policy


def _agent_tool_confidence(context: Any = None) -> int:
    return _orchestration_policy(context).agent_tool_confidence


def _tool_policy(
    context: Any = None,
    policy: Optional[AgentToolPolicy] = None,
) -> AgentToolPolicy:
    if policy is not None:
        return policy
    context_policy = getattr(context, "tool_policy", None)
    return context_policy or _agent_tool_policy


class AgentContext(BaseModel):
    session_id: str
    player_id: str
    world_service: Any
    character_service: Any
    memory_service: Any
    director_service: Any
    director_guidance: str = ""
    director_intervention: Dict[str, Any] | None = None
    intent: IntentClassification | None = None
    game_mode_plan: GameModePlan | None = None
    game_action_service: Any = None
    last_game_action_result: Dict[str, Any] | None = None
    current_action_plan: Dict[str, Any] | None = None
    response_budget_chars: int = 280
    response_style: str = "concise"
    reasoning_enabled: bool = False
    session_context: str = ""
    pending_state_effects: List[Dict[str, Any]] = Field(default_factory=list)
    orchestration_policy: Any = None
    tool_policy: Any = None
    character_match_policy: Any = None


@dataclass(frozen=True)
class GameAgentRuntimePolicy:
    model_type: str = "sub"
    system_prompt: str = GAME_AGENT_SYSTEM_PROMPT
    model_provider: Callable[[str], Any] = _default_agent_model_provider
    agent_factory: Callable[..., Any] = Agent


def build_game_agent(runtime_policy: Optional[GameAgentRuntimePolicy] = None) -> Any:
    policy = runtime_policy or GameAgentRuntimePolicy()
    try:
        agent_model = policy.model_provider(policy.model_type)
        logger.info(f"Agent initialized with {policy.model_type} model (orchestrator)")
        return policy.agent_factory(
            agent_model,
            system_prompt=policy.system_prompt,
            deps_type=AgentContext,
        )
    except Exception as e:
        logger.error(f"Failed to initialize Agent model: {e}")
        raise e


game_agent = build_game_agent()

async def format_available_exits(world: Any, session_id: str, connections: List[str]) -> str:
    if not connections:
        return "无"

    exits = []
    for location_id in connections:
        location = None
        if world and hasattr(world, "get_location"):
            try:
                location = await world.get_location(session_id, location_id)
            except Exception as exc:
                logger.debug(f"Failed to resolve exit '{location_id}' for prompt: {exc}")

        name = getattr(location, "name", None)
        resolved_id = getattr(location, "id", location_id)
        if name and name != resolved_id:
            exits.append(f"{name} [id: {resolved_id}]")
        else:
            exits.append(str(resolved_id))
    return ", ".join(exits)

@game_agent.system_prompt
async def add_current_state(ctx: RunContext[AgentContext]) -> str:
    """Add current location and characters to the system prompt."""
    world = ctx.deps.world_service
    char_service = ctx.deps.character_service
    session_id = ctx.deps.session_id

    if not world or not char_service:
        return ""

    loc = await world.get_current_location(session_id)
    if not loc:
        return "当前位置：未知世界。"

    chars = char_service.get_nearby_characters(loc.id, session_id)
    char_list = ", ".join([c.name for c in chars]) if chars else "无"
    available_exits = await format_available_exits(
        world,
        session_id,
        list(getattr(loc, "connections", []) or []),
    )

    prompt_parts = [
        f"【当前游戏状态参考】\n地点：{loc.name}\n周围角色：{char_list}\n地点描述：{loc.description}\n可用出口：{available_exits}"
    ]

    if ctx.deps.intent:
        prompt_parts.append(f"【确定性输入分类】\n{ctx.deps.intent.to_prompt_context()}")

    if ctx.deps.game_mode_plan:
        prompt_parts.append(f"【游戏模式策略】\n{ctx.deps.game_mode_plan.to_prompt_context()}")

    if ctx.deps.director_guidance:
        prompt_parts.append(ctx.deps.director_guidance)

    if ctx.deps.session_context:
        prompt_parts.append(ctx.deps.session_context)

    prompt_parts.append(
        "【输出约束】\n"
        f"回复风格：{ctx.deps.response_style}\n"
        f"最大长度：约{ctx.deps.response_budget_chars}字\n"
        "不要输出思维链、规划过程、工具说明或自我解释。"
    )

    return "\n\n".join(prompt_parts)

# Also create a specialized dialogue agent for direct fallback if needed
# but for now let's keep it in the orchestrator tools.



from app.services.director import DirectorService, DirectorContext


# === Helper Functions ===

def find_character_by_name(
    character_name: str,
    char_service,
    session_id: str,
    policy: Optional[CharacterMatchPolicy] = None,
) -> tuple:
    """Helper function to find character by name with improved matching logic."""
    match_policy = policy or _character_match_policy
    character = None
    char_id = None

    # First try exact ID match (for backward compatibility)
    char_id_attempt = match_policy.normalize_lookup_id(character_name)
    character = char_service.get_character(char_id_attempt, session_id=session_id)
    if character:
        char_id = char_id_attempt
        return character, char_id

    # Try fuzzy match in session characters with better logic
    session_chars = char_service.db.get_session_characters(session_id)
    normalized_input = match_policy.normalize_name(character_name)

    best_match = None
    best_match_id = None
    best_score = 0

    for c in session_chars:
        char_name_normalized = match_policy.normalize_name(c.name)
        score = match_policy.score(normalized_input, char_name_normalized)

        # Update best match if this score is better
        if score > best_score:
            best_score = score
            best_match = char_service.get_character(c.id, session_id=session_id)
            best_match_id = c.id

    # Accept matches with higher confidence threshold to reduce false negatives
    if best_score >= match_policy.confident_match_threshold:
        character = best_match
        char_id = best_match_id
        logger.info(f"Matched '{character_name}' to '{best_match.name}' (score: {best_score}, ID: {char_id})")
    elif best_score >= match_policy.low_confidence_match_threshold:
        # 对于中等匹配度，记录警告但仍然接受
        character = best_match
        char_id = best_match_id
        logger.warning(f"Low confidence match '{character_name}' to '{best_match.name}' (score: {best_score})")
    else:
        logger.info(f"No suitable match found for '{character_name}' (best score: {best_score})")

    return character, char_id


async def _format_world_state(context: AgentContext) -> str:
    loc = await context.world_service.get_current_location(context.session_id)
    if not loc:
        return "当前位置未知，世界状态尚未初始化。"

    chars = context.character_service.get_nearby_characters(loc.id, context.session_id)
    available_exits = await format_available_exits(
        context.world_service,
        context.session_id,
        list(getattr(loc, "connections", []) or []),
    )
    lines = [
        f"📍 {loc.name}",
        loc.description,
    ]
    if loc.atmosphere:
        lines.append(f"氛围：{loc.atmosphere}")
    if available_exits != "无":
        lines.append(f"可前往：{available_exits}")
    if chars:
        lines.append(f"附近角色：{', '.join(char.name for char in chars)}")
    else:
        lines.append("附近暂时没有可交谈的角色。")

    return "\n".join(lines)


async def _format_story_guidance(
    context: AgentContext,
    policy: Optional[AgentOrchestrationPolicy] = None,
) -> str:
    orchestration_policy = _orchestration_policy(context, policy)
    if not context.director_service:
        return "剧情指导系统当前不可用。"

    outline = context.director_service.get_outline(context.session_id)
    beats = context.director_service.get_current_beats(context.session_id)
    lines = ["📖 当前剧情指导"]
    if outline:
        lines.append(f"主题：{outline.theme}")
        if outline.acts:
            current_index = max(0, min(outline.current_act - 1, len(outline.acts) - 1))
            lines.append(f"当前章节：{outline.acts[current_index].get('title', '未命名章节')}")
    if beats:
        lines.append("活跃剧情节点：")
        for beat in beats[:orchestration_policy.story_guidance_beat_limit]:
            lines.append(f"- {beat.title}: {beat.description}")
    else:
        lines.append("当前没有活跃剧情节点，可以自由探索。")

    return "\n".join(lines)


async def _build_director_context(
    context: AgentContext,
    effective_input: str,
    policy: Optional[AgentOrchestrationPolicy] = None,
) -> DirectorContext:
    orchestration_policy = _orchestration_policy(context, policy)
    current_location, character_states = await _director_scene_snapshot(context)
    story_adherence = (
        context.game_mode_plan.story_adherence
        if context.game_mode_plan
        else orchestration_policy.default_story_adherence
    )
    return DirectorContext(
        session_id=context.session_id,
        player_id=context.player_id,
        current_location=current_location,
        recent_actions=[effective_input],
        story_state={
            "game_mode": context.game_mode_plan.mode if context.game_mode_plan else orchestration_policy.default_game_mode,
            "story_adherence": story_adherence,
            "intent": context.intent.model_dump() if context.intent else {},
        },
        character_states=character_states,
        pacing=context.game_mode_plan.pacing if context.game_mode_plan else orchestration_policy.default_pacing,
        tension_level=story_adherence if context.game_mode_plan else orchestration_policy.default_tension_level,
    )


async def _director_scene_snapshot(context: AgentContext) -> tuple[str, Dict[str, Dict[str, Any]]]:
    location = None
    try:
        if context.world_service and hasattr(context.world_service, "get_current_location"):
            location = await context.world_service.get_current_location(context.session_id)
    except Exception as exc:
        logger.debug(f"Failed to resolve director current location: {exc}")

    location_ref = _director_location_ref(location)
    location_id = getattr(location, "id", None)
    character_states: Dict[str, Dict[str, Any]] = {}
    if not location_id or not context.character_service or not hasattr(context.character_service, "get_nearby_characters"):
        return location_ref, character_states

    try:
        nearby_characters = context.character_service.get_nearby_characters(location_id, context.session_id) or []
    except Exception as exc:
        logger.debug(f"Failed to resolve director nearby characters: {exc}")
        return location_ref, character_states

    for character in nearby_characters:
        character_id = getattr(character, "id", None)
        if not character_id:
            continue
        character_states[str(character_id)] = {
            "id": str(character_id),
            "name": getattr(character, "name", None),
            "current_location_id": getattr(character, "current_location_id", location_id),
        }
    return location_ref, character_states


def _director_location_ref(location: Any) -> str:
    if not location:
        return "unknown"
    location_id = getattr(location, "id", None)
    location_name = getattr(location, "name", None)
    if location_name and location_id and location_name != location_id:
        return f"{location_name} [id: {location_id}]"
    return str(location_name or location_id or "unknown")


def _director_guidance_payload(director_service: Any, intervention: Any) -> Dict[str, Any]:
    current_guidance = getattr(director_service, "current_guidance", None)
    if isinstance(current_guidance, dict):
        payload = dict(current_guidance)
        payload.setdefault("content", getattr(intervention, "content", ""))
        payload.setdefault("target_outcome", getattr(intervention, "intervention_type", "maintain story flow"))
        return payload

    intervention_type = getattr(intervention, "intervention_type", "")
    return {
        "guidance_type": "subtle_hint" if intervention_type != "dialogue_guide" else "direct_suggestion",
        "content": getattr(intervention, "content", ""),
        "suggested_tone": "dramatic" if intervention_type == "event" else "focused",
        "target_outcome": intervention_type,
    }


async def _try_handle_deterministic_intent(context: AgentContext) -> GameAgentResult | None:
    intent = context.intent
    orchestration_policy = _orchestration_policy(context)
    if not intent or intent.confidence < orchestration_policy.deterministic_confidence_threshold:
        return None

    action_plan = build_action_plan(intent, context.game_mode_plan, source="deterministic").model_dump()
    context.current_action_plan = action_plan
    action_service = context.game_action_service or GameActionService()
    action_result = await action_service.execute(
        intent=intent,
        session_id=context.session_id,
        player_id=context.player_id,
        world_service=context.world_service,
        character_service=context.character_service,
        memory_service=context.memory_service,
        director_service=context.director_service,
        game_mode_plan=context.game_mode_plan,
        runtime_context={"director_guidance": context.director_intervention},
    )
    if not action_result.handled:
        return None

    context.last_game_action_result = action_result.model_dump()
    context.pending_state_effects.extend(action_result.state_effects)

    return GameAgentResult(
        response=action_result.response,
        thought=orchestration_policy.deterministic_thought(action_result.action),
        tools_used=action_result.tools_used,
        debug_info=[{
            "type": orchestration_policy.debug_game_action_resolution_type,
            "intent": intent.model_dump(),
            "handler": action_result.action,
            "metadata": action_result.metadata,
            "action_plan": action_plan,
            "structured_result": action_result.model_dump(),
        }],
        tool_stats={
            "total_executions": len(action_result.tools_used),
            "success_rate": orchestration_policy.deterministic_tool_success_rate,
            "tools": action_result.tools_used,
        },
        action_plan=action_plan,
        game_action_result=action_result.model_dump(),
        applied_state_effects=[],
        pipeline_events=[
            orchestration_policy.pipeline_event(
                orchestration_policy.stage_intent,
                orchestration_policy.status_completed,
                orchestration_policy.intent_message(intent),
            ),
            orchestration_policy.pipeline_event(
                orchestration_policy.stage_director,
                orchestration_policy.status_completed,
                orchestration_policy.director_skipped_deterministic_message,
            ),
            orchestration_policy.pipeline_event(
                orchestration_policy.stage_domain,
                orchestration_policy.status_completed,
                orchestration_policy.domain_deterministic_message,
            ),
            orchestration_policy.pipeline_event(
                orchestration_policy.stage_narrative,
                orchestration_policy.status_completed,
                orchestration_policy.narrative_rendered_message,
            ),
        ],
    )


# === World Tools ===

async def _execute_tool_intent(
    context: AgentContext,
    intent: IntentClassification,
) -> str:
    tool_policy = _tool_policy(context)
    action_service = context.game_action_service or GameActionService()
    tool_name = intent.metadata.get("tool", tool_policy.fallback_tool_name)
    if context.current_action_plan:
        context.current_action_plan = append_planned_tool_call(context.current_action_plan, intent, tool_name)
    else:
        action_plan = build_action_plan(intent, context.game_mode_plan, source=tool_policy.action_plan_source).model_dump()
        action_plan["tool_call_sequence"][0]["tool_name"] = tool_name
        context.current_action_plan = action_plan
    result = await action_service.execute(
        intent=intent,
        session_id=context.session_id,
        player_id=context.player_id,
        world_service=context.world_service,
        character_service=context.character_service,
        memory_service=context.memory_service,
        director_service=context.director_service,
        game_mode_plan=context.game_mode_plan,
        runtime_context={"director_guidance": context.director_intervention},
    )
    context.last_game_action_result = result.model_dump()
    context.pending_state_effects.extend(result.state_effects)
    if result.handled:
        return result.response_fragment or result.response
    return tool_policy.unhandled_response


@game_agent.tool
async def get_world_state(ctx: RunContext[AgentContext]) -> str:
    """Get the current location, nearby characters, and atmosphere."""
    tool_policy = _tool_policy(ctx.deps)
    intent = IntentClassification(
        input_text=tool_policy.look_around_input_text,
        action_type="tool",
        intent="observation",
        confidence=_agent_tool_confidence(ctx.deps),
        metadata=tool_policy.metadata(tool_policy.get_world_state_tool_name),
    )
    return await _execute_tool_intent(ctx.deps, intent)


@game_agent.tool
async def move_to(ctx: RunContext[AgentContext], destination: str) -> str:
    """Move the player to a new location."""
    tool_policy = _tool_policy(ctx.deps)
    intent = IntentClassification(
        input_text=tool_policy.move_to_input_text(destination),
        action_type="tool",
        intent="movement",
        confidence=_agent_tool_confidence(ctx.deps),
        target_location=destination,
        metadata=tool_policy.metadata(tool_policy.move_to_tool_name),
    )
    return await _execute_tool_intent(ctx.deps, intent)


@game_agent.tool
async def look_around(ctx: RunContext[AgentContext]) -> str:
    """Take a closer look at your surroundings."""
    return await get_world_state(ctx)


# === Character Interaction Tools ===

@game_agent.tool
async def talk_to(
    ctx: RunContext[AgentContext],
    character_name: str,
    message: str
) -> str:
    """Talk to a character. Returns their response based on personality and emotions."""
    tool_policy = _tool_policy(ctx.deps)
    intent = IntentClassification(
        input_text=message,
        action_type="tool",
        intent="dialogue",
        confidence=_agent_tool_confidence(ctx.deps),
        target_character=character_name,
        is_direct_speech=True,
        metadata=tool_policy.metadata(tool_policy.talk_to_tool_name, message=message),
    )
    return await _execute_tool_intent(ctx.deps, intent)


@game_agent.tool
async def check_character_status(
    ctx: RunContext[AgentContext],
    character_name: str
) -> str:
    """Check a character's current emotional state and recent memories."""
    tool_policy = _tool_policy(ctx.deps)
    character, char_id = find_character_by_name(
        character_name,
        ctx.deps.character_service,
        ctx.deps.session_id,
        policy=getattr(ctx.deps, "character_match_policy", None),
    )
    target = char_id or character_name
    intent = IntentClassification(
        input_text=tool_policy.character_status_input_text(character_name),
        action_type="tool",
        intent="character_status",
        confidence=_agent_tool_confidence(ctx.deps),
        target_character=target,
        metadata=tool_policy.metadata(tool_policy.check_character_status_tool_name),
    )
    return await _execute_tool_intent(ctx.deps, intent)


@game_agent.tool
async def check_relationships(
    ctx: RunContext[AgentContext],
    character_name: str
) -> str:
    """Check a character's relationships with other characters."""
    tool_policy = _tool_policy(ctx.deps)
    character, char_id = find_character_by_name(
        character_name,
        ctx.deps.character_service,
        ctx.deps.session_id,
        policy=getattr(ctx.deps, "character_match_policy", None),
    )
    target = char_id or character_name
    intent = IntentClassification(
        input_text=tool_policy.relationships_input_text(character_name),
        action_type="tool",
        intent="relationship_query",
        confidence=_agent_tool_confidence(ctx.deps),
        target_character=target,
        metadata=tool_policy.metadata(tool_policy.check_relationships_tool_name),
    )
    return await _execute_tool_intent(ctx.deps, intent)


# === Dynamic Creation Tools ===

def _resolve_create_character_tool_metadata(
    name: str,
    archetype: Optional[str],
    creation_context: Optional[str],
    establish_relationships: Optional[bool],
    agent_context: Any = None,
    policy: Optional[AgentToolPolicy] = None,
) -> Dict[str, Any]:
    tool_policy = _tool_policy(agent_context, policy)
    return tool_policy.metadata(
        tool_policy.create_character_tool_name,
        name=name,
        archetype=(
            tool_policy.default_character_archetype
            if archetype is None
            else archetype
        ),
        context=(
            tool_policy.default_creation_context
            if creation_context is None
            else creation_context
        ),
        establish_relationships=(
            tool_policy.default_establish_relationships
            if establish_relationships is None
            else establish_relationships
        ),
    )


def _resolve_create_location_tool_metadata(
    name: str,
    creation_context: Optional[str],
    agent_context: Any = None,
    policy: Optional[AgentToolPolicy] = None,
) -> Dict[str, Any]:
    tool_policy = _tool_policy(agent_context, policy)
    return tool_policy.metadata(
        tool_policy.create_location_tool_name,
        name=name,
        context=(
            tool_policy.default_location_context
            if creation_context is None
            else creation_context
        ),
    )


@game_agent.tool
async def create_character(
    ctx: RunContext[AgentContext],
    name: str,
    archetype: Optional[str] = None,
    context: Optional[str] = None,
    establish_relationships: Optional[bool] = None,
) -> str:
    """只有当玩家明确指示需要创造新人物（如：“我想雇佣一个侍卫”）时才允许调用。严禁为了丰富剧情或增加氛围而擅自创建。"""
    tool_policy = _tool_policy(ctx.deps)
    intent = IntentClassification(
        input_text=tool_policy.create_character_input_text(name),
        action_type="tool",
        intent="character_creation",
        confidence=_agent_tool_confidence(ctx.deps),
        target_character=name,
        metadata=_resolve_create_character_tool_metadata(
            name=name,
            archetype=archetype,
            creation_context=context,
            establish_relationships=establish_relationships,
            agent_context=ctx.deps,
        ),
    )
    return await _execute_tool_intent(ctx.deps, intent)

@game_agent.tool
async def create_location(
    ctx: RunContext[AgentContext],
    name: str,
    context: Optional[str] = None,
) -> str:
    """谨慎创建新地点 - 仅在玩家明确表达“我想去一个新地方”或“我想盖一座房子”等明确创建意图时使用。"""
    tool_policy = _tool_policy(ctx.deps)
    intent = IntentClassification(
        input_text=tool_policy.create_location_input_text(name),
        action_type="tool",
        intent="location_creation",
        confidence=_agent_tool_confidence(ctx.deps),
        target_location=name,
        metadata=_resolve_create_location_tool_metadata(
            name=name,
            creation_context=context,
            agent_context=ctx.deps,
        ),
    )
    return await _execute_tool_intent(ctx.deps, intent)

# === Director / Story Tools ===

@game_agent.tool
async def get_story_guidance(ctx: RunContext[AgentContext]) -> str:
    """Get current story beats and director guidance for the narrative."""
    tool_policy = _tool_policy(ctx.deps)
    intent = IntentClassification(
        input_text=tool_policy.story_guidance_input_text,
        action_type="tool",
        intent="guidance_request",
        confidence=_agent_tool_confidence(ctx.deps),
        metadata=tool_policy.metadata(tool_policy.get_story_guidance_tool_name),
    )
    return await _execute_tool_intent(ctx.deps, intent)


def _agent_result_output_text(result: Any) -> str:
    if hasattr(result, "data"):
        return str(result.data)
    if hasattr(result, "output"):
        return str(result.output)
    return str(result)


def resolve_agent_final_response(
    result: Any,
    debug_info: List[Dict[str, Any]],
    policy: Optional[AgentOutputPolicy] = None,
) -> str:
    output_policy = policy or _agent_output_policy

    for info in reversed(debug_info):
        if info.get("type") == "tool_return" and output_policy.is_terminal_tool(info.get("tool")):
            content = info.get("content", "")
            if content and str(content).strip():
                logger.info(f"Using terminal tool '{info.get('tool')}' response directly")
                return str(content).strip()

    final_response = output_policy.clean_response(_agent_result_output_text(result))
    if final_response:
        logger.debug("No terminal tool found, using agent output")

    if not final_response or final_response == "None":
        for info in reversed(debug_info):
            if info.get("type") == "tool_return":
                content = info.get("content", "")
                if content and str(content).strip() and str(content).strip() != "None":
                    logger.warning(f"Using fallback tool return from '{info.get('tool', 'unknown')}'")
                    final_response = str(content).strip()
                    break

    if not final_response or final_response == "None":
        final_response = output_policy.empty_response_text

    return final_response


# === Main Processing Function ===

async def process_player_input(input_text: str, context: AgentContext) -> GameAgentResult:
    """Process player input through the agent and return the result."""
    orchestration_policy = _orchestration_policy(context)
    try:
        pipeline_events = [
            orchestration_policy.pipeline_event(
                orchestration_policy.stage_intent,
                (
                    orchestration_policy.status_completed
                    if context.intent
                    else orchestration_policy.status_processing
                ),
                orchestration_policy.intent_message(context.intent),
            ),
            orchestration_policy.pipeline_event(
                orchestration_policy.stage_director,
                orchestration_policy.status_processing,
                orchestration_policy.director_initial_message,
            ),
        ]
        intervention_payload = None

        resolved_input = context.intent.metadata.get("resolved_input") if context.intent else None
        effective_input = resolved_input or input_text

        deterministic_result = await _try_handle_deterministic_intent(context)
        if deterministic_result:
            deterministic_result.thought = orchestration_policy.reasoning_disabled_text
            return deterministic_result

        # 1. Evaluate for Director Intervention before agent turn
        should_use_director = (
            context.director_service
            and (context.game_mode_plan.should_use_director if context.game_mode_plan else True)
        )

        if should_use_director:
            dir_ctx = await _build_director_context(context, effective_input)
            intervention = await context.director_service.evaluate_and_intervene(dir_ctx, persist=False)
            if intervention:
                context.director_guidance = context.director_service.build_prompt_guidance(intervention)
                intervention_payload = intervention.model_dump()
                context.pending_state_effects.append({
                    "type": "save_director_intervention",
                    "intervention": intervention_payload,
                    "reason": "",
                })
                context.director_intervention = _director_guidance_payload(context.director_service, intervention)
                logger.info(f"Director intervened: {intervention.intervention_type}")
            pipeline_events.append(orchestration_policy.pipeline_event(
                orchestration_policy.stage_director,
                orchestration_policy.status_completed,
                orchestration_policy.director_evaluation_completed_message,
            ))
        else:
            message = (
                orchestration_policy.director_skip_message(context.game_mode_plan.mode)
                if context.game_mode_plan and not context.game_mode_plan.should_use_director
                else orchestration_policy.director_skip_message(None)
            )
            pipeline_events.append(orchestration_policy.pipeline_event(
                orchestration_policy.stage_director,
                orchestration_policy.status_completed,
                message,
            ))

        # 2. Build compact session context and lightweight message history
        message_history: List[ModelMessage] = []
        try:
            context_builder = get_context_builder_service()
            context.session_context = context_builder.build_agent_context(
                context.session_id,
                effective_input,
            )

            db = context.world_service.db # Access DB service
            events = db.get_session_events(
                context.session_id,
                limit=orchestration_policy.lightweight_history_event_limit,
            )

            logger.info(f"Loaded {len(events)} lightweight history events for session {context.session_id}")

            # Debug: Log nearby characters
            loc = await context.world_service.get_current_location(context.session_id)
            if loc:
                chars = context.character_service.get_nearby_characters(loc.id, context.session_id)
                logger.info(f"Nearby characters at {loc.name}: {[c.name for c in chars]}")

            events.reverse()
            if events and events[-1].event_type == "player_action" and events[-1].description == input_text:
                preview = input_text[:orchestration_policy.duplicate_history_preview_chars]
                logger.debug(f"Skipping duplicate player input in history: {preview}...")
                events.pop()

            for event in events:
                if event.event_type == "player_action":
                    message_history.append(ModelRequest(parts=[UserPromptPart(content=event.description)]))
                elif event.event_type == "npc_action":
                    message_history.append(ModelResponse(parts=[TextPart(content=event.description)]))

        except Exception as he:
            logger.warning(f"Failed to load history: {he}")

        # 3. Run the agent with the input
        pipeline_events.append(orchestration_policy.pipeline_event(
            orchestration_policy.stage_domain,
            orchestration_policy.status_processing,
            orchestration_policy.domain_processing_message,
        ))
        result = await game_agent.run(effective_input, deps=context, message_history=message_history)

        # 4. Handle tool outputs and stats
        tools_used = []
        debug_info = []
        thoughts = []

        # Pydantic-AI keeps messages in result.new_messages()
        new_msgs = result.new_messages()

        for msg in new_msgs:
            if hasattr(msg, 'parts'):
                for part in msg.parts:
                    # Check for text parts (thoughts or final responses)
                    if hasattr(part, 'content') and not hasattr(part, 'tool_name'):
                        content = str(part.content).strip()
                        if content and context.reasoning_enabled:
                            thoughts.append(content)

                    # Generic way to check for tool calls
                    if hasattr(part, 'tool_name'):
                        t_name = part.tool_name
                        tools_used.append(t_name)
                        debug_info.append({
                            "type": "tool_call",
                            "tool": t_name,
                            "args": getattr(part, 'args', {})
                        })

                    # Check for tool returns
                    kind = getattr(part, 'part_kind', '')
                    if kind == 'tool-return' or 'tool_return' in str(type(part)).lower():
                        debug_info.append({
                            "type": "tool_return",
                            "tool": getattr(part, 'tool_name', 'unknown'),
                            "content": str(getattr(part, 'content', ''))
                        })

        tool_stats = {
            "total_executions": len(tools_used),
            "success_rate": orchestration_policy.tool_success_rate(len(tools_used)),
            "tools": list(set(tools_used))
        }

        final_response = resolve_agent_final_response(result, debug_info)

        pipeline_events.append(orchestration_policy.pipeline_event(
            orchestration_policy.stage_domain,
            orchestration_policy.status_completed,
            orchestration_policy.domain_completed_message,
        ))
        pipeline_events.append(orchestration_policy.pipeline_event(
            orchestration_policy.stage_narrative,
            orchestration_policy.status_completed,
            orchestration_policy.narrative_rendered_message,
        ))

        # Extract actual thought (content from model that's not the final response)
        # In pydantic-ai, often the thoughts are in the first response turn (with tool calls)
        all_thoughts = orchestration_policy.reasoning_summary(
            thoughts,
            final_response,
            context.reasoning_enabled,
        )

        # Return consistent GameAgentResult type
        return GameAgentResult(
            response=final_response,
            thought=all_thoughts,
            tools_used=tools_used,
            debug_info=debug_info,
            tool_stats=tool_stats,
            director_intervention=intervention_payload,
            pipeline_events=pipeline_events,
            action_plan=context.current_action_plan,
            game_action_result=context.last_game_action_result,
            applied_state_effects=[],
        )
    except Exception as e:
        logger.error(f"Agent processing error: {e}")
        return GameAgentResult(
            response=orchestration_policy.agent_error_response,
            thought=f"System error: {str(e)}",
            tools_used=[],
            pipeline_events=[{
                "stage": orchestration_policy.agent_error_stage,
                "status": orchestration_policy.agent_error_status,
                "message": str(e),
            }]
        )


def determine_response_budget(
    intent: IntentClassification | None,
    policy: Optional[ResponseBudgetPolicy] = None,
) -> tuple[int, str]:
    return (policy or _response_budget_policy).resolve(intent).as_tuple()
