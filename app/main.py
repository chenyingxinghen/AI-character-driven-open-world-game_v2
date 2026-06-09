import json
import os
import sys
from datetime import datetime
from typing import Dict, Optional
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from loguru import logger
from dotenv import load_dotenv
from fastapi.middleware.cors import CORSMiddleware

# 将项目根目录添加到 sys.path
sys.path.append(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))




load_dotenv()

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


from app.agent.core import process_player_input, AgentContext

# Initialize Services via State
from app.state import (
    get_world_service, 
    get_character_service,
    get_initial_scene_service,
    get_intent_service,
    get_game_mode_service,
    get_event_log_service,
    get_game_action_service,
)
from app.services.memory import MemoryService
from app.services.director import DirectorService
from app.services.database import DatabaseService
from app.models.schemas import GameSession

# Global director service instance
_director_service = DirectorService()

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
        return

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


def _story_events_to_conversations(session_id: str, limit: int = 100) -> list[dict]:
    """Convert persisted story events into frontend chat messages."""
    db = DatabaseService.get_instance()
    return EventLogService(db).get_conversation_history(session_id, limit=limit)


async def send_story_outline(ws: WebSocket, session_id: str):
    outline = _director_service.get_outline(session_id)
    if not outline:
        return

    outline_dict = outline.dict()
    for field in ("created_at", "updated_at"):
        if outline_dict.get(field):
            outline_dict[field] = outline_dict[field].isoformat()

    for beat in outline_dict.get("story_beats", []):
        if beat.get("triggered_at"):
            beat["triggered_at"] = beat["triggered_at"].isoformat()

    await manager.send_message(ws, "story_outline_updated", {
        "outline": outline_dict
    })

