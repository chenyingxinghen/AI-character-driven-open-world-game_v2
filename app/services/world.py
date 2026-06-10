import random
from typing import List, Optional, Dict
from datetime import datetime, timezone
from loguru import logger
from pydantic_ai import Agent

from ..models.world import (
    LocationConfig, 
    WorldState, 
    GameTime,
    TimeOfDay,
    Season,
    Weather,
    WorldEvent,
    WorldEventType
)
from ..services.llm import LLMService
from ..services.database import DatabaseService
from ..core.runtime_config import RuntimeConfig


class WorldService:
    """Enhanced World Service with time and event systems.
    Stateless w.r.t session data - relies on DatabaseService for state."""
    
    def __init__(self):
        self.db = DatabaseService.get_instance()
        self.events: Dict[str, WorldEvent] = {}
        self._initialize_default_events()
        # Default locations can still be used as blueprints or fallback
        self._default_locations_data = self._get_default_locations_data()
    
    def _get_default_locations_data(self) -> Dict[str, LocationConfig]:
        """Return base location blueprints."""
        hub_location_id = RuntimeConfig.get_fallback_location_id()
        defaults = [
            LocationConfig(
                id=hub_location_id,
                name="Town Square",
                description="The bustling heart of the town. A fountain stands in the center.",
                region="town_center",
                connections=["market", "library", "blacksmith"],
                atmosphere="lively",
                time_descriptions={
                    "dawn": "The square awakens slowly as merchants begin setting up.",
                    "night": "The square is quiet, lit by flickering torches.",
                    "noon": "The square bustles with activity under the midday sun."
                }
            ),
            LocationConfig(
                id="market",
                name="Market District",
                description="Stalls lined with colorful goods. The smell of spices fills the air.",
                region="commercial_district",
                connections=[hub_location_id],
                atmosphere="busy"
            ),
            LocationConfig(
                id="library",
                name="Grand Library",
                description="A quiet building filled with ancient tomes.",
                region="cultural_district",
                connections=[hub_location_id],
                atmosphere="studious"
            ),
            LocationConfig(
                id="blacksmith",
                name="Blacksmith's Forge",
                description="The sound of a hammer striking an anvil rings out.",
                region="industrial_district",
                connections=[hub_location_id],
                atmosphere="industrious"
            )
        ]
        return {loc.id: loc for loc in defaults}
    
    def _normalize_location_name(self, name: str) -> str:
        """标准化地点名称，去除标点符号和多余空格"""
        import re
        cleaned = name.strip()
        
        # 去除结尾的省略号和标点
        cleaned = re.sub(r'[\.。]{2,}$', '', cleaned)
        cleaned = re.sub(r'[\s:：，,。.！!？?…]+$', '', cleaned)
        
        # 处理动词前缀
        verbs = ['回到', '前往', '去', '到', '移动到', 'travel to']
        for verb in verbs:
            if verb in cleaned:
                # 找到动词位置，取后面的部分
                verb_pos = cleaned.find(verb)
                if verb_pos >= 0:
                    cleaned = cleaned[verb_pos + len(verb):].strip()
                    break
        
        # 去除开头的标点符号
        cleaned = re.sub(r'^[^\w\u4e00-\u9fff]+', '', cleaned)
        
        return cleaned

    def _find_location_by_name(self, target_name: str, session_id: str) -> Optional[LocationConfig]:
        """通过名称模糊查找地点"""
        # 获取当前会话的所有地点
        with self.db.session_scope() as session:
            from sqlmodel import select
            from app.models.schemas import LocationDB
            statement = select(LocationDB).where(LocationDB.session_id == session_id)
            locations = session.exec(statement).all()
            
        # 精确匹配
        for loc_db in locations:
            if loc_db.name == target_name:
                return LocationConfig(
                    id=loc_db.id,
                    name=loc_db.name,
                    description=loc_db.description,
                    region=loc_db.region,
                    atmosphere=loc_db.atmosphere,
                    connections=loc_db.connections
                )
        
        # 模糊匹配（包含关系）
        for loc_db in locations:
            if target_name in loc_db.name or loc_db.name in target_name:
                logger.info(f"Fuzzy match found: '{target_name}' ~ '{loc_db.name}'")
                return LocationConfig(
                    id=loc_db.id,
                    name=loc_db.name,
                    description=loc_db.description,
                    region=loc_db.region,
                    atmosphere=loc_db.atmosphere,
                    connections=loc_db.connections
                )
        
        return None

    def _initialize_default_events(self):
        """Initialize some default world events (stateless definitions)."""
        default_events = [
            WorldEvent(
                event_type=WorldEventType.AMBIENT,
                title="Merchant Arrival",
                description="A traveling merchant has arrived with exotic wares.",
                trigger_location_id="market",
                trigger_probability=0.3,
                is_repeatable=True
            ),
            WorldEvent(
                event_type=WorldEventType.WEATHER_CHANGE,
                title="Approaching Storm",
                description="Dark clouds gather on the horizon.",
                trigger_probability=0.1,
                is_repeatable=True,
                effects={"weather_change": "storm"}
            ),
            WorldEvent(
                event_type=WorldEventType.TIME_TRIGGERED,
                title="Town Crier",
                description="The town crier announces the news of the day.",
                trigger_time_of_day=TimeOfDay.NOON,
                trigger_location_id=RuntimeConfig.get_fallback_location_id(),
                is_repeatable=True
            )
        ]
        for event in default_events:
            self.events[event.id] = event
    
    # === State Recovery ===

    def _get_world_state(self, session_id: str) -> WorldState:
        """Reconstruct WorldState from Database Session."""
        session = self.db.get_game_session(session_id)
        if not session:
            # Fallback for unconnected testing
            return WorldState(current_location_id=RuntimeConfig.get_fallback_location_id())
            
        metadata = session.session_metadata or {}
        
        # Recover time
        game_time_dict = metadata.get("game_time", {})
        game_time = GameTime(**game_time_dict) if game_time_dict else GameTime()
        
        # Recover weather
        weather_str = metadata.get("weather", "sunny")
        try:
            weather = Weather(weather_str)
        except ValueError:
            weather = Weather.SUNNY
            
        # Recover recent events
        recent_events = metadata.get("recent_event_ids", [])
        
        return WorldState(
            current_location_id=session.current_location_id or RuntimeConfig.get_fallback_location_id(),
            game_time=game_time,
            weather=weather,
            recent_event_ids=recent_events
        )
        
    def _save_world_state(self, session_id: str, state: WorldState) -> None:
        """Persist WorldState to Database Session metadata."""
        self.db.update_session_location(session_id, state.current_location_id)
        
        updates = {
            "game_time": state.game_time.dict(),
            "weather": state.weather.value,
            "recent_event_ids": state.recent_event_ids[-10:] # Keep last 10
        }
        self.db.update_session_metadata(session_id, updates)
    
    # === Time Management ===
    
    def get_game_time(self, session_id: str) -> GameTime:
        """Get current game time for session."""
        state = self._get_world_state(session_id)
        return state.game_time

    def get_world_state_snapshot(self, session_id: str) -> WorldState:
        """Expose the reconstructed world state for websocket/API consumers."""
        return self._get_world_state(session_id)
    
    def advance_time(self, session_id: str, minutes: int = 30) -> List[WorldEvent]:
        """Advance time and check for triggered events."""
        state = self._get_world_state(session_id)
        
        old_time_of_day = state.game_time.get_time_of_day()
        state.game_time.advance(minutes)
        new_time_of_day = state.game_time.get_time_of_day()
        
        triggered = []
        
        # Check for time-of-day change events
        if old_time_of_day != new_time_of_day:
            logger.info(f"[{session_id}] Time changed: {old_time_of_day.value} -> {new_time_of_day.value}")
            
            # Random weather change at time transitions
            if random.random() < 0.2:
                new_weather = self._pick_random_weather(state.weather)
                state.weather = new_weather
                logger.info(f"[{session_id}] Weather changed to: {new_weather.value}")
            
            # Check for time-triggered events
            triggered.extend(self._check_events(state))
        
        # Save state
        self._save_world_state(session_id, state)
        
        return triggered
    
    def _pick_random_weather(self, current: Weather) -> Weather:
        """Change weather to a new random state."""
        weathers = [w for w in Weather if w != current]
        
        # Weight towards mild weather
        weights = []
        for w in weathers:
            if w in [Weather.SUNNY, Weather.CLEAR, Weather.CLOUDY]:
                weights.append(3)
            elif w in [Weather.RAIN, Weather.OVERCAST]:
                weights.append(2)
            else:
                weights.append(1)
        
        return random.choices(weathers, weights=weights)[0]
    
    def set_weather(self, session_id: str, weather: Weather) -> None:
        """Set weather explicitly."""
        state = self._get_world_state(session_id)
        state.weather = weather
        self._save_world_state(session_id, state)
        logger.info(f"[{session_id}] Weather set to: {weather.value}")
    
    # === Event System ===
    
    def _check_events(self, state: WorldState) -> List[WorldEvent]:
        """Check and trigger applicable events."""
        triggered = []
        time_of_day = state.game_time.get_time_of_day()
        
        for event in self.events.values():
            if event.check_trigger(
                state.current_location_id,
                time_of_day,
                state.weather
            ):
                # Copy event to avoid modifying definition
                trig_event = event.copy()
                trig_event.is_triggered = True
                trig_event.triggered_at = utc_now()
                triggered.append(trig_event)
                
                # Apply effects
                if "weather_change" in trig_event.effects:
                    state.weather = Weather(trig_event.effects["weather_change"])
                
                state.recent_event_ids.append(trig_event.id)
                logger.info(f"Event triggered: {trig_event.title}")
        
        return triggered
    
    def get_recent_events(self, session_id: str, limit: int = 5) -> List[WorldEvent]:
        """Get recently triggered events from state."""
        state = self._get_world_state(session_id)
        ids = state.recent_event_ids[-limit:]
        
        # In a real DB, we'd fetch full event details. 
        # Here we only have IDs, and we assume they map to static definitions 
        # OR we should have persisted them. 
        # For simplicity, we map back to static definitions.
        # This misses dynamic events but suffices for defaults.
        return [self.events[id] for id in ids if id in self.events]
    
    # === Location Management ===
    
    async def get_location(self, session_id: str, location_id: str) -> Optional[LocationConfig]:
        """Get location, generating if needed."""
        # 尝试直接按ID查找
        loc_db = self.db.get_location(location_id)
        if loc_db:
            return LocationConfig(
                id=loc_db.id,
                name=loc_db.name,
                description=loc_db.description,
                region=loc_db.region,
                atmosphere=loc_db.atmosphere,
                connections=loc_db.connections
            )
            
        # 尝试按名称查找（模糊匹配）
        clean_input = self._normalize_location_name(location_id)
        matching_location = self._find_location_by_name(clean_input, session_id)
        if matching_location:
            logger.info(f"Found location by name matching: '{location_id}' -> '{matching_location.id}'")
            return matching_location
            
        # 尝试默认地点
        if location_id in self._default_locations_data:
            # We must SAVE it to DB so it persists for this session/future
            default_loc = self._default_locations_data[location_id]
            self.db.save_location(
                session_id=session_id,
                location_id=default_loc.id,
                name=default_loc.name,
                description=default_loc.description,
                region=default_loc.region,
                atmosphere=default_loc.atmosphere,
                connections=default_loc.connections
            )
            return default_loc

        # 更谨慎的处理：记录警告而不是直接创建
        logger.warning(f"Location '{location_id}' not found in DB or defaults. Consider using existing locations.")
        # 可以返回默认地点或提示信息，而不是立即创建新地点
        # return await self.generate_location(session_id, location_id)
        return None  # 让上层决定如何处理
    
    async def generate_location(self, session_id: str, location_name_or_id: str) -> LocationConfig:
        """Dynamically generate a location using LLM."""
        logger.info(f"Generating dynamic location for: {location_name_or_id}")
        
        clean_name = location_name_or_id.replace("_", " ").title()
        clean_id = location_name_or_id.lower().replace(" ", "_")
        
        state = self._get_world_state(session_id)

        try:
            from app.prompts import WORLD_BUILDER_SYSTEM_PROMPT, get_location_generation_prompt
            model = LLMService.get_model(model_type="main")
            agent = Agent(model, system_prompt=WORLD_BUILDER_SYSTEM_PROMPT)
            
            time_of_day = state.game_time.get_time_of_day().value
            weather = state.weather.value
            
            prompt = get_location_generation_prompt(clean_name, time_of_day, weather)
            result = await agent.run(prompt)
            description = LLMService.clean_response(result.output)
            
            # Determine region/connections from context (simplified)
            current_conn = [state.current_location_id]
            
            new_loc = LocationConfig(
                id=clean_id,
                name=clean_name,
                description=description,
                region="unknown",
                connections=current_conn,
                dynamically_generated=True
            )
            
            # Save to DB
            self.db.save_location(
                session_id=session_id,
                location_id=new_loc.id,
                name=new_loc.name,
                description=new_loc.description,
                region=new_loc.region,
                connections=new_loc.connections
            )
            
            # Bidirectional connection update
            # Need to update current location's connections in DB
            curr_loc_db = self.db.get_location(state.current_location_id)
            if curr_loc_db and clean_id not in curr_loc_db.connections:
                curr_loc_db.connections.append(clean_id)
                self.db.save_location(
                    session_id=session_id,
                    location_id=curr_loc_db.id,
                    name=curr_loc_db.name,
                    description=curr_loc_db.description,
                    region=curr_loc_db.region,
                    atmosphere=curr_loc_db.atmosphere,
                    connections=curr_loc_db.connections
                )
                
            return new_loc

        except Exception as e:
            logger.error(f"Failed to generate location: {e}")
            fallback = LocationConfig(
                id=clean_id,
                name=clean_name,
                description=f"一个名为{clean_name}的神秘地方。",
                connections=[state.current_location_id],
                dynamically_generated=True
            )
            return fallback

    def move_player(self, session_id: str, target_location_id: str) -> bool:
        """Move player and advance time slightly."""
        self.db.update_session_location(session_id, target_location_id)
        self.advance_time(session_id, 15)  # Moving takes about 15 minutes
        return True

    async def get_current_location(self, session_id: str) -> Optional[LocationConfig]:
        """Get current location with time-aware description."""
        state = self._get_world_state(session_id)
        if not state.current_location_id:
            return None
        return await self.get_location(session_id, state.current_location_id)
        # I cannot properly implement async here without changing usage sites.
        # I will leave the async implementation for reference but I'll need to check usage in core.py.
    
    async def get_current_location_async(self, session_id: str) -> Optional[LocationConfig]:
         state = self._get_world_state(session_id)
         return await self.get_location(session_id, state.current_location_id)

    def get_current_location_sync_hack(self, session_id: str) -> Optional[LocationConfig]:
        """Sync wrapper if needed (best effort)."""
        state = self._get_world_state(session_id)
        loc_db = self.db.get_location(state.current_location_id)
        if loc_db:
             return LocationConfig(
                id=loc_db.id,
                name=loc_db.name,
                description=loc_db.description,
                region=loc_db.region,
                atmosphere=loc_db.atmosphere,
                connections=loc_db.connections
            )
        # If not in DB, return default (no generation)
        if state.current_location_id in self._default_locations_data:
            return self._default_locations_data[state.current_location_id]
        return None
def utc_now() -> datetime:
    return datetime.now(timezone.utc)
