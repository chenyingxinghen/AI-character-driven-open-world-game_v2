import os
from typing import List, Any, Dict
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

try:
    model = LLMService.get_model(model_type="sub")
    logger.info("Agent initialized with LLMService sub model (orchestrator)")
except Exception as e:
    logger.error(f"Failed to initialize Agent model: {e}")
    raise e


from app.prompts import GAME_AGENT_SYSTEM_PROMPT
from app.services.game_action import GameActionService
from app.services.game_mode import GameModePlan
from app.services.intent import IntentClassification
from app.services.context_builder import get_context_builder_service
from app.services.action_plan import append_planned_tool_call, build_action_plan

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

game_agent = Agent(
    model,
    system_prompt=GAME_AGENT_SYSTEM_PROMPT,
    deps_type=AgentContext,
)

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
    
    prompt_parts = [
        f"【当前游戏状态参考】\n地点：{loc.name}\n周围角色：{char_list}\n地点描述：{loc.description}\n可用出口：{', '.join(loc.connections) if loc.connections else '无'}"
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

def find_character_by_name(character_name: str, char_service, session_id: str) -> tuple:
    """Helper function to find character by name with improved matching logic."""
    character = None
    char_id = None
    
    # First try exact ID match (for backward compatibility)
    char_id_attempt = character_name.lower().replace(" ", "_")
    character = char_service.get_character(char_id_attempt, session_id=session_id)
    if character:
        char_id = char_id_attempt
        return character, char_id
    
    # Try fuzzy match in session characters with better logic
    session_chars = char_service.db.get_session_characters(session_id)
    normalized_input = character_name.strip().lower()
    
    best_match = None
    best_match_id = None
    best_score = 0

    for c in session_chars:
        char_name_normalized = c.name.lower().strip()

        # Multiple matching strategies with scoring
        score = 0

        # Exact match (highest priority)
        if normalized_input == char_name_normalized:
            score = 100

        # Exact match ignoring parentheses content like "莉莉丝 (Lilith)"
        elif normalized_input == char_name_normalized.split('(')[0].strip():
            score = 90

        # Partial match: input is contained in character name
        elif normalized_input in char_name_normalized:
            score = 70 + len(normalized_input)  # Longer matches get higher scores

        # Partial match: character name is contained in input
        elif char_name_normalized in normalized_input:
            score = 60 + len(char_name_normalized)

        # Fuzzy match: check if input matches the English part in parentheses
        elif '(' in char_name_normalized and ')' in char_name_normalized:
            english_part = char_name_normalized[char_name_normalized.find('(')+1:char_name_normalized.find(')')]
            if normalized_input == english_part.strip():
                score = 85
            elif normalized_input in english_part:
                score = 65

        # Update best match if this score is better
        if score > best_score:
            best_score = score
            best_match = char_service.get_character(c.id, session_id=session_id)
            best_match_id = c.id

    # Accept matches with higher confidence threshold to reduce false negatives
    if best_score >= 75:  # 提高匹配阈值
        character = best_match
        char_id = best_match_id
        logger.info(f"Matched '{character_name}' to '{best_match.name}' (score: {best_score}, ID: {char_id})")
    elif best_score >= 60:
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
    lines = [
        f"📍 {loc.name}",
        loc.description,
    ]
    if loc.atmosphere:
        lines.append(f"氛围：{loc.atmosphere}")
    if loc.connections:
        lines.append(f"可前往：{', '.join(loc.connections)}")
    if chars:
        lines.append(f"附近角色：{', '.join(char.name for char in chars)}")
    else:
        lines.append("附近暂时没有可交谈的角色。")

    return "\n".join(lines)


async def _format_story_guidance(context: AgentContext) -> str:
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
        for beat in beats[:3]:
            lines.append(f"- {beat.title}: {beat.description}")
    else:
        lines.append("当前没有活跃剧情节点，可以自由探索。")

    return "\n".join(lines)


async def _try_handle_deterministic_intent(context: AgentContext) -> GameAgentResult | None:
    intent = context.intent
    if not intent or intent.confidence < 80:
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
        thought=f"Deterministic game action handled: {action_result.action}",
        tools_used=action_result.tools_used,
        debug_info=[{
            "type": "game_action_resolution",
            "intent": intent.model_dump(),
            "handler": action_result.action,
            "metadata": action_result.metadata,
            "action_plan": action_plan,
            "structured_result": action_result.model_dump(),
        }],
        tool_stats={
            "total_executions": len(action_result.tools_used),
            "success_rate": 100,
            "tools": action_result.tools_used,
        },
        action_plan=action_plan,
        game_action_result=action_result.model_dump(),
        applied_state_effects=[],
        pipeline_events=[
            {"stage": "intent", "status": "completed", "message": f"Intent classified as {intent.intent} ({intent.confidence}%)"},
            {"stage": "domain", "status": "completed", "message": "Handled by deterministic game logic"},
            {"stage": "narrative", "status": "completed", "message": "Narrative rendered"},
        ],
    )


