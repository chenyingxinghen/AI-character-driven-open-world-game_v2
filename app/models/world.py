from typing import Callable, List, Optional, Dict, Any
from pydantic import BaseModel, Field
from datetime import datetime
from enum import Enum
import uuid


# === 时间系统 ===

class TimeOfDay(str, Enum):
    DAWN = "dawn"
    MORNING = "morning"
    NOON = "noon"
    AFTERNOON = "afternoon"
    EVENING = "evening"
    NIGHT = "night"
    MIDNIGHT = "midnight"


class Season(str, Enum):
    SPRING = "spring"
    SUMMER = "summer"
    AUTUMN = "autumn"
    WINTER = "winter"


class Weather(str, Enum):
    CLEAR = "clear"
    SUNNY = "sunny"
    CLOUDY = "cloudy"
    OVERCAST = "overcast"
    RAIN = "rain"
    STORM = "storm"
    SNOW = "snow"
    FOG = "fog"


class GameTime(BaseModel):
    """In-game time tracking system."""
    day: int = 1
    hour: int = 12  # 0-23
    minute: int = 0  # 0-59
    season: Season = Season.SPRING
    year: int = 1
    
    def get_time_of_day(self) -> TimeOfDay:
        """Get the current time period."""
        if 5 <= self.hour < 7:
            return TimeOfDay.DAWN
        elif 7 <= self.hour < 12:
            return TimeOfDay.MORNING
        elif 12 <= self.hour < 14:
            return TimeOfDay.NOON
        elif 14 <= self.hour < 17:
            return TimeOfDay.AFTERNOON
        elif 17 <= self.hour < 20:
            return TimeOfDay.EVENING
        elif 20 <= self.hour < 24:
            return TimeOfDay.NIGHT
        else:
            return TimeOfDay.MIDNIGHT
    
    def advance(self, minutes: int = 30) -> None:
        """Advance time by the given minutes."""
        self.minute += minutes
        while self.minute >= 60:
            self.minute -= 60
            self.hour += 1
        while self.hour >= 24:
            self.hour -= 24
            self.day += 1
            # Season changes every 30 days
            if self.day % 30 == 1 and self.day > 1:
                seasons = list(Season)
                current_idx = seasons.index(self.season)
                self.season = seasons[(current_idx + 1) % len(seasons)]
                if self.season == Season.SPRING:
                    self.year += 1
    
    def format_time(self) -> str:
        """Format as readable string."""
        period = self.get_time_of_day().value.title()
        return f"Day {self.day}, {self.hour:02d}:{self.minute:02d} ({period})"


# === 地点系统 ===

class LocationConfig(BaseModel):
    """Configuration for a game location."""
    id: str
    name: str
    description: str
    region: str = "unknown"
    connections: List[str] = Field(default_factory=list)
    dynamically_generated: bool = False
    
    # Atmosphere
    atmosphere: Optional[str] = None
    lighting: Optional[str] = None
    
    # NPCs present
    resident_npc_ids: List[str] = Field(default_factory=list)
    
    # Time-specific descriptions
    time_descriptions: Dict[str, str] = Field(default_factory=dict)
    
    def get_description(self, time_of_day: Optional[TimeOfDay] = None) -> str:
        """Get description, optionally based on time of day."""
        if time_of_day and time_of_day.value in self.time_descriptions:
            return self.time_descriptions[time_of_day.value]
        return self.description


# === 世界状态 ===

class WorldState(BaseModel):
    """Current state of the game world."""
    current_location_id: str
    game_time: GameTime = Field(default_factory=GameTime)
    weather: Weather = Weather.SUNNY
    atmosphere: str = "peaceful"
    
    # Active world effects
    active_effects: List[str] = Field(default_factory=list)
    
    # Recent events for context
    recent_event_ids: List[str] = Field(default_factory=list)


class EnvironmentalFactors(BaseModel):
    """Environmental conditions affecting gameplay."""
    weather: Weather = Weather.CLEAR
    lighting: str = "normal"
    temperature: int = 20
    humidity: int = 60
    noise_level: str = "medium"
    visibility: int = 100
    danger_level: float = Field(default=0.0, ge=0.0, le=1.0)


# === 世界事件 ===

class WorldEventType(str, Enum):
    AMBIENT = "ambient"          # Background flavor
    ENCOUNTER = "encounter"      # Meeting someone/something
    DISCOVERY = "discovery"      # Finding something new
    WEATHER_CHANGE = "weather"   # Weather shifts
    TIME_TRIGGERED = "time"      # Time-based event
    STORY = "story"              # Main story progression
    RANDOM = "random"            # Random occurrence


class WorldEvent(BaseModel):
    """A world event that can be triggered."""
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    event_type: WorldEventType = WorldEventType.AMBIENT
    title: str
    description: str
    
    # Trigger conditions
    trigger_location_id: Optional[str] = None
    trigger_time_of_day: Optional[TimeOfDay] = None
    trigger_weather: Optional[Weather] = None
    trigger_probability: float = Field(default=1.0, ge=0.0, le=1.0)
    
    # Effects
    effects: Dict[str, Any] = Field(default_factory=dict)
    involved_character_ids: List[str] = Field(default_factory=list)
    
    # Status
    is_triggered: bool = False
    triggered_at: Optional[datetime] = None
    is_repeatable: bool = False
    
    def check_trigger(
        self,
        location_id: str,
        time_of_day: TimeOfDay,
        weather: Weather,
        *,
        random_value: Optional[float] = None,
        random_func: Optional[Callable[[], float]] = None,
    ) -> bool:
        """Check if event should trigger based on conditions."""
        if self.is_triggered and not self.is_repeatable:
            return False
        
        if self.trigger_location_id and self.trigger_location_id != location_id:
            return False
        
        if self.trigger_time_of_day and self.trigger_time_of_day != time_of_day:
            return False
        
        if self.trigger_weather and self.trigger_weather != weather:
            return False
        
        if random_value is None:
            if random_func is None:
                import random
                random_value = random.random()
            else:
                random_value = random_func()

        return random_value < self.trigger_probability
