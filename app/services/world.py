import random as random_module
import re
from dataclasses import dataclass, field
from typing import Any, List, Optional, Dict, Tuple
from datetime import datetime, timezone
from loguru import logger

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
from ..services.database import LOGICAL_LOCATION_ID_KEY, DatabaseService
from ..services.text_generation import LLMTextGenerationRunner, TextGenerationRunner
from ..core.runtime_config import RuntimeConfig
from ..core.json_parsing import extract_json_object, strip_json_code_fence


@dataclass(frozen=True)
class WeatherTransitionPolicy:
    transition_probability: float = 0.2
    mild_weather_weight: int = 3
    unsettled_weather_weight: int = 2
    severe_weather_weight: int = 1
    mild_weather: Tuple[Weather, ...] = (Weather.SUNNY, Weather.CLEAR, Weather.CLOUDY)
    unsettled_weather: Tuple[Weather, ...] = (Weather.RAIN, Weather.OVERCAST)

    def should_change(self, random_value: float) -> bool:
        return random_value < self.transition_probability

    def weighted_candidates(self, current: Weather) -> tuple[List[Weather], List[int]]:
        candidates = [weather for weather in Weather if weather != current]
        return candidates, [self.weight_for(weather) for weather in candidates]

    def weight_for(self, weather: Weather) -> int:
        if weather in self.mild_weather:
            return self.mild_weather_weight
        if weather in self.unsettled_weather:
            return self.unsettled_weather_weight
        return self.severe_weather_weight


@dataclass(frozen=True)
class DefaultWorldEvent:
    title: str
    description: str
    event_type: WorldEventType = WorldEventType.AMBIENT
    event_id: Optional[str] = None
    trigger_location_id: Optional[str] = None
    trigger_time_of_day: Optional[TimeOfDay] = None
    trigger_weather: Optional[Weather] = None
    trigger_probability: float = 1.0
    effects: Dict[str, Any] = field(default_factory=dict)
    is_repeatable: bool = True

    def build(self) -> WorldEvent:
        values = {
            "event_type": self.event_type,
            "title": self.title,
            "description": self.description,
            "trigger_location_id": self.trigger_location_id,
            "trigger_time_of_day": self.trigger_time_of_day,
            "trigger_weather": self.trigger_weather,
            "trigger_probability": self.trigger_probability,
            "effects": dict(self.effects),
            "is_repeatable": self.is_repeatable,
        }
        if self.event_id:
            values["id"] = self.event_id
        return WorldEvent(**values)


@dataclass(frozen=True)
class WorldEventPolicy:
    recent_event_history_limit: int = 10
    weather_change_effect_key: str = "weather_change"
    default_events: Tuple[DefaultWorldEvent, ...] = field(
        default_factory=lambda: (
            DefaultWorldEvent(
                event_type=WorldEventType.AMBIENT,
                title="Merchant Arrival",
                description="A traveling merchant has arrived with exotic wares.",
                trigger_location_id="market",
                trigger_probability=0.3,
            ),
            DefaultWorldEvent(
                event_type=WorldEventType.WEATHER_CHANGE,
                title="Approaching Storm",
                description="Dark clouds gather on the horizon.",
                trigger_probability=0.1,
                effects={"weather_change": "storm"},
            ),
            DefaultWorldEvent(
                event_type=WorldEventType.TIME_TRIGGERED,
                title="Town Crier",
                description="The town crier announces the news of the day.",
                trigger_time_of_day=TimeOfDay.NOON,
                trigger_location_id=RuntimeConfig.get_fallback_location_id(),
            ),
        )
    )

    def build_default_events(self) -> List[WorldEvent]:
        return [event.build() for event in self.default_events]

    def retained_recent_event_ids(self, event_ids: List[str]) -> List[str]:
        if self.recent_event_history_limit <= 0:
            return []
        return event_ids[-self.recent_event_history_limit:]

    def weather_change_from_effects(self, effects: Dict[str, Any]) -> Optional[Weather]:
        weather_value = effects.get(self.weather_change_effect_key)
        if not weather_value:
            return None
        return Weather(weather_value)


