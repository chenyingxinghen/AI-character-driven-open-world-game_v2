from typing import Optional, List, Dict
from datetime import datetime
from sqlmodel import SQLModel, Field, JSON, Column
import uuid


# === Session Management ===

class GameSession(SQLModel, table=True):
    """Persisted game session."""
    id: str = Field(default_factory=lambda: str(uuid.uuid4()), primary_key=True)
    player_id: str = Field(index=True)
    session_name: str
    created_at: datetime = Field(default_factory=datetime.utcnow)
    last_activity: datetime = Field(default_factory=datetime.utcnow)
    is_active: bool = True
    current_location_id: Optional[str] = None
    game_mode: str = "free"  # free, guided
    session_metadata: Dict = Field(default_factory=dict, sa_column=Column(JSON))


# === Location ===

class LocationDB(SQLModel, table=True):
    """Persisted location."""
    __tablename__ = "location"
    
    id: str = Field(default_factory=lambda: str(uuid.uuid4()), primary_key=True)
    session_id: str = Field(index=True)
    name: str
    description: str
    region: str = "unknown"
    atmosphere: Optional[str] = None
    connections: List[str] = Field(default_factory=list, sa_column=Column(JSON))
    location_metadata: Dict = Field(default_factory=dict, sa_column=Column(JSON))


# === Character ===

class CharacterDB(SQLModel, table=True):
    """Persisted character base data."""
    __tablename__ = "character"
    
    id: str = Field(default_factory=lambda: str(uuid.uuid4()), primary_key=True)
    session_id: str = Field(index=True)
    name: str
    archetype_id: str = "wise_elder"
    description: str
    background: Optional[str] = None
    current_location_id: Optional[str] = Field(default=None)
    is_player: bool = False
    created_at: datetime = Field(default_factory=datetime.utcnow)
    char_metadata: Dict = Field(default_factory=dict, sa_column=Column(JSON))


class CharacterStateDB(SQLModel, table=True):
    """Persisted character emotional/runtime state."""
    __tablename__ = "character_state"
    
    id: str = Field(default_factory=lambda: str(uuid.uuid4()), primary_key=True)
    character_id: str = Field(index=True)
    session_id: str = Field(index=True)
    
    # Emotional state
    happiness: float = 0.5
    sadness: float = 0.0
    anger: float = 0.0
    fear: float = 0.0
    surprise: float = 0.0
    disgust: float = 0.0
    trust: float = 0.5
    anticipation: float = 0.3
    overall_mood: float = 0.5
    emotional_stability: float = 0.7
    
    # Goals and state
    current_goals: List[str] = Field(default_factory=list, sa_column=Column(JSON))
    last_action: Optional[str] = None
    last_spoken: Optional[str] = None
    
    updated_at: datetime = Field(default_factory=datetime.utcnow)


# === Memory ===

class CharacterMemoryDB(SQLModel, table=True):
    """Persisted character memory."""
    __tablename__ = "character_memory"
    
    id: str = Field(default_factory=lambda: str(uuid.uuid4()), primary_key=True)
    character_id: str = Field(index=True)
    session_id: str = Field(index=True)
    
    content: str
    memory_type: str = "episodic"  # episodic, semantic, emotional, relationship
    
    importance: float = 0.5
    emotional_intensity: float = 0.3
    decay_rate: float = 0.01
    current_strength: float = 1.0
    retrieval_count: int = 0
    
    related_character_ids: List[str] = Field(default_factory=list, sa_column=Column(JSON))
    location_id: Optional[str] = None
    tags: List[str] = Field(default_factory=list, sa_column=Column(JSON))
    
    created_at: datetime = Field(default_factory=datetime.utcnow)
    last_accessed: datetime = Field(default_factory=datetime.utcnow)


# === Relationship ===

class CharacterRelationshipDB(SQLModel, table=True):
    """Persisted relationship between characters."""
    __tablename__ = "character_relationship"
    
    id: str = Field(default_factory=lambda: str(uuid.uuid4()), primary_key=True)
    source_character_id: str = Field(index=True)
    target_character_id: str = Field(index=True)
    session_id: str = Field(index=True)
    
    trust: float = 0.5
    familiarity: float = 0.0
    affection: float = 0.5
    respect: float = 0.5
    
    interaction_count: int = 0
    last_interaction: Optional[datetime] = None
    relationship_type: str = "acquaintance"
    
    shared_experiences: List[str] = Field(default_factory=list, sa_column=Column(JSON))
    
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)


