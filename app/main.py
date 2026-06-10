import json
import os
import sys
import uuid
from datetime import datetime
from typing import Dict, Optional
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from loguru import logger
from dotenv import load_dotenv
from fastapi.middleware.cors import CORSMiddleware

# 将项目根目录添加到 sys.path
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))




load_dotenv()

from app.core.runtime_config import RuntimeConfig
from app.core.request_context import require_session_id, resolve_request_context
from app.core.session_utils import error_payload, require_existing_session
from app.core.websocket_payloads import (
    serialize_game_state,
    serialize_partial_game_state,
    serialize_recap_list,
    serialize_session_recap,
    serialize_session_load_warning,
    serialize_session_summary,
)

app = FastAPI(title="AI Character Driven Open World Game V2")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# In-memory storage for active connections and sessions
class ConnectionManager:
    def __init__(self):
        self.active_connections: Dict[str, WebSocket] = {}

    async def connect(self, ws: WebSocket, client_id: str):
        await ws.accept()
        self.active_connections[client_id] = ws
        logger.info(f"Client {client_id} connected")
        await self.send_message(ws, "connection_status", {"connected": True})

    def disconnect(self, client_id: str):
        if client_id in self.active_connections:
            del self.active_connections[client_id]
            logger.info(f"Client {client_id} disconnected")

    async def send_message(self, ws: WebSocket, message_type: str, payload: dict):
        try:
            from fastapi.encoders import jsonable_encoder
            message = {
                "type": message_type,
                "payload": payload,
                "timestamp": datetime.now().isoformat()
            }
            # Use jsonable_encoder to safely handle datetimes, Pydantic models, etc.
            content = jsonable_encoder(message)
            await ws.send_text(json.dumps(content))
        except Exception as e:
            logger.error(f"Error sending message to {ws}: {e}")

manager = ConnectionManager()

@app.get("/")
async def root():
    return {"status": "V2 Backend Running", "version": "2.0.0-alpha"}

@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    client_id = str(os.getpid()) + "_" + str(datetime.now().timestamp())
    await manager.connect(websocket, client_id)
    
    try:
        while True:
            data = await websocket.receive_text()
            message = json.loads(data)
            if message.get("type") != "ping":
                logger.debug(f"Received message from {client_id}: {message}")
            
            await handle_message(websocket, client_id, message)
            
    except WebSocketDisconnect:
        logger.info(f"Client {client_id} disconnected (WebSocketDisconnect)")
        manager.disconnect(client_id)
    except Exception as e:
        logger.error(f"WebSocket Error for {client_id}: {e}")
        manager.disconnect(client_id)


from app.agent.core import AgentContext, process_player_input

# Initialize Services via State
from app.state import (
    get_world_service, 
    get_character_service,
    get_initial_scene_service,
    get_dialogue_guidance_service,
    get_event_generation_service,
    get_intent_service,
    get_game_mode_service,
    get_event_log_service,
    get_game_action_service,
    get_turn_pipeline,
)
from app.services.memory import MemoryService
from app.services.director import DirectorService
from app.services.database import DatabaseService
from app.services.event_log import EventLogService
from app.models.schemas import GameSession

# Global director service instance
_director_service = DirectorService(
    dialogue_service=get_dialogue_guidance_service(),
    event_service=get_event_generation_service(),
)

# Import recap service
from app.services.recap import get_recap_service


async def send_pipeline_update(ws: WebSocket, stage: str, status: str, message: str = ""):
    await manager.send_message(ws, "pipeline_update", {
        "stage": stage,
        "status": status,
        "message": message
    })


async def send_scene_state(ws: WebSocket, session_id: str, world_service):
    location = await world_service.get_current_location(session_id)
    if not location:
        return False

    state = world_service.get_world_state_snapshot(session_id)
    await manager.send_message(ws, "scene_update", {
        "id": location.id,
        "title": location.name,
        "description": location.description,
        "region": location.region,
        "connections": location.connections,
        "weather": state.weather.value,
        "atmosphere": location.atmosphere or state.atmosphere,
        "game_time": {
            "day": state.game_time.day,
            "hour": state.game_time.hour,
            "minute": state.game_time.minute,
            "season": state.game_time.season.value,
            "year": state.game_time.year,
            "formatted": state.game_time.format_time()
        }
    })
    return True