@dataclass(frozen=True)
class WorldStateMetadataPolicy:
    game_time_key: str = "game_time"
    weather_key: str = "weather"
    recent_event_ids_key: str = "recent_event_ids"
    logical_location_id_key: str = LOGICAL_LOCATION_ID_KEY
    default_weather: Weather = Weather.SUNNY

    def logical_location_id(self, loc_db: Any) -> str:
        metadata = (loc_db.location_metadata or {}) if hasattr(loc_db, "location_metadata") else {}
        return metadata.get(self.logical_location_id_key) or loc_db.id

    def game_time_from_metadata(self, metadata: Dict[str, Any]) -> GameTime:
        game_time_dict = metadata.get(self.game_time_key, {})
        return GameTime(**game_time_dict) if game_time_dict else GameTime()

    def weather_from_metadata(self, metadata: Dict[str, Any]) -> Weather:
        weather_str = metadata.get(self.weather_key, self.default_weather.value)
        try:
            return Weather(weather_str)
        except ValueError:
            return self.default_weather

    def recent_event_ids_from_metadata(self, metadata: Dict[str, Any]) -> List[str]:
        return list(metadata.get(self.recent_event_ids_key, []) or [])

    def state_updates(self, state: WorldState, recent_event_ids: List[str]) -> Dict[str, Any]:
        return {
            self.game_time_key: state.game_time.model_dump(),
            self.weather_key: state.weather.value,
            self.recent_event_ids_key: recent_event_ids,
        }


@dataclass(frozen=True)
class DefaultWorldLocation:
    id: str
    name: str
    description: str
    region: str = "unknown"
    connections: Tuple[str, ...] = ()
    atmosphere: Optional[str] = None
    lighting: Optional[str] = None
    time_descriptions: Dict[str, str] = field(default_factory=dict)

    def build(self, hub_location_id: str) -> LocationConfig:
        connections = tuple(
            hub_location_id if location_id == "{hub}" else location_id
            for location_id in self.connections
        )
        return LocationConfig(
            id=hub_location_id if self.id == "{hub}" else self.id,
            name=self.name,
            description=self.description,
            region=self.region,
            connections=list(connections),
            atmosphere=self.atmosphere,
            lighting=self.lighting,
            time_descriptions=dict(self.time_descriptions),
        )


@dataclass(frozen=True)
class WorldDefaultLocationPolicy:
    hub_location_id: Optional[str] = None
    default_locations: Tuple[DefaultWorldLocation, ...] = field(
        default_factory=lambda: (
            DefaultWorldLocation(
                id="{hub}",
                name="Town Square",
                description="The bustling heart of the town. A fountain stands in the center.",
                region="town_center",
                connections=("market", "library", "blacksmith"),
                atmosphere="lively",
                time_descriptions={
                    "dawn": "The square awakens slowly as merchants begin setting up.",
                    "night": "The square is quiet, lit by flickering torches.",
                    "noon": "The square bustles with activity under the midday sun.",
                },
            ),
            DefaultWorldLocation(
                id="market",
                name="Market District",
                description="Stalls lined with colorful goods. The smell of spices fills the air.",
                region="commercial_district",
                connections=("{hub}",),
                atmosphere="busy",
            ),
            DefaultWorldLocation(
                id="library",
                name="Grand Library",
                description="A quiet building filled with ancient tomes.",
                region="cultural_district",
                connections=("{hub}",),
                atmosphere="studious",
            ),
            DefaultWorldLocation(
                id="blacksmith",
                name="Blacksmith's Forge",
                description="The sound of a hammer striking an anvil rings out.",
                region="industrial_district",
                connections=("{hub}",),
                atmosphere="industrious",
            ),
        )
    )

    def resolved_hub_location_id(self) -> str:
        return self.hub_location_id or RuntimeConfig.get_fallback_location_id()

    def build_default_locations(self) -> Dict[str, LocationConfig]:
        hub_location_id = self.resolved_hub_location_id()
        locations = [location.build(hub_location_id) for location in self.default_locations]
        return {location.id: location for location in locations}


