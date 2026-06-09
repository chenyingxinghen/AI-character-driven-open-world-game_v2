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
    game_action_result: Dict[str, Any] | None = None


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
    character = char_service.get_character(char_id_attempt)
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
            best_match = char_service.get_character(c.id)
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

    return GameAgentResult(
        response=action_result.response,
        thought=f"Deterministic game action handled: {action_result.action}",
        tools_used=action_result.tools_used,
        debug_info=[{
            "type": "game_action_resolution",
            "intent": intent.model_dump(),
            "handler": action_result.action,
            "metadata": action_result.metadata,
        }],
        tool_stats={
            "total_executions": len(action_result.tools_used),
            "success_rate": 100,
            "tools": action_result.tools_used,
        },
        game_action_result=action_result.model_dump(),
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
    if result.handled:
        return result.response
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

        deterministic_result = await _try_handle_deterministic_intent(context)
        if deterministic_result:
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
                recent_actions=[input_text],
                story_state={
                    "game_mode": context.game_mode_plan.mode if context.game_mode_plan else "unknown",
                    "story_adherence": context.game_mode_plan.story_adherence if context.game_mode_plan else 0.5,
                    "intent": context.intent.dict() if context.intent else {},
                },
                pacing=context.game_mode_plan.pacing if context.game_mode_plan else "normal",
                tension_level=context.game_mode_plan.story_adherence if context.game_mode_plan else 0.5,
            )
            intervention = await context.director_service.evaluate_and_intervene(dir_ctx)
            if intervention:
                context.director_guidance = context.director_service.build_prompt_guidance(intervention)
                intervention_payload = intervention.dict()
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

        # 2. Load message history from story events
        message_history: List[ModelMessage] = []
        try:
            db = context.world_service.db # Access DB service
            events = db.get_session_events(context.session_id, limit=20)

            logger.info(f"Loaded {len(events)} history events for session {context.session_id}")

            # Debug: Log nearby characters
            loc = await context.world_service.get_current_location(context.session_id)
            if loc:
                chars = context.character_service.get_nearby_characters(loc.id, context.session_id)
                logger.info(f"Nearby characters at {loc.name}: {[c.name for c in chars]}")

            # Events are returned Newest first from get_session_events
            # We want them in chronological order
            events.reverse()
            # 如果最后一个事件与当前输入完全一致，则跳过它，避免双重输入
            if events and events[-1].event_type == "player_action" and events[-1].description == input_text:
                logger.debug(f"Skipping duplicate player input in history: {input_text[:20]}...")
                events.pop()

            # 构建更完整的消息历史，包括工具调用信息
            for event in events:
                logger.debug(f"History Event: [{event.event_type}] {event.description[:50]}...")

                if event.event_type == "player_action":
                    message_history.append(ModelRequest(parts=[UserPromptPart(content=event.description)]))
                elif event.event_type == "npc_action":
                    message_history.append(ModelResponse(parts=[TextPart(content=event.description)]))
                elif event.event_type == "world_event":
                    message_history.append(
                        ModelRequest(parts=[UserPromptPart(content=f"[Observation] {event.description}")])
                    )

        except Exception as he:
            logger.warning(f"Failed to load history: {he}")
        # Filter events to only include npc_action events for message history

        # 3. Run the agent with the input
        pipeline_events.append({"stage": "domain", "status": "processing", "message": "Running world and character tools"})
        result = await game_agent.run(input_text, deps=context, message_history=message_history)
        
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
                        if content:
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
        all_thoughts = " | ".join([t for t in thoughts if t != final_response])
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
            game_action_result=context.last_game_action_result,
        )
    except Exception as e:
        logger.error(f"Agent processing error: {e}")
        return GameAgentResult(
            response="I encountered an error while processing your request. Please try again.",
            thought=f"System error: {str(e)}",
            tools_used=[],
            pipeline_events=[{"stage": "intent", "status": "error", "message": str(e)}]
        )