async def send_game_state_update(
    ws: WebSocket,
    session_id: str,
    world_service,
    current_location_id: Optional[str] = None,
):
    location = await world_service.get_current_location(session_id)
    state = world_service.get_world_state_snapshot(session_id)
    if location:
        await manager.send_message(ws, "game_state_update", serialize_game_state(location, state))
        return True

    await manager.send_message(ws, "game_state_update", serialize_partial_game_state(
        session_id=session_id,
        state=state,
        current_location_id=current_location_id,
    ))
    return False


def _story_events_to_conversations(session_id: str, limit: int = 100) -> list[dict]:
    """Convert persisted story events into frontend chat messages."""
    db = DatabaseService.get_instance()
    return EventLogService(db).get_conversation_history(session_id, limit=limit)


async def send_story_outline(ws: WebSocket, session_id: str):
    outline = _director_service.get_outline(session_id)
    if not outline:
        return

    if hasattr(outline, "model_dump"):
        outline_dict = outline.model_dump()
    elif hasattr(outline, "dict"):
        outline_dict = outline.dict()
    else:
        outline_dict = dict(vars(outline))
    for field in ("created_at", "updated_at"):
        if outline_dict.get(field):
            outline_dict[field] = outline_dict[field].isoformat()

    for beat in outline_dict.get("story_beats", []):
        if beat.get("triggered_at"):
            beat["triggered_at"] = beat["triggered_at"].isoformat()

    await manager.send_message(ws, "story_outline_updated", {
        "outline": outline_dict
    })


async def send_error(ws: WebSocket, message: str, **extra):
    await manager.send_message(ws, "error", error_payload(message, **extra))


async def send_load_warning(ws: WebSocket, session_id: str, stage: str, message: str):
    await manager.send_message(
        ws,
        "session_load_warning",
        serialize_session_load_warning(session_id, stage, message),
    )


async def send_session_created(
    ws: WebSocket,
    session: GameSession,
    session_id: str,
    conversations: Optional[list[dict]] = None,
):
    await manager.send_message(ws, "session_created", {
        "sessionId": session_id,
        "playerId": session.player_id,
        "sessionName": session.session_name,
        "gameMode": session.game_mode,
        "conversations": conversations if conversations is not None else _story_events_to_conversations(session_id),
    })


async def send_loaded_session_recaps_and_summary(ws: WebSocket, session_id: str):
    recap_service = get_recap_service()
    try:
        recaps = await recap_service.get_recent_recaps(session_id, limit=5)
    except Exception as e:
        logger.warning(f"Failed to load recaps for session {session_id}: {e}")
        recaps = []
        await send_load_warning(ws, session_id, "recaps", "Failed to load recaps; continuing with empty recap list.")
    await manager.send_message(ws, "initial_recaps_loaded", {
        "recaps": serialize_recap_list(recaps),
    })

    try:
        summary = await recap_service.generate_session_summary(session_id)
    except Exception as e:
        logger.warning(f"Failed to generate summary for session {session_id}: {e}")
        summary = None
        await send_load_warning(ws, session_id, "summary", "Failed to generate session summary; world state will still load.")
    if summary:
        await manager.send_message(ws, "session_summary_updated", {
            "summary": serialize_session_summary(summary),
        })

    if not recaps:
        try:
            initial_recap = await recap_service.generate_recap(
                session_id,
                title="冒险开始",
                time_range_hours=1,
            )
        except Exception as e:
            logger.warning(f"Failed to generate initial recap for session {session_id}: {e}")
            initial_recap = None
            await send_load_warning(ws, session_id, "recap_generation", "Failed to generate initial recap.")
        if initial_recap:
            await manager.send_message(ws, "session_recap_generated", {
                "recap": serialize_session_recap(initial_recap),
            })
            await manager.send_message(ws, "character_response", {
                "characterId": "system",
                "characterName": "系统",
                "content": f"📖 欢迎来到这个世界！\n\n{initial_recap.summary}",
                "type": "narration",
            })
        return

    try:
        should_generate = await recap_service.should_generate_recap(session_id, min_events=5, min_time_hours=1)
    except Exception as e:
        logger.warning(f"Failed to evaluate recap generation for session {session_id}: {e}")
        should_generate = False
        await send_load_warning(ws, session_id, "recap_policy", "Failed to evaluate auto recap policy.")
    if should_generate:
        try:
            new_recap = await recap_service.auto_generate_contextual_recap(session_id)
        except Exception as e:
            logger.warning(f"Failed to auto-generate recap for session {session_id}: {e}")
            new_recap = None
            await send_load_warning(ws, session_id, "recap_generation", "Failed to auto-generate contextual recap.")
        if new_recap:
            await manager.send_message(ws, "session_recap_generated", {
                "recap": serialize_session_recap(new_recap),
            })
            await manager.send_message(ws, "character_response", {
                "characterId": "system",
                "characterName": "系统",
                "content": f"📖 已生成新的前情提要: \"{new_recap.title}\"\n\n{new_recap.summary}",
                "type": "narration",
            })


