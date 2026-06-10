"""
Memory Service for character memory management.
Handles storage, retrieval, and decay of character memories.
"""
import re
from typing import List, Optional, Dict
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
        """Get memories relevant to a given context using weighted lexical retrieval."""
        candidates = self.get_recent_memories(character_id, session_id, limit=max(limit * 4, 20))
        if not candidates:
            return []

        context_tokens = self._tokenize(context)
        scored = [
            (memory, self._score_memory_relevance(memory, context_tokens))
            for memory in candidates
        ]
        scored.sort(key=lambda item: item[1], reverse=True)

        results = [memory for memory, score in scored if score > 0][:limit]
        if results:
            return results

        return candidates[:limit]
    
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
        limit: int = 5,
        context: Optional[str] = None,
    ) -> str:
        """Format the most useful memories as text for an LLM prompt."""
        if context and context.strip():
            memories = self.get_relevant_memories(character_id, session_id, context, limit)
        else:
            memories = self.get_recent_memories(character_id, session_id, limit)
        if not memories:
            return "No significant memories."

        lines = []
        for m in memories:
            markers = [
                f"type={m.memory_type}",
                f"importance={m.importance:.2f}",
                f"strength={m.current_strength:.2f}",
            ]
            if m.tags:
                markers.append(f"tags={', '.join(m.tags[:3])}")
            lines.append(f"- [{' | '.join(markers)}] {m.content}")

        return "\n".join(lines)

    def build_memory_context(
        self,
        character_id: str,
        session_id: str,
        current_input: str,
        limit: int = 5,
    ) -> str:
        """Build a compact RAG-style memory context mixing relevant and recent recall."""
        relevant = self.get_relevant_memories(character_id, session_id, current_input, limit=limit)
        recent = self.get_recent_memories(character_id, session_id, limit=max(2, limit // 2))

        ordered: List[CharacterMemory] = []
        seen = set()
        for memory in relevant + recent:
            if memory.id in seen:
                continue
            ordered.append(memory)
            seen.add(memory.id)
            if len(ordered) >= limit:
                break

        if not ordered:
            return "No significant memories."

        summary_lines = [
            "Relevant recalled memories:",
            self.format_memories_for_prompt(
                character_id,
                session_id,
                limit=limit,
                context=current_input,
            ),
        ]

        emotional_memories = [m for m in ordered if m.emotional_intensity >= 0.7]
        if emotional_memories:
            summary_lines.append(
                "Emotional anchors: "
                + " ; ".join(memory.content for memory in emotional_memories[:2])
            )

        return "\n".join(summary_lines)
    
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

    def _tokenize(self, text: str) -> List[str]:
        tokens = re.findall(r"\w+", text.lower())
        return [token for token in tokens if len(token) >= 2]

    def _score_memory_relevance(
        self,
        memory: CharacterMemory,
        context_tokens: List[str],
    ) -> float:
        if not context_tokens:
            return (
                memory.importance * 0.4
                + memory.current_strength * 0.4
                + memory.emotional_intensity * 0.2
            )

        token_set = set(context_tokens)
        content_tokens = set(self._tokenize(memory.content))
        tag_tokens = set(self._tokenize(" ".join(memory.tags)))
        related_tokens = set(self._tokenize(" ".join(memory.related_character_ids)))
        overlap = len(token_set & content_tokens)
        tag_overlap = len(token_set & tag_tokens)
        related_overlap = len(token_set & related_tokens)

        lexical_score = float(overlap * 3 + tag_overlap * 2 + related_overlap * 2)
        weighted_memory_score = (
            memory.importance * 1.5
            + memory.current_strength * 1.2
            + memory.emotional_intensity
        )
        return lexical_score + weighted_memory_score