@dataclass(frozen=True)
class WorldLocationGenerationPolicy:
    generation_model_type: str = "main"
    generation_source_metadata_key: str = "generation_source"
    llm_generation_source: str = "llm"
    fallback_generation_source: str = "fallback"
    fallback_description_template: str = "一个名为{clean_name}的神秘地方。"
    fallback_region: str = "unknown"
    response_name_key: str = "name"
    response_description_key: str = "description"
    response_summary_key: str = "summary"
    response_region_key: str = "region"
    response_atmosphere_key: str = "atmosphere"
    response_lighting_key: str = "lighting"
    generated_name_underscore_replacement: str = " "
    generated_name_title_case: bool = True
    generated_id_space_replacement: str = "_"
    lookup_trailing_ellipsis_pattern: str = r'[\.。]{2,}$'
    lookup_trailing_punctuation_pattern: str = r'[\s:：，,。.！!？?…]+$'
    lookup_leading_punctuation_pattern: str = r'^[^\w\u4e00-\u9fff]+'
    lookup_movement_verbs: Tuple[str, ...] = ("回到", "前往", "去", "到", "移动到", "travel to")

    def fallback_description(self, clean_name: str) -> str:
        try:
            return self.fallback_description_template.format(clean_name=clean_name)
        except KeyError:
            return f"一个名为{clean_name}的神秘地方。"

    def source_metadata(self, source: str) -> Dict[str, str]:
        return {self.generation_source_metadata_key: source}

    def generated_location_name(self, location_name_or_id: str) -> str:
        clean_name = (location_name_or_id or "").replace(
            "_",
            self.generated_name_underscore_replacement,
        ).strip()
        return clean_name.title() if self.generated_name_title_case else clean_name

    def generated_location_id(self, location_name_or_id: str) -> str:
        return (location_name_or_id or "").strip().lower().replace(" ", self.generated_id_space_replacement)

    def normalize_lookup_name(self, name: str) -> str:
        cleaned = (name or "").strip()
        cleaned = re.sub(self.lookup_trailing_ellipsis_pattern, "", cleaned)
        cleaned = re.sub(self.lookup_trailing_punctuation_pattern, "", cleaned)
        for verb in self.lookup_movement_verbs:
            if verb in cleaned:
                verb_pos = cleaned.find(verb)
                if verb_pos >= 0:
                    cleaned = cleaned[verb_pos + len(verb):].strip()
                    break
        return re.sub(self.lookup_leading_punctuation_pattern, "", cleaned)