async def handle_message(ws: WebSocket, client_id: str, message: dict):
    m_type = message.get("type")
    payload = message.get("payload", {})
    
    world_service = get_world_service()
    character_service = get_character_service()
    db = DatabaseService.get_instance()
    event_log_service = get_event_log_service()
    game_action_service = get_game_action_service()
    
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
        user_id = payload.get("userId", "player1")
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
        session_id = payload.get("sessionId") or payload.get("session_id")
        session = db.get_game_session(session_id)
        if session:
            # Update activity
            db.update_session_activity(session_id)
            
            # Notify success
            await manager.send_message(ws, "session_created", {
                "sessionId": session_id,
                "playerId": session.player_id,
                "sessionName": session.session_name,
                "gameMode": session.game_mode,
                "conversations": _story_events_to_conversations(session_id)
            })
            
            # 自动请求前情提要和会话概览
            try:
                recap_service = get_recap_service()
                
                # 获取最近的前情提要
                recaps = await recap_service.get_recent_recaps(session_id, limit=5)
                recap_list = []
                for r in recaps:
                    recap_list.append({
                        "id": r.id,
                        "session_id": r.session_id,
                        "title": r.title,
                        "summary": r.summary,
                        "key_events": r.key_events,
                        "character_developments": r.character_developments,
                        "start_time": r.start_time.isoformat(),
                        "end_time": r.end_time.isoformat(),
                        "created_at": r.created_at.isoformat()
                    })
                
                await manager.send_message(ws, "initial_recaps_loaded", {
                    "recaps": recap_list
                })
                
                # 获取或生成会话概览
                summary = await recap_service.generate_session_summary(session_id)
                if summary:
                    summary_data = {
                        "id": summary.id,
                        "session_id": summary.session_id,
                        "total_events": summary.total_events,
                        "total_interactions": summary.total_interactions,
                        "unique_characters_involved": summary.unique_characters_involved,
                        "locations_visited": summary.locations_visited,
                        "narrative_summary": summary.narrative_summary,
                        "emotional_arc": summary.emotional_arc,
                        "key_themes": summary.key_themes,
                        "first_event_time": summary.first_event_time.isoformat() if summary.first_event_time else None,
                        "last_event_time": summary.last_event_time.isoformat() if summary.last_event_time else None,
                        "created_at": summary.created_at.isoformat(),
                        "updated_at": summary.updated_at.isoformat()
                    }
                    
                    await manager.send_message(ws, "session_summary_updated", {
                        "summary": summary_data
                    })
                
                # 对于新会话，总是生成初始前情提要
                if not recaps:  # 如果没有历史提要
                    initial_recap = await recap_service.generate_recap(
                        session_id, 
                        title="冒险开始", 
                        time_range_hours=1
                    )
                    if initial_recap:
                        initial_recap_data = {
                            "id": initial_recap.id,
                            "session_id": initial_recap.session_id,
                            "title": initial_recap.title,
                            "summary": initial_recap.summary,
                            "key_events": initial_recap.key_events,
                            "character_developments": initial_recap.character_developments,
                            "start_time": initial_recap.start_time.isoformat(),
                            "end_time": initial_recap.end_time.isoformat(),
                            "created_at": initial_recap.created_at.isoformat()
                        }
                        
                        await manager.send_message(ws, "session_recap_generated", {
                            "recap": initial_recap_data
                        })
                        
                        # 添加系统通知
                        await manager.send_message(ws, "character_response", {
                            "characterId": "system",
                            "characterName": "系统",
                            "content": f"📖 欢迎来到这个世界！\n\n{initial_recap.summary}",
                            "type": "narration"
                        })
                else:
                    # 检查是否需要生成新的前情提要
                    should_generate = await recap_service.should_generate_recap(session_id, min_events=5, min_time_hours=1)
                    if should_generate:
                        new_recap = await recap_service.auto_generate_contextual_recap(session_id)
                        if new_recap:
                            new_recap_data = {
                                "id": new_recap.id,
                                "session_id": new_recap.session_id,
                                "title": new_recap.title,
                                "summary": new_recap.summary,
                                "key_events": new_recap.key_events,
                                "character_developments": new_recap.character_developments,
                                "start_time": new_recap.start_time.isoformat(),
                                "end_time": new_recap.end_time.isoformat(),
                                "created_at": new_recap.created_at.isoformat()
                            }
                            
                            await manager.send_message(ws, "session_recap_generated", {
                                "recap": new_recap_data
                            })
                            
                            # 添加系统通知
                            await manager.send_message(ws, "character_response", {
                                "characterId": "system",
                                "characterName": "系统",
                                "content": f"📖 已生成新的前情提要: \"{new_recap.title}\"\n\n{new_recap.summary}",
                                "type": "narration"
                            })
                        
            except Exception as e:
                logger.warning(f"Failed to load recaps/summary for session {session_id}: {e}")
                # 即使出错也继续加载场景
                pass
            
            # Send current location state if it exists
            if session.current_location_id:
                await send_scene_state(ws, session_id, world_service)

            await send_story_outline(ws, session_id)
        else:
            await manager.send_message(ws, "error", {"message": "Session not found"})


    elif m_type == "create_session":
        # Initialize a new session
        import uuid
        session_id = str(uuid.uuid4())
        player_id = payload.get("userId", "player1")
        session_name = payload.get("sessionName", "New Adventure")

        game_mode = payload.get("gameMode", "guided")
        inspiration = payload.get("inspiration", "")
        
        # Initialize Services
        initial_scene_service = get_initial_scene_service()
        
        # Create session in DB
        db.create_game_session(
            session_id=session_id,
            player_id=player_id,
            session_name=session_name,
            game_mode=game_mode
        )
        
        logger.info(f"Created session {session_id} with mode {game_mode}")
        
        # Generate Initial Scene (async)
        await send_pipeline_update(ws, "narrative", "processing", "Setting the stage")
        scene_package = await initial_scene_service.generate_initial_scene(
            session_id=session_id,
            session_name=session_name,
            inspiration=inspiration,
            setting=payload.get("setting", "fantasy"),
            game_mode=game_mode
        )
        
        # Notify client of session creation
        await manager.send_message(ws, "session_created", {
            "sessionId": session_id,
            "playerId": player_id,
            "sessionName": session_name,
            "gameMode": game_mode,
            "conversations": []
        })
        
        # Send initial world state
        await send_scene_state(ws, session_id, world_service)

        initial_narration = f"{scene_package.narration}\n\n{scene_package.player_guidance}"

        # Save initial narration before notifying the client so replay refreshes see it.
        event_log_service.record_world_change(
            session_id=session_id,
            description=initial_narration,
            source="narrator",
            payload={"kind": "initial_scene"},
        )
        
        # Send initial narration
        await manager.send_message(ws, "character_response", {
            "characterId": "narrator",
            "characterName": "Narrator",
            "content": initial_narration,
            "type": "narration"
        })
        
        # Generate initial story outline (async)
        try:
            outline = await _director_service.generate_story_outline(
                session_id=session_id,
                theme=payload.get("setting", "fantasy"),
                setting=payload.get("setting", "fantasy")
            )
            # Send outline to frontend
            if outline:
                outline_dict = outline.dict()
                # Convert datetime objects to ISO strings
                outline_dict['created_at'] = outline_dict['created_at'].isoformat() if outline_dict.get('created_at') else None
                outline_dict['updated_at'] = outline_dict['updated_at'].isoformat() if outline_dict.get('updated_at') else None
                await manager.send_message(ws, "story_outline_updated", {
                    "outline": outline_dict
                })
                logger.info(f"Sent story outline to session {session_id}")
        except Exception as e:
            logger.warning(f"Could not generate story outline: {e}")

    elif m_type == "player_input":
        input_text = payload.get("input", "")
        session_id = payload.get("sessionId") or payload.get("session_id") or "default_session"
        player_id = payload.get("playerId") or payload.get("userId") or "player1"

        await send_pipeline_update(ws, "intent", "processing", "Analyzing player input")
        intent_service = get_intent_service()
        intent = await intent_service.classify(
            input_text=input_text,
            session_id=session_id,
            player_id=player_id,
            world_service=world_service,
            character_service=character_service,
        )
        game_session = db.get_game_session(session_id)
        game_mode_service = get_game_mode_service()
        game_mode_plan = game_mode_service.plan_for(
            game_mode=game_session.game_mode if game_session else payload.get("gameMode"),
            intent=intent,
            session_metadata=game_session.session_metadata if game_session else {},
        )
        await send_pipeline_update(
            ws,
            "intent",
            "completed",
            f"Intent: {intent.intent} ({intent.confidence}%), mode: {game_mode_plan.mode}"
        )
        
        # Save player input as structured story event
        event_log_service.record_player_action(
            session_id=session_id,
            player_id=player_id,
            input_text=input_text,
            intent=intent,
            game_mode_plan=game_mode_plan,
        )

        # Prepare context with all services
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
        )
        
        # Process through Agent
        logger.info(f"[DEBUG] 开始Agent处理 - Session: {session_id}")
        result = await process_player_input(input_text, context)
        logger.info(f"[DEBUG] Agent处理完成 - Session: {session_id}")

        mode_update = game_mode_service.apply_turn_result(
            plan=game_mode_plan,
            intent=intent,
            input_text=input_text,
            session_id=session_id,
            director_service=_director_service,
            db=db,
            event_log_service=event_log_service,
        )
        if mode_update.response_suffix:
            result.response = f"{result.response}{mode_update.response_suffix}"
        if mode_update.completed_beat_ids:
            await send_story_outline(ws, session_id)

        for event in result.pipeline_events:
            await send_pipeline_update(
                ws,
                event.get("stage", "domain"),
                event.get("status", "completed"),
                event.get("message", "")
            )
        
        # Send character response
        await manager.send_message(ws, "character_response", {
            "characterId": "dungeon_master",
            "characterName": "AI Game Master",
            "content": result.response,
            "type": "narration"
        })

        # Save agent response as structured story event
        event_log_service.record_npc_response(
            session_id=session_id,
            response=result.response,
            thought=result.thought,
            mode_update=mode_update,
            tool_stats=result.tool_stats,
            game_action_result=result.game_action_result,
        )
        action_world_event = event_log_service.record_action_world_effect(
            session_id=session_id,
            game_action_result=result.game_action_result,
        )
        if action_world_event:
            await manager.send_message(ws, "world_event", {
                "description": action_world_event["description"]
                if isinstance(action_world_event, dict)
                else result.response
            })
        
        # 发送调试信息
        if hasattr(result, 'debug_info') and result.debug_info:
            await manager.send_message(ws, "tool_debug_info", {
                "session_id": session_id,
                "debug_info": result.debug_info,
                "tool_stats": result.tool_stats,
                "mode_update": mode_update.model_dump(),
                "game_action_result": result.game_action_result,
            })
            logger.info(f"[DEBUG] 发送调试信息 - Session: {session_id}, 工具调用数: {len(result.debug_info)}")

        if result.director_intervention:
            await manager.send_message(ws, "director_intervention", {
                "intervention": result.director_intervention
            })

            if result.director_intervention.get("intervention_type") == "event":
                event_log_service.record_world_change(
                    session_id=session_id,
                    description=result.director_intervention.get("content", ""),
                    source="director",
                    payload={
                        "kind": "director_world_event",
                        "intervention": result.director_intervention,
                    },
                )
                await manager.send_message(ws, "world_event", {
                    "description": result.director_intervention.get("content", "")
                })

        await send_scene_state(ws, session_id, world_service)
        
        # Log thoughts
        logger.info(f"[DEBUG] Agent思考: {result.thought}")
        logger.info(f"[DEBUG] 工具统计: 总执行 {result.tool_stats.get('total_executions', 0)}, 成功率 {result.tool_stats.get('success_rate', 0)}%")
        
    elif m_type == "request_game_state":
        # Legacy frontend requests full state
        session_id = payload.get("sessionId") or payload.get("session_id") or "default_session"
        loc = await world_service.get_current_location(session_id)
        
        if loc:
            state = world_service.get_world_state_snapshot(session_id)
            await manager.send_message(ws, "game_state_update", {
                "location": {
                    "id": loc.id,
                    "name": loc.name,
                    "description": loc.description,
                    "region": loc.region,
                    "connections": loc.connections
                },
                "game_time": {
                    "day": state.game_time.day,
                    "hour": state.game_time.hour,
                    "minute": state.game_time.minute,
                    "season": state.game_time.season.value,
                    "year": state.game_time.year,
                    "formatted": state.game_time.format_time()
                },
                "weather": state.weather.value,
                "atmosphere": loc.atmosphere or state.atmosphere
            })
        
    elif m_type == "request_character_data":
        char_id = payload.get("characterId")
        char = character_service.get_character(char_id)
        if char:
            await manager.send_message(ws, "character_data", char.dict())
            
    elif m_type == "delete_session":
        session_id = payload.get("sessionId") or payload.get("session_id")
        if session_id:
            success = db.delete_session(session_id)
            if success:
                await manager.send_message(ws, "session_deleted", {
                    "sessionId": session_id,
                    "message": "Session deleted successfully"
                })
                # Refresh session list
                user_id = payload.get("userId", "player1")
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
                await manager.send_message(ws, "error", {
                    "message": "Failed to delete session"
                })
        else:
            await manager.send_message(ws, "error", {
                "message": "Session ID is required for deletion"
            })
            
    elif m_type == "request_recaps":
        # 新增：请求获取前情提要
        session_id = payload.get("sessionId") or payload.get("session_id")
        if session_id:
            recap_service = get_recap_service()
            recaps = await recap_service.get_recent_recaps(session_id, limit=10)
            
            # 转换为可序列化格式
            recap_list = []
            for r in recaps:
                recap_list.append({
                    "id": r.id,
                    "session_id": r.session_id,
                    "title": r.title,
                    "summary": r.summary,
                    "key_events": r.key_events,
                    "character_developments": r.character_developments,
                    "start_time": r.start_time.isoformat(),
                    "end_time": r.end_time.isoformat(),
                    "created_at": r.created_at.isoformat()
                })
            
            await manager.send_message(ws, "initial_recaps_loaded", {
                "recaps": recap_list
            })
        
    elif m_type == "request_summary":
        # 新增：请求获取会话概览
        session_id = payload.get("sessionId") or payload.get("session_id")
        if session_id:
            recap_service = get_recap_service()
            # 强制重新生成概览
            summary = await recap_service.generate_session_summary(session_id)
            
            if summary:
                summary_data = {
                    "id": summary.id,
                    "session_id": summary.session_id,
                    "total_events": summary.total_events,
                    "total_interactions": summary.total_interactions,
                    "unique_characters_involved": summary.unique_characters_involved,
                    "locations_visited": summary.locations_visited,
                    "narrative_summary": summary.narrative_summary,
                    "emotional_arc": summary.emotional_arc,
                    "key_themes": summary.key_themes,
                    "first_event_time": summary.first_event_time.isoformat() if summary.first_event_time else None,
                    "last_event_time": summary.last_event_time.isoformat() if summary.last_event_time else None,
                    "created_at": summary.created_at.isoformat(),
                    "updated_at": summary.updated_at.isoformat()
                }
                
                await manager.send_message(ws, "session_summary_updated", {
                    "summary": summary_data
                })
            else:
                await manager.send_message(ws, "error", {
                    "message": "Failed to generate session summary"
                })
                
    elif m_type == "trigger_recap_generation":
        # 新增：手动触发前情提要生成
        session_id = payload.get("sessionId") or payload.get("session_id")
        title = payload.get("title", "近期回顾")
        hours = payload.get("hours", 24)
        
        if session_id:
            recap_service = get_recap_service()
            recap = await recap_service.generate_recap(session_id, title=title, time_range_hours=hours)
            
            if recap:
                recap_data = {
                    "id": recap.id,
                    "session_id": recap.session_id,
                    "title": recap.title,
                    "summary": recap.summary,
                    "key_events": recap.key_events,
                    "character_developments": recap.character_developments,
                    "start_time": recap.start_time.isoformat(),
                    "end_time": recap.end_time.isoformat(),
                    "created_at": recap.created_at.isoformat()
                }
                
                await manager.send_message(ws, "session_recap_generated", {
                    "recap": recap_data
                })
            else:
                await manager.send_message(ws, "error", {
                    "message": "Failed to generate recap"
                })

    elif m_type == "request_replay_timeline":
        session_id = payload.get("sessionId") or payload.get("session_id")
        limit = int(payload.get("limit", 100))
        if session_id:
            timeline = event_log_service.get_replay_timeline(session_id, limit=limit)
            await manager.send_message(ws, "replay_timeline", {
                "sessionId": session_id,
                "events": [event.model_dump() for event in timeline]
            })
        else:
            await manager.send_message(ws, "error", {
                "message": "Session ID is required for replay timeline"
            })

    elif m_type == "request_replay_turns":
        session_id = payload.get("sessionId") or payload.get("session_id")
        limit = int(payload.get("limit", 100))
        if session_id:
            turns = event_log_service.get_replay_turns(session_id, limit=limit)
            await manager.send_message(ws, "replay_turns", {
                "sessionId": session_id,
                "turns": [turn.model_dump() for turn in turns]
            })
        else:
            await manager.send_message(ws, "error", {
                "message": "Session ID is required for replay turns"
            })
            
    else:
        logger.warning(f"Unhandled message type: {m_type}")


if __name__ == "__main__":
    import uvicorn
    port = int(os.getenv("GAME_SERVER_PORT", 8083))
    uvicorn.run(app, host="0.0.0.0", port=8083)
