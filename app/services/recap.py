"""
Recap Service for session summary and recap generation.
Handles automatic recap creation and retrieval.
"""
from typing import List, Optional, Dict, Any
from datetime import datetime, timedelta, timezone
from loguru import logger
import asyncio

from app.models.schemas import SessionRecapDB, SessionSummaryDB, StoryEventDB
from app.services.database import DatabaseService
from app.services.llm import LLMService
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



class RecapService:
    """Service for managing session recaps and summaries."""
    
    def __init__(self):
        self.db = DatabaseService.get_instance()
    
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
                summary_record = self.db.create_session_summary(
                    session_id=session_id,
                    total_events=0,
                    total_interactions=0,
                    unique_characters_involved=[],
                    locations_visited=[],
                    narrative_summary="会话刚刚开始，还没有发生重要事件。",
                    emotional_arc="平静的开端",
                    key_themes=["开始", "探索"]
                )
            return summary_record
            
        # Extract statistics
        unique_characters = set()
        locations = set()
        total_interactions = 0
        key_events = []
        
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
                
            # Collect key events (high impact)
            if event.impact_level >= 7:
                key_events.append({
                    'description': event.description,
                    'type': event.event_type,
                    'timestamp': event.created_at.isoformat()
                })
        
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
            if not title:
                title = "会话开始"
            
            recap = self.db.create_session_recap(
                session_id=session_id,
                title=title,
                summary="这是您在这个世界的第一次冒险。一切才刚刚开始，充满了无限可能。",
                key_events=["会话创建", "世界初始化完成"],
                character_developments=[],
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
        event_descriptions = [f"- {e.description}" for e in events[-30:]]  # Use up to 30 events for better context
        prompt = get_session_summary_prompt(event_descriptions)
        try:
            from pydantic_ai import Agent
            model = LLMService.get_model("sub")
            # 使用sub模型并增加输出验证重试次数，提高容错性
            agent = Agent(
                model,
                output_type=StructuredSummary,
                system_prompt=SESSION_SUMMARY_SYSTEM_PROMPT,
                output_retries=3,
            )
            result = await agent.run(prompt)
            logger.debug(f"LLM result type: {type(result)}")
            if hasattr(result, 'data'):
                return result.data
            elif hasattr(result, 'output'):
                return result.output
            else:
                logger.error(f"Unexpected result format: {dir(result)}")
                # Return fallback data
                return StructuredSummary(
                    narrative_summary="冒险正在继续...",
                    emotional_arc="平稳的发展",
                    key_themes=["探索", "发现"]
                )
        except Exception as e:
            logger.error(f"Failed to generate structured summary after retries: {e}")
            logger.debug(f"Prompt that failed: {prompt[:200]}...")
            # Return fallback data
            return StructuredSummary(
                narrative_summary="冒险正在继续...",
                emotional_arc="平稳的发展",
                key_themes=["探索", "发现"]
            )

    async def _generate_structured_recap_content(self, events: List[Any], title_provided: Optional[str] = None) -> StructuredRecap:
        """Generate full recap content in a single LLM call."""
        event_texts = [f"{e.event_type}: {e.description}" for e in events[-15:]]
        prompt = get_session_recap_prompt(event_texts, title_provided=title_provided)
        try:
            from pydantic_ai import Agent
            model = LLMService.get_model("sub")
            # 使用sub模型并增加输出验证重试次数，提高容错性
            agent = Agent(
                model,
                output_type=StructuredRecap,
                system_prompt=SESSION_RECAP_SYSTEM_PROMPT,
                output_retries=3,
            )
            logger.debug(f"Sending recap prompt to LLM: {prompt[:100]}...")
            result = await agent.run(prompt)
            logger.debug(f"LLM recap result received: {type(result)}")
            
            if hasattr(result, 'data'):
                data = result.data
            elif hasattr(result, 'output'):
                data = result.output
            else:
                logger.error(f"Unexpected recap result format: {dir(result)}")
                return StructuredRecap(
                    title=title_provided or "近期进展",
                    summary="最近发生了一系列关键事件，推动了故事的发展。",
                    character_developments=[]
                )
            if title_provided:
                data.title = title_provided
            return data
        except Exception as e:
            logger.error(f"Failed to generate structured recap after retries: {e}")
            logger.debug(f"Prompt that failed: {prompt[:200]}...")
            return StructuredRecap(
                title=title_provided or "近期进展",
                summary="最近发生了一系列关键事件，推动了故事的发展。",
                character_developments=[]
            )

    async def _extract_key_events(self, events: List[Any]) -> List[str]:
        """Extract key events for recap."""
        # Filter for high-impact events
        key_events = [e for e in events if e.impact_level >= 6]
        if len(key_events) > 5:
            key_events = sorted(key_events, key=lambda x: x.impact_level, reverse=True)[:5]
        
        return [e.description for e in key_events]
    
    async def auto_generate_contextual_recap(
        self,
        session_id: str
    ) -> Optional[SessionRecapDB]:
        """Automatically generate a contextual recap based on session activity."""
        logger.info(f"Auto-generating contextual recap for session {session_id}")
        
        # Get all events for context analysis
        all_events = self.db.get_session_events(session_id, limit=100)
        if not all_events:
            return None
        
        # Determine recap type based on recent activity
        recent_cutoff = utc_now() - timedelta(hours=6)
        recent_events = [e for e in all_events if e.created_at >= recent_cutoff]
        
        # Analyze session progression
        total_duration_hours = (utc_now() - all_events[-1].created_at).total_seconds() / 3600
        
        # Generate appropriate title based on context
        if total_duration_hours > 24:
            title = "长期冒险回顾"
            time_range = 24
        elif len(recent_events) >= 3:
            title = "近期重要进展"
            time_range = 6
        else:
            title = "最新动态"
            time_range = 3
        
        # Generate the recap
        return await self.generate_recap(session_id, title=title, time_range_hours=time_range)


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