async def send_loaded_session_state(ws: WebSocket, session: GameSession, session_id: str, world_service):
    if session.current_location_id:
        scene_sent = await send_scene_state(ws, session_id, world_service)
        if not scene_sent:
            await send_game_state_update(
                ws,
                session_id,
                world_service,
                current_location_id=session.current_location_id,
            )
    else:
        await send_game_state_update(ws, session_id, world_service, current_location_id=None)
    await send_story_outline(ws, session_id)


def apply_structured_menu_selection(intent, selected_option: Optional[dict]):
    if not selected_option:
        return intent

    action = selected_option.get("action") or {}
    if selected_option.get("source") != "structured_followup" or not action:
        return intent

    action_type = action.get("type")
    intent_by_action = {
        "suggest_observation": ("question", "observation"),
        "suggest_dialogue": ("speech", "dialogue"),
        "suggest_movement": ("action", "movement"),
        "suggest_guidance": ("question", "guidance_request"),
        "suggest_status": ("question", "character_status"),
        "suggest_relationship": ("question", "relationship_query"),
    }

    if action_type == "continue_sub_action" and action.get("intent"):
        intent.intent = action.get("intent")
        intent.action_type = action.get("action_type") or intent.action_type
    elif action_type in intent_by_action:
        intent.action_type, intent.intent = intent_by_action[action_type]

    if action.get("target_location_id") or action.get("target_location_name"):
        intent.target_location = action.get("target_location_id") or action.get("target_location_name")
    if action.get("target_character_id") or action.get("target_character_name"):
        intent.target_character = action.get("target_character_id") or action.get("target_character_name")

    intent.confidence = max(intent.confidence, 95)
    intent.contextual_hints = list({
        *intent.contextual_hints,
        "structured_menu_action",
    })
    intent.metadata["structured_menu_action"] = action
    return intent


async def handle_load_session(ws: WebSocket, payload: dict, db: DatabaseService, world_service):
    session_check = require_existing_session(
        db,
        payload,
        missing_message="Session ID is required for loading",
        not_found_message="Session not found",
    )
    if not session_check.exists:
        await send_error(ws, session_check.error_message or "Session not found")
        return

    session_id = session_check.session_id
    session = db.get_game_session(session_id)
    db.update_session_activity(session_id)
    await send_session_created(ws, session, session_id)
    await send_loaded_session_recaps_and_summary(ws, session_id)
    await send_loaded_session_state(ws, session, session_id, world_service)


def create_session_record(db: DatabaseService, player_id: str, session_name: str, game_mode: str):
    session_id = str(uuid.uuid4())
    db.create_game_session(
        session_id=session_id,
        player_id=player_id,
        session_name=session_name,
        game_mode=game_mode,
    )
    session = db.get_game_session(session_id)
    return session_id, session


async def generate_session_scene(
    ws: WebSocket,
    initial_scene_service,
    session_id: str,
    session_name: str,
    inspiration: str,
    setting: str,
    game_mode: str,
):
    await send_pipeline_update(ws, "narrative", "processing", "Setting the stage")
    return await initial_scene_service.generate_initial_scene(
        session_id=session_id,
        session_name=session_name,
        inspiration=inspiration,
        setting=setting,
        game_mode=game_mode,
    )


