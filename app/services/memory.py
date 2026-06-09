"""
Memory Service for character memory management.
Handles storage, retrieval, and decay of character memories.
"""
from typing import List, Optional, Dict
from datetime import datetime, timedelta
from loguru import logger

from app.models.character import (
    CharacterMemory, 
    MemoryType,
    CharacterRelationship,
    EmotionalState
)
from app.services.database import DatabaseService


class MemoryService:
    """Service for managing character memories."""
    
    def __init__(self):
        self.db = DatabaseService.get_instance()
    
    def store_memory(
        self, 
        character_id: str, 
        session_id: str,
        content: str,
        memory_type: str = MemoryType.EPISODIC,
        importance: float = 0.5,
        emotional_intensity: float = 0.3,
        related_character_ids: Optional[List[str]] = None,
        location_id: Optional[str] = None,
        tags: Optional[List[str]] = None
    ) -> CharacterMemory:
        """Store a new memory for a character."""
        db_memory = self.db.save_memory(
            character_id=character_id,
            session_id=session_id,
            content=content,
            memory_type=memory_type,
            importance=importance,
            emotional_intensity=emotional_intensity,
            related_character_ids=related_character_ids,
            location_id=location_id,
            tags=tags
        )
        
        # Convert to domain model
        return CharacterMemory(**db_memory.dict())
    
    def get_recent_memories(
        self, 
        character_id: str, 
        session_id: str,
        limit: int = 10,
        memory_type: Optional[str] = None
    ) -> List[CharacterMemory]:
        """Retrieve recent memories for a character."""
        # Note: Added session_id parameter
        db_memories = self.db.get_character_memories(
            character_id=character_id,
            session_id=session_id,
            limit=limit
        )
        
        memories = [CharacterMemory(**m.dict()) for m in db_memories]
        
        if memory_type:
            memories = [m for m in memories if m.memory_type == memory_type]
        
        return memories
    
    def get_relevant_memories(
        self,
        character_id: str,
        session_id: str,
        context: str,
        limit: int = 5
    ) -> List[CharacterMemory]:
        """Get memories relevant to a given context (simple keyword matching for now)."""
        # Fetch more candidates from DB to filter in memory
        candidates = self.get_recent_memories(character_id, session_id, limit=20)
        
        # Simple relevance scoring based on keyword overlap
        context_words = set(context.lower().split())
        
        def relevance_score(memory: CharacterMemory) -> float:
            memory_words = set(memory.content.lower().split())
            overlap = len(context_words & memory_words)
            return overlap * memory.importance * memory.current_strength
        
        scored = [(m, relevance_score(m)) for m in candidates]
        scored.sort(key=lambda x: x[1], reverse=True)
        
        # Reinforce retrieved memories (mock simulation for now, as DB updates would be expensive per read)
        result = []
        for memory, score in scored[:limit]:
            result.append(memory)
        
        return result
    
    def get_memories_about(
        self,
        character_id: str,
        target_character_id: str,
        session_id: str
    ) -> List[CharacterMemory]:
        """Get all memories involving a specific character."""
        # This is inefficient without a specific DB intent, but functional for now
        memories = self.get_recent_memories(character_id, session_id, limit=50)
        return [
            m for m in memories 
            if target_character_id in m.related_character_ids
        ]
    
    def apply_memory_decay(self, character_id: str, session_id: str) -> None:
        """Apply decay to all memories of a character."""
        # For now, this is a placeholder as bulk updates need DB support
        # In a real system, we'd run a background job or SQL update
        pass
    
    # === Relationship Management ===
    
    def get_or_create_relationship(
        self,
        source_character_id: str,
        target_character_id: str,
        session_id: str
    ) -> CharacterRelationship:
        """Get existing relationship or create a new one."""
        # Use new DB method
        rel_db = self.db.get_relationship(
            source_character_id=source_character_id,
            target_character_id=target_character_id,
            session_id=session_id
        )
        
        if rel_db:
            return CharacterRelationship(**rel_db.dict())
        
        return CharacterRelationship(
            source_character_id=source_character_id,
            target_character_id=target_character_id,
            session_id=session_id
        )
    
    def update_relationship(
        self,
        source_character_id: str,
        target_character_id: str,
        session_id: str,
        positive: bool,
        intensity: float = 0.1,
        experience: Optional[str] = None
    ) -> CharacterRelationship:
        """Update relationship after an interaction."""
        # Use get_or_create to fetch current state
        rel = self.get_or_create_relationship(
            source_character_id, 
            target_character_id,
            session_id
        )
            
        rel.update_from_interaction(positive, intensity)
        
        if experience:
            rel.shared_experiences.append(experience)
            
        # Save back to DB
        self.db.save_relationship(
            source_character_id=rel.source_character_id,
            target_character_id=rel.target_character_id,
            session_id=rel.session_id,
            trust=rel.trust,
            familiarity=rel.familiarity,
            affection=rel.affection,
            respect=rel.respect,
            relationship_type=rel.relationship_type,
            interaction_count=rel.interaction_count,
            shared_experiences=rel.shared_experiences
        )
        
        return rel
    
    def get_all_relationships(
        self, 
        character_id: str,
        session_id: str
    ) -> Dict[str, CharacterRelationship]:
        """Get all relationships for a character."""
        db_rels = self.db.get_character_relationships(character_id, session_id)
        
        result = {}
        for r in db_rels:
            # Key is target_character_id
            result[r.target_character_id] = CharacterRelationship(**r.dict())
            
        return result
    
    def format_memories_for_prompt(
        self,
        character_id: str,
        session_id: str,
        limit: int = 5
    ) -> str:
        """Format recent memories as text for LLM prompt."""
        memories = self.get_recent_memories(character_id, session_id, limit)
        if not memories:
            return "No significant memories."
        
        lines = []
        for m in memories:
            lines.append(f"- [{m.memory_type}] {m.content}")
        
        return "\\n".join(lines)
    
    def format_relationships_for_prompt(
        self,
        character_id: str,
        session_id: str
    ) -> str:
        """Format relationships as text for LLM prompt."""
        relationships = self.get_all_relationships(character_id, session_id)
        if not relationships:
            return "No established relationships."
        
        lines = []
        for target_id, rel in relationships.items():
            lines.append(
                f"- {target_id}: {rel.relationship_type} "
                f"(trust: {rel.trust:.1f}, affection: {rel.affection:.1f})"
            )
        
        return "\n".join(lines)
