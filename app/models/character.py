from typing import List, Optional, Dict, Any
from pydantic import BaseModel, Field
from datetime import datetime, timezone
import uuid


def utc_now() -> datetime:
    return datetime.now(timezone.utc)

class CharacterTraits(BaseModel):
    friendly: float = 0.5
    helpful: float = 0.5
    honest: float = 0.5
    brave: float = 0.5

class CharacterPersonality(BaseModel):
    traits: CharacterTraits = Field(default_factory=CharacterTraits)
    values: Dict[str, float] = Field(default_factory=dict)
    goals: List[str] = Field(default_factory=list)
    fears: List[str] = Field(default_factory=list)
    motivations: List[str] = Field(default_factory=list)

class Character(BaseModel):
    id: str
    name: str
    description: str
    personality: CharacterPersonality = Field(default_factory=CharacterPersonality)
    background: str = ""
    current_location_id: Optional[str] = None
    char_metadata: Dict[str, Any] = Field(default_factory=dict)
    
class CharacterArchetype(BaseModel):
    id: str
    name: str
    description: str
    common_traits: List[str]
    occupations: List[str]
    motivations: List[str]
    speech_patterns: Dict[str, Any]
    background_templates: List[str] = Field(default_factory=list)
    secret_types: List[str] = Field(default_factory=list)
    relationship_tendencies: List[str] = Field(default_factory=list)


# === Emotional System (ported from V1) ===

class EmotionalState(BaseModel):
    """Character's emotional state - affects responses and behavior decisions."""
    happiness: float = Field(default=0.5, ge=0.0, le=1.0)
    sadness: float = Field(default=0.0, ge=0.0, le=1.0)
    anger: float = Field(default=0.0, ge=0.0, le=1.0)
    fear: float = Field(default=0.0, ge=0.0, le=1.0)
    surprise: float = Field(default=0.0, ge=0.0, le=1.0)
    disgust: float = Field(default=0.0, ge=0.0, le=1.0)
    trust: float = Field(default=0.5, ge=0.0, le=1.0)
    anticipation: float = Field(default=0.3, ge=0.0, le=1.0)
    
    # Composite states
    overall_mood: float = Field(default=0.5, ge=0.0, le=1.0)  # Positive = 1, Negative = 0
    emotional_stability: float = Field(default=0.7, ge=0.0, le=1.0)
    
    def get_dominant_emotion(self) -> str:
        """Returns the currently dominant emotion."""
        emotions = {
            "happiness": self.happiness,
            "sadness": self.sadness,
            "anger": self.anger,
            "fear": self.fear,
            "surprise": self.surprise,
            "disgust": self.disgust,
            "trust": self.trust,
            "anticipation": self.anticipation
        }
        return max(emotions, key=emotions.get)
    
    def apply_decay(self, rate: float = 0.1) -> "EmotionalState":
        """Emotions decay toward baseline over time."""
        def decay_toward(value: float, baseline: float) -> float:
            diff = baseline - value
            return value + diff * rate
        
        return EmotionalState(
            happiness=decay_toward(self.happiness, 0.5),
            sadness=decay_toward(self.sadness, 0.0),
            anger=decay_toward(self.anger, 0.0),
            fear=decay_toward(self.fear, 0.0),
            surprise=decay_toward(self.surprise, 0.0),
            disgust=decay_toward(self.disgust, 0.0),
            trust=decay_toward(self.trust, 0.5),
            anticipation=decay_toward(self.anticipation, 0.3),
            overall_mood=decay_toward(self.overall_mood, 0.5),
            emotional_stability=self.emotional_stability
        )


# === Memory System (ported from V1) ===

class MemoryType(str):
    """角色可以拥有的记忆类型。"""
    EPISODIC = "episodic"       # 特定事件
    SEMANTIC = "semantic"       # 一般知识
    EMOTIONAL = "emotional"     # 情感相关的
    RELATIONSHIP = "relationship"  # 关于其他角色的


class CharacterMemory(BaseModel):
    """A single memory unit for a character."""
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    character_id: str
    session_id: str
    
    # Memory content
    content: str
    memory_type: str = MemoryType.EPISODIC
    
    # Importance and relevance
    importance: float = Field(default=0.5, ge=0.0, le=1.0)
    emotional_intensity: float = Field(default=0.3, ge=0.0, le=1.0)
    
    # Decay and retrieval
    decay_rate: float = Field(default=0.01, ge=0.0, le=1.0)
    current_strength: float = Field(default=1.0, ge=0.0, le=1.0)
    retrieval_count: int = 0
    
    # Context
    related_character_ids: List[str] = Field(default_factory=list)
    location_id: Optional[str] = None
    tags: List[str] = Field(default_factory=list)
    
    # Timestamps
    created_at: datetime = Field(default_factory=utc_now)
    last_accessed: datetime = Field(default_factory=utc_now)
    
    def apply_decay(self) -> None:
        """Apply memory decay based on time and decay rate."""
        self.current_strength = max(0.0, self.current_strength - self.decay_rate)
    
    def reinforce(self, boost: float = 0.2) -> None:
        """Reinforce memory when recalled."""
        self.current_strength = min(1.0, self.current_strength + boost)
        self.retrieval_count += 1
        self.last_accessed = utc_now()


# === Relationship System (ported from V1) ===

class CharacterRelationship(BaseModel):
    """Tracks relationship between two characters."""
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    source_character_id: str
    target_character_id: str
    session_id: str
    
    # Relationship dimensions
    trust: float = Field(default=0.5, ge=0.0, le=1.0)
    familiarity: float = Field(default=0.0, ge=0.0, le=1.0)
    affection: float = Field(default=0.5, ge=0.0, le=1.0)
    respect: float = Field(default=0.5, ge=0.0, le=1.0)
    
    # Interaction history
    interaction_count: int = 0
    last_interaction: Optional[datetime] = None
    
    # Relationship type
    relationship_type: str = "acquaintance"  # stranger, acquaintance, friend, rival, etc.
    
    # History summary
    shared_experiences: List[str] = Field(default_factory=list)
    
    def update_from_interaction(self, positive: bool, intensity: float = 0.1) -> None:
        """Update relationship based on an interaction."""
        modifier = intensity if positive else -intensity
        self.trust = max(0.0, min(1.0, self.trust + modifier * 0.5))
        self.affection = max(0.0, min(1.0, self.affection + modifier))
        self.familiarity = min(1.0, self.familiarity + 0.05)
        self.interaction_count += 1
        self.last_interaction = utc_now()
        
        # Update relationship type based on metrics
        self._update_relationship_type()
    
    def _update_relationship_type(self) -> None:
        """Determine relationship type based on metrics."""
        if self.familiarity < 0.2:
            self.relationship_type = "stranger"
        elif self.affection > 0.7 and self.trust > 0.6:
            self.relationship_type = "friend"
        elif self.affection < 0.3 and self.trust < 0.4:
            self.relationship_type = "rival"
        else:
            self.relationship_type = "acquaintance"


# === Extended Character with State ===

class CharacterState(BaseModel):
    """Full runtime state of a character including emotions and recent context."""
    character_id: str
    emotional_state: EmotionalState = Field(default_factory=EmotionalState)
    recent_memories: List[CharacterMemory] = Field(default_factory=list)
    active_relationships: Dict[str, CharacterRelationship] = Field(default_factory=dict)
    current_goals: List[str] = Field(default_factory=list)
    last_action: Optional[str] = None
    last_spoken: Optional[str] = None