async def persist_and_send_initial_narration(
    ws: WebSocket,
    session_id: str,
    event_log_service: EventLogService,
    scene_package,
):
    initial_narration = f"{scene_package.narration}\n\n{scene_package.player_guidance}"
    event_log_service.record_world_change(
        session_id=session_id,
        description=initial_narration,
        source="narrator",
        payload={"kind": "initial_scene"},
    )
    await manager.send_message(ws, "character_response", {
        "characterId": "narrator",
        "characterName": "Narrator",
        "content": initial_narration,
        "type": "narration",
    })


async def generate_and_send_initial_outline(ws: WebSocket, session_id: str, setting: str):
    try:
        outline = await _director_service.generate_story_outline(
            session_id=session_id,
            theme=setting,
            setting=setting,
        )
        if outline:
            await send_story_outline(ws, session_id)
            logger.info(f"Sent story outline to session {session_id}")
    except Exception as e:
        logger.warning(f"Could not generate story outline: {e}")


async def handle_create_session(
    ws: WebSocket,
    payload: dict,
    db: DatabaseService,
    world_service,
    event_log_service: EventLogService,
):
    request_context = resolve_request_context(payload)
    player_id = request_context.user_id
    session_name = payload.get("sessionName", "New Adventure")
    game_mode = request_context.game_mode
    inspiration = payload.get("inspiration", "")
    initial_scene_service = get_initial_scene_service()

    session_id, session = create_session_record(db, player_id, session_name, game_mode)
    logger.info(f"Created session {session_id} with mode {game_mode}")

    scene_package = await generate_session_scene(
        ws,
        initial_scene_service,
        session_id,
        session_name,
        inspiration,
        request_context.setting,
        game_mode,
    )

    await send_session_created(ws, session, session_id, conversations=[])
    await send_scene_state(ws, session_id, world_service)
    await persist_and_send_initial_narration(ws, session_id, event_log_service, scene_package)
    await generate_and_send_initial_outline(ws, session_id, request_context.setting)


async def resolve_player_turn_context(
    ws: WebSocket,
    payload: dict,
    db: DatabaseService,
):
    request_context = resolve_request_context(payload)
    session_id = request_context.session_id or RuntimeConfig.get_default_session_id()
    player_id = request_context.player_id
    game_session = db.get_game_session(session_id)
    if not game_session:
        await send_error(ws, "Session not found", sessionId=session_id)
        return None

    return request_context, session_id, player_id, game_session


async def classify_player_intent_and_mode(
    ws: WebSocket,
    input_text: str,
    session_id: str,
    player_id: str,
    game_session: GameSession,
    world_service,
    character_service,
):
    await send_pipeline_update(ws, "intent", "processing", "Analyzing player input")
    intent_service = get_intent_service()
    intent = await intent_service.classify(
        input_text=input_text,
        session_id=session_id,
        player_id=player_id,
        world_service=world_service,
        character_service=character_service,
    )
    resolved_input = intent.metadata.get("resolved_input")
    if intent.intent == "menu_selection" and resolved_input:
        selected_option = intent.metadata.get("selected_option")
        selection_number = intent.metadata.get("selection_number")
        resolved_intent = await intent_service.classify(
            input_text=resolved_input,
            session_id=session_id,
            player_id=player_id,
            world_service=world_service,
            character_service=character_service,
        )
        resolved_intent.metadata.update({
            "original_input": input_text,
            "resolved_from_menu_selection": True,
            "selection_number": selection_number,
            "selected_option": selected_option,
        })
        resolved_intent = apply_structured_menu_selection(resolved_intent, selected_option)
        resolved_intent.contextual_hints = list({
            *resolved_intent.contextual_hints,
            "menu_selection_resolved",
        })
        intent = resolved_intent

    game_mode_service = get_game_mode_service()
    game_mode_plan = game_mode_service.plan_for(
        game_mode=game_session.game_mode,
        intent=intent,
        session_metadata=game_session.session_metadata,
    )
    await send_pipeline_update(
        ws,
        "intent",
        "completed",
        f"Intent: {intent.intent} ({intent.confidence}%), mode: {game_mode_plan.mode}",
    )
    return intent, game_mode_service, game_mode_plan