# === Story Events ===

class StoryEventDB(SQLModel, table=True):
    """Persisted story event for history tracking."""
    __tablename__ = "story_event"
    
    id: str = Field(default_factory=lambda: str(uuid.uuid4()), primary_key=True)
    session_id: str = Field(index=True)
    
    event_type: str  # player_action, npc_action, world_event, director_intervention
    description: str
    location_id: Optional[str] = None
    
    involved_character_ids: List[str] = Field(default_factory=list, sa_column=Column(JSON))
    impact_level: int = 1  # 1-10
    
    story_data: Dict = Field(default_factory=dict, sa_column=Column(JSON))
    
    created_at: datetime = Field(default_factory=datetime.utcnow)


class DirectorInterventionDB(SQLModel, table=True):
    """Persisted director intervention."""
    __tablename__ = "director_intervention"
    
    id: str = Field(default_factory=lambda: str(uuid.uuid4()), primary_key=True)
    session_id: str = Field(index=True)
    
    intervention_type: str
    content: str
    effectiveness: float = 0.5
    reason: Optional[str] = None
    
    created_at: datetime = Field(default_factory=datetime.utcnow)


class StoryBeatDB(SQLModel, table=True):
    """Persisted story beat/plot point."""
    __tablename__ = "story_beat"
    
    id: str = Field(default_factory=lambda: str(uuid.uuid4()), primary_key=True)
    session_id: str = Field(index=True)
    
    title: str
    description: str
    beat_type: str = "minor"  # minor, major, climax, resolution
    
    is_completed: bool = False
    triggered_at: Optional[datetime] = None
    completion_conditions: List[str] = Field(default_factory=list, sa_column=Column(JSON))
    
    created_at: datetime = Field(default_factory=datetime.utcnow)


class WorldLoreDB(SQLModel, table=True):
    """Persisted world lore entry."""
    __tablename__ = "world_lore"
    
    id: str = Field(default_factory=lambda: str(uuid.uuid4()), primary_key=True)
    session_id: str = Field(index=True)
    
    lore_type: str  # main_story, history, legend, culture, geography
    title: str
    content: str
    inspiration: Optional[str] = None
    generation_seed: str
    
    lore_metadata: Dict = Field(default_factory=dict, sa_column=Column(JSON))
    
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)



# === Session Summary / 会话总结 ===

class SessionSummaryDB(SQLModel, table=True):
    """Session-level summary for recap generation."""
    __tablename__ = "session_summary"
    
    id: str = Field(default_factory=lambda: str(uuid.uuid4()), primary_key=True)
    session_id: str = Field(index=True, unique=True)
    
    # 统计信息
    total_events: int = 0
    total_interactions: int = 0
    unique_characters_involved: List[str] = Field(default_factory=list, sa_column=Column(JSON))
    locations_visited: List[str] = Field(default_factory=list, sa_column=Column(JSON))
    
    # 摘要文本
    narrative_summary: str = ""  # 叙事摘要
    emotional_arc: str = ""      # 情感弧线
    key_themes: List[str] = Field(default_factory=list, sa_column=Column(JSON))
    
    # 时间戳
    first_event_time: Optional[datetime] = None
    last_event_time: Optional[datetime] = None
    
    summary_metadata: Dict = Field(default_factory=dict, sa_column=Column(JSON))
    
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)


# === Recap / 前情提要 ===

class SessionRecapDB(SQLModel, table=True):
    """Persisted session recap/前情提要."""
    __tablename__ = "session_recap"
    
    id: str = Field(default_factory=lambda: str(uuid.uuid4()), primary_key=True)
    session_id: str = Field(index=True)
    
    # Recap内容
    title: str  # 标题
    summary: str  # 简要概述
    key_events: List[str] = Field(default_factory=list, sa_column=Column(JSON))  # 关键事件列表
    character_developments: List[Dict] = Field(default_factory=list, sa_column=Column(JSON))  # 角色发展
    
    # 时间范围
    start_time: datetime
    end_time: datetime
    
    # 元数据
    recap_metadata: Dict = Field(default_factory=dict, sa_column=Column(JSON))  # 包含重要度、触发条件等
    
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)