# === World Tools ===

async def _execute_tool_intent(
    context: AgentContext,
    intent: IntentClassification,
) -> str:
    action_service = context.game_action_service or GameActionService()
    tool_name = intent.metadata.get("tool", "agent_tool")
    if context.current_action_plan:
        context.current_action_plan = append_planned_tool_call(context.current_action_plan, intent, tool_name)
    else:
        action_plan = build_action_plan(intent, context.game_mode_plan, source="agent_tool").model_dump()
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
    return "该动作需要进一步叙事处理。"


@game_agent.tool
async def get_world_state(ctx: RunContext[AgentContext]) -> str:
    """Get the current location, nearby characters, and atmosphere."""
    intent = IntentClassification(
        input_text="look around",
        action_type="tool",
        intent="observation",
        confidence=100,
        metadata={"source": "agent_tool", "tool": "get_world_state"},
    )
    return await _execute_tool_intent(ctx.deps, intent)


@game_agent.tool
async def move_to(ctx: RunContext[AgentContext], destination: str) -> str:
    """Move the player to a new location."""
    intent = IntentClassification(
        input_text=f"move to {destination}",
        action_type="tool",
        intent="movement",
        confidence=100,
        target_location=destination,
        metadata={"source": "agent_tool", "tool": "move_to"},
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
    intent = IntentClassification(
        input_text=message,
        action_type="tool",
        intent="dialogue",
        confidence=100,
        target_character=character_name,
        is_direct_speech=True,
        metadata={
            "source": "agent_tool",
            "tool": "talk_to",
            "message": message,
        },
    )
    return await _execute_tool_intent(ctx.deps, intent)


@game_agent.tool
async def check_character_status(
    ctx: RunContext[AgentContext], 
    character_name: str
) -> str:
    """Check a character's current emotional state and recent memories."""
    character, char_id = find_character_by_name(
        character_name,
        ctx.deps.character_service,
        ctx.deps.session_id,
    )
    target = char_id or character_name
    intent = IntentClassification(
        input_text=f"status {character_name}",
        action_type="tool",
        intent="character_status",
        confidence=100,
        target_character=target,
        metadata={"source": "agent_tool", "tool": "check_character_status"},
    )
    return await _execute_tool_intent(ctx.deps, intent)


@game_agent.tool
async def check_relationships(
    ctx: RunContext[AgentContext], 
    character_name: str
) -> str:
    """Check a character's relationships with other characters."""
    character, char_id = find_character_by_name(
        character_name,
        ctx.deps.character_service,
        ctx.deps.session_id,
    )
    target = char_id or character_name
    intent = IntentClassification(
        input_text=f"relationships {character_name}",
        action_type="tool",
        intent="relationship_query",
        confidence=100,
        target_character=target,
        metadata={"source": "agent_tool", "tool": "check_relationships"},
    )
    return await _execute_tool_intent(ctx.deps, intent)


# === Dynamic Creation Tools ===

@game_agent.tool
async def create_character(ctx: RunContext[AgentContext], name: str, archetype: str = "villager", context: str = "", establish_relationships: bool = True) -> str:
    """只有当玩家明确指示需要创造新人物（如：“我想雇佣一个侍卫”）时才允许调用。严禁为了丰富剧情或增加氛围而擅自创建。"""
    intent = IntentClassification(
        input_text=f"create character {name}",
        action_type="tool",
        intent="character_creation",
        confidence=100,
        target_character=name,
        metadata={
            "source": "agent_tool",
            "tool": "create_character",
            "name": name,
            "archetype": archetype,
            "context": context,
            "establish_relationships": establish_relationships,
        },
    )
    return await _execute_tool_intent(ctx.deps, intent)

@game_agent.tool
async def create_location(ctx: RunContext[AgentContext], name: str, context: str = "") -> str:
    """谨慎创建新地点 - 仅在玩家明确表达“我想去一个新地方”或“我想盖一座房子”等明确创建意图时使用。"""
    intent = IntentClassification(
        input_text=f"create location {name}",
        action_type="tool",
        intent="location_creation",
        confidence=100,
        target_location=name,
        metadata={
            "source": "agent_tool",
            "tool": "create_location",
            "name": name,
            "context": context,
        },
    )
    return await _execute_tool_intent(ctx.deps, intent)

# === Director / Story Tools ===

@game_agent.tool
async def get_story_guidance(ctx: RunContext[AgentContext]) -> str:
    """Get current story beats and director guidance for the narrative."""
    intent = IntentClassification(
        input_text="story guidance",
        action_type="tool",
        intent="guidance_request",
        confidence=100,
        metadata={"source": "agent_tool", "tool": "get_story_guidance"},
    )
    return await _execute_tool_intent(ctx.deps, intent)


# === Main Processing Function ===

async def process_player_input(input_text: str, context: AgentContext) -> GameAgentResult:
    """Process player input through the agent and return the result."""
    try:
        pipeline_events = [
            {
                "stage": "intent",
                "status": "completed" if context.intent else "processing",
                "message": (
                    f"Intent classified as {context.intent.intent} ({context.intent.confidence}%)"
                    if context.intent
                    else "Analyzing player intent"
                )
            },
            {"stage": "director", "status": "processing", "message": "Evaluating narrative direction"}
        ]
        intervention_payload = None

        resolved_input = context.intent.metadata.get("resolved_input") if context.intent else None
        effective_input = resolved_input or input_text

        deterministic_result = await _try_handle_deterministic_intent(context)
        if deterministic_result:
            deterministic_result.thought = "Reasoning disabled"
            return deterministic_result

        # 1. Evaluate for Director Intervention before agent turn
        should_use_director = (
            context.director_service
            and (context.game_mode_plan.should_use_director if context.game_mode_plan else True)
        )

        if should_use_director:
            # Prepare context for director
            # For simplicity, pass minimal info, director can fetch the rest from DB
            dir_ctx = DirectorContext(
                session_id=context.session_id,
                player_id=context.player_id,
                current_location="unknown", # Director will fetch
                recent_actions=[effective_input],
                story_state={
                    "game_mode": context.game_mode_plan.mode if context.game_mode_plan else "unknown",
                    "story_adherence": context.game_mode_plan.story_adherence if context.game_mode_plan else 0.5,
                    "intent": context.intent.model_dump() if context.intent else {},
                },
                pacing=context.game_mode_plan.pacing if context.game_mode_plan else "normal",
                tension_level=context.game_mode_plan.story_adherence if context.game_mode_plan else 0.5,
            )
            intervention = await context.director_service.evaluate_and_intervene(dir_ctx, persist=False)
            if intervention:
                context.director_guidance = context.director_service.build_prompt_guidance(intervention)
                intervention_payload = intervention.model_dump()
                context.pending_state_effects.append({
                    "type": "save_director_intervention",
                    "intervention": intervention_payload,
                    "reason": "",
                })
                context.director_intervention = {
                    "guidance_type": "subtle_hint" if intervention.intervention_type != "dialogue_guide" else "direct_suggestion",
                    "content": intervention.content,
                    "suggested_tone": "dramatic" if intervention.intervention_type == "event" else "focused",
                    "target_outcome": intervention.intervention_type
                }
                logger.info(f"Director intervened: {intervention.intervention_type}")
            pipeline_events.append({"stage": "director", "status": "completed", "message": "Director evaluation completed"})
        else:
            message = (
                f"Director skipped for {context.game_mode_plan.mode} mode"
                if context.game_mode_plan and not context.game_mode_plan.should_use_director
                else "Director unavailable"
            )
            pipeline_events.append({"stage": "director", "status": "completed", "message": message})

        # 2. Build compact session context and lightweight message history
        message_history: List[ModelMessage] = []
        try:
            context_builder = get_context_builder_service()
            context.session_context = context_builder.build_agent_context(
                context.session_id,
                effective_input,
            )

            db = context.world_service.db # Access DB service
            events = db.get_session_events(context.session_id, limit=6)

            logger.info(f"Loaded {len(events)} lightweight history events for session {context.session_id}")

            # Debug: Log nearby characters
            loc = await context.world_service.get_current_location(context.session_id)
            if loc:
                chars = context.character_service.get_nearby_characters(loc.id, context.session_id)
                logger.info(f"Nearby characters at {loc.name}: {[c.name for c in chars]}")

            events.reverse()
            if events and events[-1].event_type == "player_action" and events[-1].description == input_text:
                logger.debug(f"Skipping duplicate player input in history: {input_text[:20]}...")
                events.pop()

            for event in events:
                if event.event_type == "player_action":
                    message_history.append(ModelRequest(parts=[UserPromptPart(content=event.description)]))
                elif event.event_type == "npc_action":
                    message_history.append(ModelResponse(parts=[TextPart(content=event.description)]))

        except Exception as he:
            logger.warning(f"Failed to load history: {he}")

        # 3. Run the agent with the input
        pipeline_events.append({"stage": "domain", "status": "processing", "message": "Running world and character tools"})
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
            "success_rate": 100 if len(tools_used) > 0 else 0,
            "tools": list(set(tools_used))
        }

        # === TERMINAL TOOL PATTERN ===
        # These tools produce final responses - their output is used directly,
        # ignoring any text the agent might generate after calling them.
        TERMINAL_TOOLS = ["talk_to", "look_around", "get_world_state", "move_to", 
                          "check_character_status", "check_relationships", "get_story_guidance",
                          "create_character", "create_location"]
        
        final_response = ""
        
        # Priority 1: Extract response from terminal tool returns
        # Check in reverse order to get the last terminal tool called
        for info in reversed(debug_info):
            if info["type"] == "tool_return" and info.get("tool") in TERMINAL_TOOLS:
                content = info.get("content", "")
                if content and content.strip():
                    final_response = content.strip()
                    logger.info(f"Using terminal tool '{info['tool']}' response directly")
                    break
        
        # Priority 2: Only if no terminal tool was called, use agent's text output
        if not final_response:
            agent_output = str(result.data) if hasattr(result, 'data') else str(result.output) if hasattr(result, 'output') else str(result)
            final_response = LLMService.clean_response(agent_output).strip()
            logger.debug(f"No terminal tool found, using agent output")
        
        # Priority 3: Fallback for empty responses
        if not final_response or final_response == "None":
            # Try to find any tool return content
            for info in reversed(debug_info):
                if info["type"] == "tool_return":
                    content = info.get("content", "")
                    if content and content.strip() and content.strip() != "None":
                        final_response = content.strip()
                        logger.warning(f"Using fallback tool return from '{info.get('tool', 'unknown')}'")
                        break
        
        # Final fallback
        if not final_response or final_response == "None":
            final_response = "..."

        pipeline_events.append({"stage": "domain", "status": "completed", "message": "Domain execution completed"})
        pipeline_events.append({"stage": "narrative", "status": "completed", "message": "Narrative rendered"})

        # Extract actual thought (content from model that's not the final response)
        # In pydantic-ai, often the thoughts are in the first response turn (with tool calls)
        all_thoughts = " | ".join([t for t in thoughts if t != final_response]) if context.reasoning_enabled else "Reasoning disabled"
        if not all_thoughts:
            all_thoughts = "Processing completed successfully"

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
            response="I encountered an error while processing your request. Please try again.",
            thought=f"System error: {str(e)}",
            tools_used=[],
            pipeline_events=[{"stage": "intent", "status": "error", "message": str(e)}]
        )


def determine_response_budget(intent: IntentClassification | None) -> tuple[int, str]:
    if not intent:
        return 320, "concise"

    if intent.intent in {"menu_selection", "guidance_request", "system_help"}:
        return 520, "structured"
    if intent.intent in {"observation", "movement"}:
        return 420, "immersive"
    if intent.intent in {"character_status", "relationship_query"}:
        return 520, "informational"
    if intent.intent in {"character_creation", "location_creation"}:
        return 420, "celebratory"
    if intent.intent == "dialogue":
        return 360, "character"
    return 320, "concise"