async def run_player_turn_agent(
    input_text: str,
    session_id: str,
    player_id: str,
    world_service,
    character_service,
    game_action_service,
    intent,
    game_mode_plan,
):
    from app.agent.core import determine_response_budget

    response_budget_chars, response_style = determine_response_budget(intent)
    context = AgentContext(
        session_id=session_id,
        player_id=player_id,
        world_service=world_service,
        character_service=character_service,
        memory_service=character_service.memory_service,
        director_service=_director_service,
        intent=intent,
        game_mode_plan=game_mode_plan,
        game_action_service=game_action_service,
        response_budget_chars=response_budget_chars,
        response_style=response_style,
        reasoning_enabled=False,
    )

    logger.info(f"[DEBUG] 开始Agent处理 - Session: {session_id}")
    logger.info(f"[DEBUG] Agent规划上下文已就绪 - Session: {session_id}")
    return context


async def publish_player_turn_result(
    ws: WebSocket,
    session_id: str,
    world_service,
    event_log_service,
    result,
    mode_update,
):
    for event in result.pipeline_events:
        await send_pipeline_update(
            ws,
            event.get("stage", "domain"),
            event.get("status", "completed"),
            event.get("message", ""),
        )

    await manager.send_message(ws, "character_response", {
        "characterId": "dungeon_master",
        "characterName": "AI Game Master",
        "content": result.response,
        "type": "narration",
    })

    await send_scene_state(ws, session_id, world_service)
    logger.debug(f"Agent thought hidden from client: {result.thought}")
    logger.info(
        f"[DEBUG] 工具统计: 总执行 {result.tool_stats.get('total_executions', 0)}, "
        f"成功率 {result.tool_stats.get('success_rate', 0)}%"
    )


def build_post_commit_callbacks(
    ws: WebSocket,
    session_id: str,
    world_service,
    event_log_service,
):
    async def scene_update_callback(_turn_result):
        await send_scene_state(ws, session_id, world_service)

    async def story_beat_callback(turn_result):
        if turn_result.mode_update and getattr(turn_result.mode_update, "completed_beat_ids", None):
            await send_story_outline(ws, session_id)

    async def websocket_push_callback(turn_result):
        result = turn_result.agent_result
        for event in result.pipeline_events:
            await send_pipeline_update(
                ws,
                event.get("stage", "domain"),
                event.get("status", "completed"),
                event.get("message", ""),
            )

        await manager.send_message(ws, "character_response", {
            "characterId": "dungeon_master",
            "characterName": "AI Game Master",
            "content": result.response,
            "type": "narration",
        })

        for effect in turn_result.committed_effects:
            if effect.get("type") in {"record_action_world_effect", "record_world_change"}:
                recorded = effect.get("recorded_event")
                description = (
                    recorded.get("description")
                    if isinstance(recorded, dict)
                    else effect.get("description") or result.response
                )
                await manager.send_message(ws, "world_event", {
                    "description": description,
                })

    async def recap_callback(_turn_result):
        recap_service = get_recap_service()
        try:
            should_generate = await recap_service.should_generate_recap(
                session_id,
                min_events=5,
                min_time_hours=1,
            )
        except Exception as e:
            logger.warning(f"Failed to evaluate post-commit recap policy for {session_id}: {e}")
            return

        if not should_generate:
            return

        try:
            recap = await recap_service.auto_generate_contextual_recap(session_id)
        except Exception as e:
            logger.warning(f"Failed to generate post-commit recap for {session_id}: {e}")
            return

        if recap:
            await manager.send_message(ws, "session_recap_generated", {
                "recap": serialize_session_recap(recap),
            })

    return [scene_update_callback, story_beat_callback, websocket_push_callback, recap_callback]