class WorldService:
    """Enhanced World Service with time and event systems.
    Stateless w.r.t session data - relies on DatabaseService for state."""

    def __init__(
        self,
        db: Optional[DatabaseService] = None,
        weather_policy: Optional[WeatherTransitionPolicy] = None,
        event_policy: Optional[WorldEventPolicy] = None,
        state_metadata_policy: Optional[WorldStateMetadataPolicy] = None,
        default_location_policy: Optional[WorldDefaultLocationPolicy] = None,
        location_generation_policy: Optional[WorldLocationGenerationPolicy] = None,
        random_source: Optional[Any] = None,
        default_events: Optional[List[WorldEvent]] = None,
        default_locations: Optional[Dict[str, LocationConfig]] = None,
        text_generator: Optional[TextGenerationRunner] = None,
    ):
        self.db = db or DatabaseService.get_instance()
        self.weather_policy = weather_policy or WeatherTransitionPolicy()
        self.event_policy = event_policy or WorldEventPolicy()
        self.state_metadata_policy = state_metadata_policy or WorldStateMetadataPolicy()
        self.default_location_policy = default_location_policy or WorldDefaultLocationPolicy()
        self.location_generation_policy = location_generation_policy or WorldLocationGenerationPolicy()
        self.random_source = random_source or random_module
        self.text_generator = text_generator or LLMTextGenerationRunner()
        self.events: Dict[str, WorldEvent] = {}
        self._initialize_default_events(default_events)
        # Default locations can still be used as blueprints or fallback
        self._default_locations_data = (
            default_locations if default_locations is not None else self._get_default_locations_data()
        )

    def _get_default_locations_data(self) -> Dict[str, LocationConfig]:
        """Return base location blueprints."""
        return self._default_location_policy().build_default_locations()

    def _normalize_location_name(self, name: str) -> str:
        """标准化地点名称，去除标点符号和多余空格"""
        return self._location_generation_policy().normalize_lookup_name(name)

    def _location_config_from_db(self, loc_db) -> LocationConfig:
        logical_id = self._state_metadata_policy().logical_location_id(loc_db)
        return LocationConfig(
            id=logical_id,
            name=loc_db.name,
            description=loc_db.description,
            region=loc_db.region,
            atmosphere=loc_db.atmosphere,
            connections=loc_db.connections,
        )

    def _find_location_by_name(self, target_name: str, session_id: str) -> Optional[LocationConfig]:
        """通过名称模糊查找地点"""
        if not hasattr(self.db, "session_scope"):
            return None

        # 获取当前会话的所有地点
        with self.db.session_scope() as session:
            from sqlmodel import select
            from app.models.schemas import LocationDB
            statement = select(LocationDB).where(LocationDB.session_id == session_id)
            locations = session.exec(statement).all()

        # 精确匹配
        for loc_db in locations:
            if loc_db.name == target_name:
                return self._location_config_from_db(loc_db)

        # 模糊匹配（包含关系）
        for loc_db in locations:
            if target_name in loc_db.name or loc_db.name in target_name:
                logger.info(f"Fuzzy match found: '{target_name}' ~ '{loc_db.name}'")
                return self._location_config_from_db(loc_db)

        return None

    def _initialize_default_events(self, default_events: Optional[List[WorldEvent]] = None):
        """Initialize some default world events (stateless definitions)."""
        events = default_events if default_events is not None else self._get_default_events()
        for event in events:
            self.events[event.id] = event

    def _get_default_events(self) -> List[WorldEvent]:
        return self._event_policy().build_default_events()

    # === State Recovery ===

    def _get_world_state(self, session_id: str) -> WorldState:
        """Reconstruct WorldState from Database Session."""
        session = self.db.get_game_session(session_id)
        if not session:
            # Fallback for unconnected testing
            return WorldState(current_location_id=RuntimeConfig.get_fallback_location_id())

        metadata = session.session_metadata or {}
        state_policy = self._state_metadata_policy()

        # Recover time
        game_time = state_policy.game_time_from_metadata(metadata)

        # Recover weather
        weather = state_policy.weather_from_metadata(metadata)

        # Recover recent events
        recent_events = state_policy.recent_event_ids_from_metadata(metadata)

        return WorldState(
            current_location_id=session.current_location_id or RuntimeConfig.get_fallback_location_id(),
            game_time=game_time,
            weather=weather,
            recent_event_ids=recent_events
        )

    def _save_world_state(self, session_id: str, state: WorldState) -> None:
        """Persist WorldState to Database Session metadata."""
        self.db.update_session_location(session_id, state.current_location_id)

        updates = self._state_metadata_policy().state_updates(
            state,
            self._event_policy().retained_recent_event_ids(state.recent_event_ids),
        )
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
            if self.weather_policy.should_change(self._random()):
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
        weathers, weights = self.weather_policy.weighted_candidates(current)
        return self._choices(weathers, weights=weights)[0]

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
                state.weather,
                random_func=self._random,
            ):
                # Copy event to avoid modifying definition
                trig_event = event.model_copy() if hasattr(event, "model_copy") else event.copy()
                trig_event.is_triggered = True
                trig_event.triggered_at = utc_now()
                triggered.append(trig_event)

                # Apply effects
                weather_change = self._event_policy().weather_change_from_effects(trig_event.effects)
                if weather_change:
                    state.weather = weather_change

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

    def _random(self) -> float:
        return getattr(self, "random_source", random_module).random()

    def _choices(self, population: List[Weather], weights: List[int]) -> List[Weather]:
        return getattr(self, "random_source", random_module).choices(population, weights=weights)

    # === Location Management ===

    async def get_location(self, session_id: str, location_id: str) -> Optional[LocationConfig]:
        """Get location, generating if needed."""
        # 尝试直接按ID查找
        if hasattr(self.db, "get_location_for_session"):
            loc_db = self.db.get_location_for_session(session_id, location_id)
        else:
            loc_db = self.db.get_location(location_id)
        if loc_db:
            return self._location_config_from_db(loc_db)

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

        policy = self._location_generation_policy()
        clean_name = policy.generated_location_name(location_name_or_id)
        clean_id = policy.generated_location_id(location_name_or_id)

        state = self._get_world_state(session_id)

        try:
            from app.prompts import WORLD_BUILDER_SYSTEM_PROMPT, get_location_generation_prompt

            time_of_day = state.game_time.get_time_of_day().value
            weather = state.weather.value

            prompt = get_location_generation_prompt(clean_name, time_of_day, weather)
            output = await self._text_generator().generate(
                prompt,
                system_prompt=WORLD_BUILDER_SYSTEM_PROMPT,
                model_type=policy.generation_model_type,
            )
            location_data = self._parse_location_generation_response(
                output
            )
            current_location = self._get_current_location_row(session_id, state.current_location_id)
            current_conn = [state.current_location_id]

            new_loc = LocationConfig(
                id=clean_id,
                name=location_data.get("name") or clean_name,
                description=location_data.get("description") or policy.fallback_description(clean_name),
                region=location_data.get("region") or getattr(current_location, "region", None) or policy.fallback_region,
                connections=current_conn,
                dynamically_generated=True,
                atmosphere=location_data.get("atmosphere"),
                lighting=location_data.get("lighting"),
            )

            self.db.save_location(
                session_id=session_id,
                location_id=new_loc.id,
                name=new_loc.name,
                description=new_loc.description,
                region=new_loc.region,
                atmosphere=new_loc.atmosphere,
                connections=new_loc.connections,
                metadata=policy.source_metadata(policy.llm_generation_source),
            )

            self._persist_bidirectional_connection(session_id, state.current_location_id, clean_id)

            return new_loc

        except Exception as e:
            logger.error(f"Failed to generate location: {e}")
            policy = self._location_generation_policy()
            fallback = LocationConfig(
                id=clean_id,
                name=clean_name,
                description=policy.fallback_description(clean_name),
                connections=[state.current_location_id],
                dynamically_generated=True
            )
            self.db.save_location(
                session_id=session_id,
                location_id=fallback.id,
                name=fallback.name,
                description=fallback.description,
                region=fallback.region,
                atmosphere=fallback.atmosphere,
                connections=fallback.connections,
                metadata=policy.source_metadata(policy.fallback_generation_source),
            )
            self._persist_bidirectional_connection(session_id, state.current_location_id, fallback.id)
            return fallback

    def _text_generator(self) -> TextGenerationRunner:
        return getattr(self, "text_generator", LLMTextGenerationRunner())

    def _location_generation_policy(self) -> WorldLocationGenerationPolicy:
        return getattr(self, "location_generation_policy", WorldLocationGenerationPolicy())

    def _state_metadata_policy(self) -> WorldStateMetadataPolicy:
        return getattr(self, "state_metadata_policy", WorldStateMetadataPolicy())

    def _event_policy(self) -> WorldEventPolicy:
        return getattr(self, "event_policy", WorldEventPolicy())

    def _default_location_policy(self) -> WorldDefaultLocationPolicy:
        return getattr(self, "default_location_policy", WorldDefaultLocationPolicy())

    def _parse_location_generation_response(self, response: str) -> Dict[str, str]:
        policy = self._location_generation_policy()
        text = strip_json_code_fence(response)
        data = extract_json_object(response)
        if not data:
            return {"description": text}

        description = data.get(policy.response_description_key) or data.get(policy.response_summary_key) or text
        return {
            "name": str(data.get(policy.response_name_key) or "").strip(),
            "description": str(description or "").strip(),
            "region": str(data.get(policy.response_region_key) or "").strip(),
            "atmosphere": str(data.get(policy.response_atmosphere_key) or "").strip(),
            "lighting": str(data.get(policy.response_lighting_key) or "").strip(),
        }

    def _get_current_location_row(self, session_id: str, location_id: str) -> Optional[Any]:
        if hasattr(self.db, "get_location_for_session"):
            return self.db.get_location_for_session(session_id, location_id)
        return self.db.get_location(location_id)

    def _persist_bidirectional_connection(
        self,
        session_id: str,
        source_location_id: str,
        target_location_id: str,
    ) -> None:
        current_location = self._get_current_location_row(session_id, source_location_id)
        if not current_location or target_location_id in (current_location.connections or []):
            return

        updated_connections = [*(current_location.connections or []), target_location_id]
        current_logical_id = self._location_config_from_db(current_location).id
        self.db.save_location(
            session_id=session_id,
            location_id=current_logical_id,
            name=current_location.name,
            description=current_location.description,
            region=current_location.region,
            atmosphere=current_location.atmosphere,
            connections=updated_connections,
        )

    def move_player(self, session_id: str, target_location_id: str) -> bool:
        """Move player location; logical time advances through SimulationPipeline."""
        self.db.update_session_location(session_id, target_location_id)
        return True

    async def get_current_location(self, session_id: str) -> Optional[LocationConfig]:
        """Get current location with time-aware description."""
        state = self._get_world_state(session_id)
        if not state.current_location_id:
            return None
        return await self.get_location(session_id, state.current_location_id)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)
