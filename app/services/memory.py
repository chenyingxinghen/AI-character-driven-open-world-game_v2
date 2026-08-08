"""
Memory Service for character memory management.
Handles storage, retrieval, and decay of character memories.
"""
from dataclasses import dataclass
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


@dataclass(frozen=True)
class MemoryPromptPolicy:
    no_memories_text: str = "No significant memories."
    no_relationships_text: str = "No established relationships."
    memory_context_header: str = "Relevant recalled memories:"
    emotional_anchors_header: str = "Emotional anchors:"
    emotional_anchor_threshold: float = 0.7
    relevance_candidate_multiplier: int = 4
    min_relevance_candidates: int = 20
    recent_context_minimum: int = 2
    no_context_importance_weight: float = 0.4
    no_context_strength_weight: float = 0.4
    no_context_emotional_weight: float = 0.2
    content_overlap_weight: float = 3.0
    tag_overlap_weight: float = 2.0
    related_character_overlap_weight: float = 2.0
    importance_weight: float = 1.5
    strength_weight: float = 1.2
    emotional_intensity_weight: float = 1.0

    def candidate_limit(self, requested_limit: int) -> int:
        return max(requested_limit * self.relevance_candidate_multiplier, self.min_relevance_candidates)

    def recent_limit(self, requested_limit: int) -> int:
        return max(self.recent_context_minimum, requested_limit // 2)


@dataclass(frozen=True)
class MemoryRuntimePolicy:
    default_memory_type: str = MemoryType.EPISODIC
    default_importance: float = 0.5
    default_emotional_intensity: float = 0.3
    memories_about_fallback_limit: int = 50
    memory_decay_scan_limit: int = 1000
    default_relationship_intensity: float = 0.1


class MemoryService:
    """Service for managing character memories."""

    def __init__(
        self,
        db: Optional[DatabaseService] = None,
        prompt_policy: Optional[MemoryPromptPolicy] = None,
        runtime_policy: Optional[MemoryRuntimePolicy] = None,
    ):
        self.db = db or DatabaseService.get_instance()
        self.prompt_policy = prompt_policy or MemoryPromptPolicy()
        self.runtime_policy = runtime_policy or MemoryRuntimePolicy()

    def store_memory(
        self,
        character_id: str,
        session_id: str,
        content: str,
        memory_type: Optional[str] = None,
        importance: Optional[float] = None,
        emotional_intensity: Optional[float] = None,
        related_character_ids: Optional[List[str]] = None,
        location_id: Optional[str] = None,
        tags: Optional[List[str]] = None
    ) -> CharacterMemory:
        """Store a new memory for a character."""
        db_memory = self.db.save_memory(
            character_id=character_id,
            session_id=session_id,
            content=content,
            memory_type=memory_type or self.runtime_policy.default_memory_type,
            importance=(
                importance
                if importance is not None
                else self.runtime_policy.default_importance
            ),
            emotional_intensity=(
                emotional_intensity
                if emotional_intensity is not None
                else self.runtime_policy.default_emotional_intensity
            ),
            related_character_ids=related_character_ids,
            location_id=location_id,
            tags=tags
        )
        
        # Convert to domain model
        return CharacterMemory(**db_memory.model_dump())
    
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
        
        memories = [CharacterMemory(**m.model_dump()) for m in db_memories]
        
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
        candidates = self.get_recent_memories(
            character_id,
            session_id,
            limit=self.prompt_policy.candidate_limit(limit),
        )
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
        if hasattr(self.db, "get_character_memories_about"):
            db_memories = self.db.get_character_memories_about(
                character_id=character_id,
                target_character_id=target_character_id,
                session_id=session_id,
                limit=self.runtime_policy.memories_about_fallback_limit,
            )
            return [CharacterMemory(**memory.model_dump()) for memory in db_memories]

        memories = self.get_recent_memories(
            character_id,
            session_id,
            limit=self.runtime_policy.memories_about_fallback_limit,
        )
        return [
            m for m in memories
            if target_character_id in m.related_character_ids
        ]

    def apply_memory_decay(self, character_id: str, session_id: str) -> int:
        """Apply one deterministic decay step to all known memories for a character."""
        memories = self.get_recent_memories(
            character_id,
            session_id,
            limit=self.runtime_policy.memory_decay_scan_limit,
        )
        updated = 0
        for memory in memories:
            before = memory.current_strength
            memory.apply_decay()
            if memory.current_strength == before:
                continue
            if hasattr(self.db, "update_memory_strength") and self.db.update_memory_strength(
                memory.id,
                memory.current_strength,
            ):
                updated += 1
        return updated
    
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
            return CharacterRelationship(**rel_db.model_dump())
        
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
        intensity: Optional[float] = None,
        experience: Optional[str] = None
    ) -> CharacterRelationship:
        """Update relationship after an interaction."""
        # Use get_or_create to fetch current state
        rel = self.get_or_create_relationship(
            source_character_id, 
            target_character_id,
            session_id
        )
            
        resolved_intensity = (
            intensity
            if intensity is not None
            else self.runtime_policy.default_relationship_intensity
        )
        rel.update_from_interaction(positive, resolved_intensity)
        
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
            result[r.target_character_id] = CharacterRelationship(**r.model_dump())
            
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
            return self.prompt_policy.no_memories_text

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
        recent = self.get_recent_memories(
            character_id,
            session_id,
            limit=self.prompt_policy.recent_limit(limit),
        )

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
            return self.prompt_policy.no_memories_text

        summary_lines = [
            self.prompt_policy.memory_context_header,
            self.format_memories_for_prompt(
                character_id,
                session_id,
                limit=limit,
                context=current_input,
            ),
        ]

        emotional_memories = [
            memory
            for memory in ordered
            if memory.emotional_intensity >= self.prompt_policy.emotional_anchor_threshold
        ]
        if emotional_memories:
            summary_lines.append(
                f"{self.prompt_policy.emotional_anchors_header} "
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
            return self.prompt_policy.no_relationships_text
        
        lines = []
        for target_id, rel in relationships.items():
            lines.append(
                f"- {target_id}: {rel.relationship_type} "
                f"(trust: {rel.trust:.1f}, affection: {rel.affection:.1f})"
            )
        
        return "\n".join(lines)

    def _tokenize(self, text: str) -> List[str]:
        lowered = text.lower()
        latin_tokens = re.findall(r"[a-z0-9_]+", lowered)
        cjk_spans = re.findall(r"[\u4e00-\u9fff]+", lowered)
        cjk_chars = [char for span in cjk_spans for char in span]
        cjk_bigrams = [
            span[index : index + 2]
            for span in cjk_spans
            for index in range(max(0, len(span) - 1))
        ]
        tokens = [
            token for token in latin_tokens if len(token) >= 2
        ]
        tokens.extend(span for span in cjk_spans if len(span) >= 2)
        tokens.extend(cjk_bigrams)
        tokens.extend(cjk_chars)
        return tokens

    def _score_memory_relevance(
        self,
        memory: CharacterMemory,
        context_tokens: List[str],
    ) -> float:
        if not context_tokens:
            return (
                memory.importance * self.prompt_policy.no_context_importance_weight
                + memory.current_strength * self.prompt_policy.no_context_strength_weight
                + memory.emotional_intensity * self.prompt_policy.no_context_emotional_weight
            )

        token_set = set(context_tokens)
        content_tokens = set(self._tokenize(memory.content))
        tag_tokens = set(self._tokenize(" ".join(memory.tags)))
        related_tokens = set(self._tokenize(" ".join(memory.related_character_ids)))
        overlap = len(token_set & content_tokens)
        tag_overlap = len(token_set & tag_tokens)
        related_overlap = len(token_set & related_tokens)

        lexical_score = float(
            overlap * self.prompt_policy.content_overlap_weight
            + tag_overlap * self.prompt_policy.tag_overlap_weight
            + related_overlap * self.prompt_policy.related_character_overlap_weight
        )
        weighted_memory_score = (
            memory.importance * self.prompt_policy.importance_weight
            + memory.current_strength * self.prompt_policy.strength_weight
            + memory.emotional_intensity * self.prompt_policy.emotional_intensity_weight
        )
        return lexical_score + weighted_memory_score