async def handle_message(ws: WebSocket, client_id: str, message: dict):
    m_type = message.get("type")
    payload = message.get("payload", {})
    
    world_service = get_world_service()
    character_service = get_character_service()
    db = DatabaseService.get_instance()
    event_log_service = get_event_log_service()
    game_action_service = get_game_action_service()
    turn_pipeline = get_turn_pipeline()
    
    if m_type == "ping":
        await manager.send_message(ws, "pong", {"message": "alive"})
        
    elif m_type == "login":
        # Simple login acknowledgment
        username = payload.get("username", "Guest")
        user_id = username.lower() # Simple derivation for now
        await manager.send_message(ws, "login_success", {
            "username": username,
            "userId": user_id
        })

    elif m_type == "get_user_sessions":
        request_context = resolve_request_context(payload)
        user_id = request_context.user_id
        sessions = db.get_player_sessions(user_id)
        # Convert objects to dicts for JSON serialization
        session_list = []
        for s in sessions:
            session_list.append({
                "id": s.id,
                "session_name": s.session_name,
                "game_mode": s.game_mode,
                "last_activity": s.last_activity.isoformat() if s.last_activity else None
            })
        await manager.send_message(ws, "user_sessions", {"sessions": session_list})

    elif m_type == "load_session":
        await handle_load_session(ws, payload, db, world_service)


    elif m_type == "create_session":
        await handle_create_session(ws, payload, db, world_service, event_log_service)

    elif m_type == "player_input":
        input_text = payload.get("input", "")
        turn_context = await resolve_player_turn_context(ws, payload, db)
        if not turn_context:
            return
        _, session_id, player_id, game_session = turn_context

        intent, game_mode_service, game_mode_plan = await classify_player_intent_and_mode(
            ws,
            input_text,
            session_id,
            player_id,
            game_session,
            world_service,
            character_service,
        )
        effective_input = intent.input_text
        
        context = await run_player_turn_agent(
            effective_input,
            session_id,
            player_id,
            world_service,
            character_service,
            game_action_service,
            intent,
            game_mode_plan,
        )

        mode_update = game_mode_service.apply_turn_result(
            plan=game_mode_plan,
            intent=intent,
            input_text=effective_input,
            session_id=session_id,
            director_service=_director_service,
            db=db,
            event_log_service=event_log_service,
            persist=False,
        )
        turn_result = await turn_pipeline.run(
            input_text=effective_input,
            context=context,
            world_service=world_service,
            character_service=character_service,
            event_log_service=event_log_service,
            mode_update=mode_update,
            mode_update_effect={
                "type": "apply_mode_update",
                "game_mode_service": game_mode_service,
                "plan": game_mode_plan,
                "intent": intent,
                "input_text": effective_input,
                "director_service": _director_service,
                "db": db,
            },
            process_func=process_player_input,
            post_commit_callbacks=build_post_commit_callbacks(
                ws,
                session_id,
                world_service,
                event_log_service,
            ),
        )
        logger.info(f"[DEBUG] Agent处理完成 - Session: {session_id}")
        
    elif m_type == "request_game_state":
        # Legacy frontend requests full state
        session_check = require_existing_session(
            db,
            payload,
            missing_message="Session ID is required for game state",
            not_found_message="Session not found",
        )
        if not session_check.exists:
            await send_error(ws, session_check.error_message or "Session ID is required for game state")
            return

        session_id = session_check.session_id
        session = db.get_game_session(session_id)
        await send_game_state_update(
            ws,
            session_id,
            world_service,
            current_location_id=session.current_location_id if session else None,
        )
        
    elif m_type == "request_character_data":
        char_id = payload.get("characterId")
        request_context = resolve_request_context(payload)
        char = character_service.get_character(char_id, session_id=request_context.session_id)
        if char:
            await manager.send_message(ws, "character_data", char.dict())
        else:
            await send_error(ws, "Character not found", characterId=char_id)
            
    elif m_type == "delete_session":
        session_check = require_existing_session(
            db,
            payload,
            missing_message="Session ID is required for deletion",
            not_found_message="Session not found",
        )
        if session_check.exists:
            session_id = session_check.session_id
            success = db.delete_session(session_id)
            if success:
                await manager.send_message(ws, "session_deleted", {
                    "sessionId": session_id,
                    "message": "Session deleted successfully"
                })
                # Refresh session list
                user_id = resolve_request_context(payload).user_id
                sessions = db.get_player_sessions(user_id)
                session_list = []
                for s in sessions:
                    session_list.append({
                        "id": s.id,
                        "session_name": s.session_name,
                        "game_mode": s.game_mode,
                        "last_activity": s.last_activity.isoformat() if s.last_activity else None
                    })
                await manager.send_message(ws, "user_sessions", {"sessions": session_list})
            else:
                await send_error(ws, "Failed to delete session", sessionId=session_id)
        else:
            await send_error(ws, session_check.error_message or "Session ID is required for deletion")
            
    elif m_type == "request_recaps":
        # 新增：请求获取前情提要
        session_check = require_existing_session(
            db,
            payload,
            missing_message="Session ID is required for recaps",
            not_found_message="Session not found",
        )
        if session_check.exists:
            session_id = session_check.session_id
            recap_service = get_recap_service()
            recaps = await recap_service.get_recent_recaps(session_id, limit=10)
            await manager.send_message(ws, "initial_recaps_loaded", {
                "recaps": serialize_recap_list(recaps)
            })
        else:
            await send_error(ws, session_check.error_message or "Session ID is required for recaps")
        
    elif m_type == "request_summary":
        # 新增：请求获取会话概览
        session_check = require_existing_session(
            db,
            payload,
            missing_message="Session ID is required for summary",
            not_found_message="Session not found",
        )
        if session_check.exists:
            session_id = session_check.session_id
            recap_service = get_recap_service()
            # 强制重新生成概览
            summary = await recap_service.generate_session_summary(session_id)
            
            if summary:
                await manager.send_message(ws, "session_summary_updated", {
                    "summary": serialize_session_summary(summary)
                })
            else:
                await send_error(ws, "Failed to generate session summary", sessionId=session_id)
        else:
            await send_error(ws, session_check.error_message or "Session ID is required for summary")
                
    elif m_type == "trigger_recap_generation":
        # 新增：手动触发前情提要生成
        session_check = require_existing_session(
            db,
            payload,
            missing_message="Session ID is required for recap generation",
            not_found_message="Session not found",
        )
        title = payload.get("title", "近期回顾")
        hours = payload.get("hours", 24)
        
        if session_check.exists:
            session_id = session_check.session_id
            recap_service = get_recap_service()
            recap = await recap_service.generate_recap(session_id, title=title, time_range_hours=hours)
            
            if recap:
                await manager.send_message(ws, "session_recap_generated", {
                    "recap": serialize_session_recap(recap)
                })
            else:
                await send_error(ws, "Failed to generate recap", sessionId=session_id)
        else:
            await send_error(ws, session_check.error_message or "Session ID is required for recap generation")

    elif m_type == "request_replay_timeline":
        session_check = require_existing_session(
            db,
            payload,
            missing_message="Session ID is required for replay timeline",
            not_found_message="Session not found",
        )
        limit = int(payload.get("limit", 100))
        if session_check.exists:
            session_id = session_check.session_id
            timeline = event_log_service.get_replay_timeline(session_id, limit=limit)
            await manager.send_message(ws, "replay_timeline", {
                "sessionId": session_id,
                "events": [event.model_dump() for event in timeline]
            })
        else:
            await send_error(ws, session_check.error_message or "Session ID is required for replay timeline")

    elif m_type == "request_replay_turns":
        session_check = require_existing_session(
            db,
            payload,
            missing_message="Session ID is required for replay turns",
            not_found_message="Session not found",
        )
        limit = int(payload.get("limit", 100))
        if session_check.exists:
            session_id = session_check.session_id
            turns = event_log_service.get_replay_turns(session_id, limit=limit)
            await manager.send_message(ws, "replay_turns", {
                "sessionId": session_id,
                "turns": [turn.model_dump() for turn in turns]
            })
        else:
            await send_error(ws, session_check.error_message or "Session ID is required for replay turns")
            
    else:
        logger.warning(f"Unhandled message type: {m_type}")


if __name__ == "__main__":
    import uvicorn
    port = RuntimeConfig.get_game_server_port()
    uvicorn.run(app, host="0.0.0.0", port=port)
