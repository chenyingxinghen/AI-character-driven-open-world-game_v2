"""
Recap Service for session summary and recap generation.
Handles automatic recap creation and retrieval.
"""
from dataclasses import dataclass, field
from typing import List, Optional, Dict, Any, Tuple
from datetime import datetime, timedelta, timezone
from loguru import logger

from app.models.schemas import SessionRecapDB, SessionSummaryDB
from app.services.database import DatabaseService
from app.services.text_generation import (
    PydanticAIStructuredGenerationRunner,
    StructuredGenerationRunner,
)
from pydantic import BaseModel
from app.prompts import (
    SESSION_RECAP_SYSTEM_PROMPT,
    SESSION_SUMMARY_SYSTEM_PROMPT,
    get_session_recap_prompt,
    get_session_summary_prompt,
)


class StructuredSummary(BaseModel):
    narrative_summary: str
    emotional_arc: str
    key_themes: List[str]


class StructuredRecap(BaseModel):
    title: str
    summary: str
    character_developments: List[Dict[str, Any]]


@dataclass(frozen=True)
class EmptySummaryFallback:
    narrative_summary: str = "会话刚刚开始，还没有发生重要事件。"
    emotional_arc: str = "平静的开端"
    key_themes: Tuple[str, ...] = ("开始", "探索")


@dataclass(frozen=True)
class EmptyRecapFallback:
    title: str = "会话开始"
    summary: str = "这是您在这个世界的第一次冒险。一切才刚刚开始，充满了无限可能。"
    key_events: Tuple[str, ...] = ("会话创建", "世界初始化完成")
    character_developments: Tuple[Dict[str, Any], ...] = ()


@dataclass(frozen=True)
class StructuredSummaryFallback:
    narrative_summary: str = "冒险正在继续..."
    emotional_arc: str = "平稳的发展"
    key_themes: Tuple[str, ...] = ("探索", "发现")


@dataclass(frozen=True)
class StructuredRecapFallback:
    title: str = "近期进展"
    summary: str = "最近发生了一系列关键事件，推动了故事的发展。"
    character_developments: Tuple[Dict[str, Any], ...] = ()


@dataclass(frozen=True)
class ContextualRecapPlan:
    title: str
    time_range_hours: int


@dataclass(frozen=True)
class RecapFallbackPolicy:
    """Centralized recap defaults, generation limits, and automatic recap title rules."""

    empty_summary: EmptySummaryFallback = field(default_factory=EmptySummaryFallback)
    empty_recap: EmptyRecapFallback = field(default_factory=EmptyRecapFallback)
    structured_summary: StructuredSummaryFallback = field(default_factory=StructuredSummaryFallback)
    structured_recap: StructuredRecapFallback = field(default_factory=StructuredRecapFallback)

    contextual_recent_window_hours: int = 6
    long_session_threshold_hours: int = 24
    long_session_title: str = "长期冒险回顾"
    long_session_time_range_hours: int = 24
    active_recent_event_threshold: int = 3
    active_recent_title: str = "近期重要进展"
    active_recent_time_range_hours: int = 6
    default_contextual_title: str = "最新动态"
    default_contextual_time_range_hours: int = 3
    summary_prompt_event_limit: int = 30
    recap_prompt_event_limit: int = 15
    structured_output_retries: int = 3
    structured_summary_model_type: str = "sub"
    structured_recap_model_type: str = "sub"
    failed_prompt_preview_chars: int = 200
    recap_prompt_preview_chars: int = 100
    prompt_preview_suffix: str = "..."
    key_event_impact_threshold: int = 6
    max_key_events: int = 5
    contextual_event_history_limit: int = 100

    def build_empty_summary(self) -> StructuredSummary:
        return StructuredSummary(
            narrative_summary=self.empty_summary.narrative_summary,
            emotional_arc=self.empty_summary.emotional_arc,
            key_themes=list(self.empty_summary.key_themes),
        )

    def build_empty_recap(self, title_provided: Optional[str] = None) -> EmptyRecapFallback:
        if not title_provided:
            return self.empty_recap
        return EmptyRecapFallback(
            title=title_provided,
            summary=self.empty_recap.summary,
            key_events=self.empty_recap.key_events,
            character_developments=self.empty_recap.character_developments,
        )

    def build_structured_summary_fallback(self) -> StructuredSummary:
        return StructuredSummary(
            narrative_summary=self.structured_summary.narrative_summary,
            emotional_arc=self.structured_summary.emotional_arc,
            key_themes=list(self.structured_summary.key_themes),
        )

    def build_structured_recap_fallback(self, title_provided: Optional[str] = None) -> StructuredRecap:
        return StructuredRecap(
            title=title_provided or self.structured_recap.title,
            summary=self.structured_recap.summary,
            character_developments=list(self.structured_recap.character_developments),
        )

    def contextual_recap_plan(self, total_duration_hours: float, recent_event_count: int) -> ContextualRecapPlan:
        if total_duration_hours > self.long_session_threshold_hours:
            return ContextualRecapPlan(self.long_session_title, self.long_session_time_range_hours)
        if recent_event_count >= self.active_recent_event_threshold:
            return ContextualRecapPlan(self.active_recent_title, self.active_recent_time_range_hours)
        return ContextualRecapPlan(self.default_contextual_title, self.default_contextual_time_range_hours)

    def prompt_preview(self, prompt: str, limit: int) -> str:
        if limit <= 0:
            return self.prompt_preview_suffix
        return prompt[:limit] + self.prompt_preview_suffix


class RecapService:
    """Service for managing session recaps and summaries."""

    def __init__(
        self,
        db: Optional[DatabaseService] = None,
        fallback_policy: Optional[RecapFallbackPolicy] = None,
        structured_generator: Optional[StructuredGenerationRunner] = None,
    ):
        self.db = db or DatabaseService.get_instance()
        self.fallback_policy = fallback_policy or RecapFallbackPolicy()
        self.structured_generator = structured_generator or PydanticAIStructuredGenerationRunner()

    async def generate_session_summary(
        self,
        session_id: str
    ) -> SessionSummaryDB:
        """Generate a comprehensive session summary from events."""
        logger.info(f"Generating session summary for {session_id}")

        # Get all events for this session
        events = self.db.get_session_events(session_id)

        if not events:
            logger.info(f"No events found for session {session_id}, creating empty summary")
            # 创建基础的空概览
            summary_record = self.db.get_session_summary(session_id)
            if not summary_record:
                empty_summary = self.fallback_policy.build_empty_summary()
                summary_record = self.db.create_session_summary(
                    session_id=session_id,
                    total_events=0,
                    total_interactions=0,
                    unique_characters_involved=[],
                    locations_visited=[],
                    narrative_summary=empty_summary.narrative_summary,
                    emotional_arc=empty_summary.emotional_arc,
                    key_themes=empty_summary.key_themes
                )
            return summary_record

        # Extract statistics
        unique_characters = set()
        locations = set()
        total_interactions = 0
        first_event_time = None
        last_event_time = None

        for event in events:
            # Track time range
            if first_event_time is None or event.created_at < first_event_time:
                first_event_time = event.created_at
            if last_event_time is None or event.created_at > last_event_time:
                last_event_time = event.created_at

            # Count interactions
            if event.event_type in ['player_action', 'npc_action', 'dialogue']:
                total_interactions += 1

            # Track characters
            for char_id in event.involved_character_ids:
                unique_characters.add(char_id)

            # Track locations
            if event.location_id:
                locations.add(event.location_id)

        # Generate narrative summary and analysis using a single LLM call
        structured_data = await self._generate_structured_summary_content(events)
        narrative_summary = structured_data.narrative_summary
        emotional_arc = structured_data.emotional_arc
        key_themes = structured_data.key_themes


        # Create or update summary record
        summary_record = self.db.get_session_summary(session_id)

        if summary_record:
            # Update existing
            summary_record.total_events = len(events)
            summary_record.total_interactions = total_interactions
            summary_record.unique_characters_involved = list(unique_characters)
            summary_record.locations_visited = list(locations)
            summary_record.narrative_summary = narrative_summary
            summary_record.emotional_arc = emotional_arc
            summary_record.key_themes = key_themes
            summary_record.first_event_time = first_event_time
            summary_record.last_event_time = last_event_time
            summary_record.updated_at = utc_now()

            updated_summary = self.db.update_session_summary(summary_record)
        else:
            # Create new
            updated_summary = self.db.create_session_summary(
                session_id=session_id,
                total_events=len(events),
                total_interactions=total_interactions,
                unique_characters_involved=list(unique_characters),
                locations_visited=list(locations),
                narrative_summary=narrative_summary,
                emotional_arc=emotional_arc,
                key_themes=key_themes,
                first_event_time=first_event_time,
                last_event_time=last_event_time
            )

        logger.info(f"Generated session summary with {len(events)} events")
        return updated_summary

    async def generate_recap(
        self,
        session_id: str,
        title: str = None,
        time_range_hours: int = 24
    ) -> SessionRecapDB:
        """Generate a recap for a specific time period."""
        logger.info(f"Generating recap for session {session_id}")

        # Get recent events within time range
        cutoff_time = utc_now() - timedelta(hours=time_range_hours)
        recent_events = self.db.get_events_after_time(session_id, cutoff_time)

        if not recent_events:
            logger.info(f"No recent events found for recap in session {session_id}, creating welcome recap")
            # 为新会话创建欢迎性质的前情提要
            empty_recap = self.fallback_policy.build_empty_recap(title)

            recap = self.db.create_session_recap(
                session_id=session_id,
                title=empty_recap.title,
                summary=empty_recap.summary,
                key_events=list(empty_recap.key_events),
                character_developments=list(empty_recap.character_developments),
                start_time=cutoff_time,
                end_time=utc_now()
            )
            return recap

        # Generate recap content using a single LLM call
        structured_recap = await self._generate_structured_recap_content(recent_events, title_provided=title)

        summary_text = structured_recap.summary
        if not title:
            title = structured_recap.title

        key_events_list = await self._extract_key_events(recent_events)
        character_devs = structured_recap.character_developments


        # Create recap record
        recap = self.db.create_session_recap(
            session_id=session_id,
            title=title,
            summary=summary_text,
            key_events=key_events_list,
            character_developments=character_devs,
            start_time=cutoff_time,
            end_time=utc_now()
        )

        logger.info(f"Generated recap '{title}' with {len(recent_events)} events")
        return recap

    async def get_recent_recaps(
        self,
        session_id: str,
        limit: int = 5
    ) -> List[SessionRecapDB]:
        """Get recent recaps for a session."""
        return self.db.get_session_recaps(session_id, limit)

    async def get_latest_recap(
        self,
        session_id: str
    ) -> Optional[SessionRecapDB]:
        """Get the most recent recap for a session."""
        recaps = await self.get_recent_recaps(session_id, limit=1)
        return recaps[0] if recaps else None

    async def should_generate_recap(
        self,
        session_id: str,
        min_events: int = 10,
        min_time_hours: int = 2
    ) -> bool:
        """Determine if a recap should be automatically generated."""
        # Check if enough time has passed
        last_recap = await self.get_latest_recap(session_id)

        if last_recap:
            hours_since_last = (utc_now() - last_recap.end_time).total_seconds() / 3600
            if hours_since_last < min_time_hours:
                return False

        # Check event count
        recent_events = self.db.get_events_after_time(
            session_id,
            utc_now() - timedelta(hours=min_time_hours)
        )

        return len(recent_events) >= min_events

    # === Private Helper Methods ===

    async def _generate_structured_summary_content(self, events: List[Any]) -> StructuredSummary:
        """Generate comprehensive summary content in a single LLM call."""
        event_descriptions = [
            f"- {e.description}"
            for e in events[-self.fallback_policy.summary_prompt_event_limit:]
        ]
        prompt = get_session_summary_prompt(event_descriptions)
        try:
            data = await self.structured_generator.generate(
                prompt,
                output_type=StructuredSummary,
                system_prompt=SESSION_SUMMARY_SYSTEM_PROMPT,
                model_type=self.fallback_policy.structured_summary_model_type,
                output_retries=self.fallback_policy.structured_output_retries,
            )
            if isinstance(data, StructuredSummary):
                return data
            logger.error(f"Unexpected structured summary result format: {type(data)}")
            return self.fallback_policy.build_structured_summary_fallback()
        except Exception as e:
            logger.error(f"Failed to generate structured summary after retries: {e}")
            logger.debug(
                "Prompt that failed: "
                f"{self.fallback_policy.prompt_preview(prompt, self.fallback_policy.failed_prompt_preview_chars)}"
            )
            return self.fallback_policy.build_structured_summary_fallback()

    async def _generate_structured_recap_content(self, events: List[Any], title_provided: Optional[str] = None) -> StructuredRecap:
        """Generate full recap content in a single LLM call."""
        event_texts = [
            f"{e.event_type}: {e.description}"
            for e in events[-self.fallback_policy.recap_prompt_event_limit:]
        ]
        prompt = get_session_recap_prompt(event_texts, title_provided=title_provided)
        try:
            data = await self.structured_generator.generate(
                prompt,
                output_type=StructuredRecap,
                system_prompt=SESSION_RECAP_SYSTEM_PROMPT,
                model_type=self.fallback_policy.structured_recap_model_type,
                output_retries=self.fallback_policy.structured_output_retries,
            )
            logger.debug(
                "Sending recap prompt to LLM: "
                f"{self.fallback_policy.prompt_preview(prompt, self.fallback_policy.recap_prompt_preview_chars)}"
            )
            logger.debug(f"LLM recap result received: {type(data)}")

            if not isinstance(data, StructuredRecap):
                logger.error(f"Unexpected structured recap result format: {type(data)}")
                return self.fallback_policy.build_structured_recap_fallback(title_provided)
            if title_provided:
                data.title = title_provided
            return data
        except Exception as e:
            logger.error(f"Failed to generate structured recap after retries: {e}")
            logger.debug(
                "Prompt that failed: "
                f"{self.fallback_policy.prompt_preview(prompt, self.fallback_policy.failed_prompt_preview_chars)}"
            )
            return self.fallback_policy.build_structured_recap_fallback(title_provided)

    async def _extract_key_events(self, events: List[Any]) -> List[str]:
        """Extract key events for recap."""
        key_events = [
            e
            for e in events
            if e.impact_level >= self.fallback_policy.key_event_impact_threshold
        ]
        if len(key_events) > self.fallback_policy.max_key_events:
            key_events = sorted(
                key_events,
                key=lambda x: x.impact_level,
                reverse=True,
            )[:self.fallback_policy.max_key_events]

        return [e.description for e in key_events]

    async def auto_generate_contextual_recap(
        self,
        session_id: str
    ) -> Optional[SessionRecapDB]:
        """Automatically generate a contextual recap based on session activity."""
        logger.info(f"Auto-generating contextual recap for session {session_id}")

        # Get all events for context analysis
        all_events = self.db.get_session_events(
            session_id,
            limit=self.fallback_policy.contextual_event_history_limit,
        )
        if not all_events:
            return None

        # Determine recap type based on recent activity
        now = utc_now()
        recent_cutoff = now - timedelta(hours=self.fallback_policy.contextual_recent_window_hours)
        recent_events = [e for e in all_events if e.created_at >= recent_cutoff]

        # Analyze session progression
        total_duration_hours = (now - all_events[-1].created_at).total_seconds() / 3600
        plan = self.fallback_policy.contextual_recap_plan(
            total_duration_hours=total_duration_hours,
            recent_event_count=len(recent_events),
        )

        # Generate the recap
        return await self.generate_recap(
            session_id,
            title=plan.title,
            time_range_hours=plan.time_range_hours,
        )


# Singleton instance
_recap_service: Optional[RecapService] = None

def get_recap_service() -> RecapService:
    """Get singleton recap service instance."""
    global _recap_service
    if _recap_service is None:
        _recap_service = RecapService()
    return _recap_service
def utc_now() -> datetime:
    return datetime.now(timezone.utc)
