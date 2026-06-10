"""
Director Service for story guidance and intervention.
Evaluates game state and provides narrative guidance to maintain story coherence.
"""
from typing import Optional, List, Dict, Any
from datetime import datetime
from pydantic import BaseModel, Field
from loguru import logger
from pydantic_ai import Agent
import uuid
import json

from app.services.llm import LLMService
from app.services.database import DatabaseService
from app.core.runtime_config import RuntimeConfig


# === Data Models ===

class DirectorContext(BaseModel):
    """Context for director evaluation."""
    session_id: str
    player_id: str
    current_location: str
    recent_actions: List[str] = Field(default_factory=list)
    recent_dialogue: List[str] = Field(default_factory=list)
    story_state: Dict[str, Any] = Field(default_factory=dict)
    character_states: Dict[str, Any] = Field(default_factory=dict)
    tension_level: float = Field(default=0.5, ge=0.0, le=1.0)
    pacing: str = "normal"  # slow, normal, fast


class InterventionDecision(BaseModel):
    """Decision from the director about whether to intervene."""
    should_intervene: bool = False
    intervention_type: str = "none"  # none, hint, event, dialogue_guide, atmosphere
    content: str = ""
    urgency: float = Field(default=0.0, ge=0.0, le=1.0)
    reason: str = ""


class DirectorIntervention(BaseModel):
    """A recorded director intervention."""
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    session_id: str
    intervention_type: str
    content: str
    effectiveness: float = 0.5
    timestamp: datetime = Field(default_factory=datetime.utcnow)


class StoryBeat(BaseModel):
    """A story beat or plot point for tracking."""
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    session_id: str
    title: str
    description: str
    beat_type: str = "minor"  # minor, major, climax, resolution
    is_completed: bool = False
    triggered_at: Optional[datetime] = None
    completion_conditions: List[str] = Field(default_factory=list)


class StoryOutline(BaseModel):
    """High-level story outline for guided mode."""
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    session_id: str
    title: str
    theme: str
    setting: str
    main_conflict: str
    acts: List[Dict[str, Any]] = Field(default_factory=list)
    key_characters: List[str] = Field(default_factory=list)
    story_beats: List[StoryBeat] = Field(default_factory=list)
    current_act: int = 1


# === Director Service ===

class DirectorService:
    """
    Director service for story guidance.
    Evaluates game state and provides interventions to maintain narrative coherence.
    Stateless w.r.t session - relies on DB.
    """
    
    def __init__(
        self,
        db: Optional[DatabaseService] = None,
        dialogue_service: Any = None,
        event_service: Any = None,
    ):
        self.db = db or DatabaseService.get_instance()
        self.dialogue_service = dialogue_service
        self.event_service = event_service

    def configure_dependencies(
        self,
        dialogue_service: Any = None,
        event_service: Any = None,
    ) -> "DirectorService":
        """Allow state/bootstrap code to wire optional collaborators explicitly."""
        if dialogue_service is not None:
            self.dialogue_service = dialogue_service
        if event_service is not None:
            self.event_service = event_service
        return self
    
    async def evaluate_and_intervene(
        self, 
        context: DirectorContext,
        persist: bool = True,
    ) -> Optional[DirectorIntervention]:
        """
        Evaluate the current game state and decide if intervention is needed.
        Returns an intervention if one is warranted, None otherwise.
        """
        try:
            decision = await self._generate_intervention_decision(context)
            
            if not decision.should_intervene:
                return None
            
            content = decision.content
            
            # --- Implementation: Specialized Intervention Generation ---
            if decision.intervention_type == "dialogue_guide":
                if not self.dialogue_service:
                    logger.warning("Dialogue guidance requested but dialogue service is unavailable")
                    return None
                # If possible, get specialized guidance
                guidance = await self.dialogue_service.generate_guidance(
                    character_name="Character", # TBD from context
                    current_location=context.current_location,
                    target_outcome=decision.content,
                    recent_dialogue=context.recent_dialogue
                )
                content = guidance.content
            
            elif decision.intervention_type == "event":
                if not self.event_service:
                    logger.warning("Event intervention requested but event service is unavailable")
                    return None
                from app.services.event_generation import EventType
                event = await self.event_service.generate_event(
                    event_type=EventType.SURPRISE,
                    location=context.current_location,
                    context=decision.content
                )
                content = f"EVENT: {event.title}\n{event.description}"
            
            if persist:
                int_db = self.db.save_intervention(
                    session_id=context.session_id,
                    intervention_type=decision.intervention_type,
                    content=content,
                    effectiveness=decision.urgency,
                    reason=decision.reason
                )
                intervention = DirectorIntervention(
                    id=int_db.id,
                    session_id=int_db.session_id,
                    intervention_type=int_db.intervention_type,
                    content=int_db.content,
                    effectiveness=int_db.effectiveness,
                    timestamp=int_db.created_at
                )
            else:
                intervention = DirectorIntervention(
                    session_id=context.session_id,
                    intervention_type=decision.intervention_type,
                    content=content,
                    effectiveness=decision.urgency,
                )
            
            logger.info(
                f"Director intervention: {decision.intervention_type} "
                f"for session {context.session_id}"
            )
            
            return intervention
            
        except Exception as e:
            logger.error(f"Director evaluation failed: {e}")
            return None

    def build_prompt_guidance(self, intervention: Optional[DirectorIntervention]) -> str:
        """Convert a director intervention into prompt text for the current turn."""
        if not intervention or not intervention.content:
            return ""

        if intervention.intervention_type == "event":
            return (
                "【导演事件注入】\n"
                f"{intervention.content}\n"
                "将其视为当前场景中已经发生或正在发生的事件，并据此组织回应。"
            )

        if intervention.intervention_type == "dialogue_guide":
            return (
                "【导演对话引导】\n"
                f"{intervention.content}\n"
                "请让当前回合的措辞、节奏和信息投放与该引导保持一致。"
            )

        return (
            "【导演干预】\n"
            f"类型: {intervention.intervention_type}\n"
            f"内容: {intervention.content}\n"
            "请在当前回合中自然体现该叙事意图。"
        )
    
    async def _generate_intervention_decision(
        self, 
        context: DirectorContext
    ) -> InterventionDecision:
        """Use LLM to decide if and how to intervene."""
        
        # Build analysis prompt
        from app.prompts import DIRECTOR_SYSTEM_PROMPT, get_intervention_decision_prompt
        prompt = get_intervention_decision_prompt(context)

        try:
            model = LLMService.get_model(model_type="sub")
            agent = Agent(model, system_prompt=DIRECTOR_SYSTEM_PROMPT)
            result = await agent.run(prompt)
            response = LLMService.clean_response(result.output)
            
            # Parse response
            return self._parse_decision_response(response)
            
        except Exception as e:
            logger.warning(f"LLM decision generation failed: {e}")
            return InterventionDecision(should_intervene=False)
    
    def _parse_decision_response(self, response: str) -> InterventionDecision:
        """Parse LLM response into InterventionDecision."""
        lines = response.strip().split('\n')
        decision = InterventionDecision()
        
        for line in lines:
            line = line.strip()
            if line.upper().startswith('INTERVENE:'):
                value = line.split(':', 1)[1].strip().lower()
                decision.should_intervene = value in ['yes', 'true', '1']
            elif line.upper().startswith('TYPE:'):
                decision.intervention_type = line.split(':', 1)[1].strip().lower()
            elif line.upper().startswith('CONTENT:'):
                decision.content = line.split(':', 1)[1].strip()
            elif line.upper().startswith('REASON:'):
                decision.reason = line.split(':', 1)[1].strip()
        
        return decision
    
    def get_intervention_history(
        self, 
        session_id: str, 
        limit: int = 10
    ) -> List[DirectorIntervention]:
        """Get intervention history for a session."""
        db_interventions = self.db.get_interventions(session_id, limit)
        return [
            DirectorIntervention(
                id=i.id,
                session_id=i.session_id,
                intervention_type=i.intervention_type,
                content=i.content,
                effectiveness=i.effectiveness,
                timestamp=i.created_at
            )
            for i in db_interventions
        ]
    
    # === Story Outline Management ===
    
    async def generate_story_outline(
        self,
        session_id: str,
        theme: str = "adventure",
        setting: str = RuntimeConfig.defaults.default_setting,
        complexity: str = "moderate"
    ) -> StoryOutline:
        """Generate a story outline for guided mode."""
        
        from app.prompts import STORY_WRITER_SYSTEM_PROMPT, get_story_outline_prompt
        prompt = get_story_outline_prompt(theme, setting, complexity)

        try:
            model = LLMService.get_model(model_type="sub")
            agent = Agent(model, system_prompt=STORY_WRITER_SYSTEM_PROMPT)
            result = await agent.run(prompt)
            # Result content is currently unused in this basic implementation
            _ = LLMService.clean_response(result.output)
            
            # Create outline (simplified parsing for now)
            outline = StoryOutline(
                session_id=session_id,
                title=f"A {theme.title()} Tale",
                theme=theme,
                setting=setting,
                main_conflict="To be revealed through play",
                acts=[
                    {"number": 1, "title": "The Beginning", "summary": "Introduction and setup"},
                    {"number": 2, "title": "The Journey", "summary": "Rising action"},
                    {"number": 3, "title": "The Finale", "summary": "Climax and resolution"}
                ]
            )
            
            # Generate initial story beats
            initial_beats = self._generate_initial_beats(session_id)
            outline.story_beats = initial_beats
            self._persist_outline(session_id, outline)
            
            logger.info(f"Generated story outline for session {session_id}")
            return outline
            
        except Exception as e:
            logger.error(f"Failed to generate story outline: {e}")
            fallback = StoryOutline(
                session_id=session_id,
                title="An Adventure",
                theme=theme,
                setting=setting,
                main_conflict="Unknown challenges await",
                acts=[
                    {"number": 1, "title": "Arrival", "summary": "Establish the world and its immediate tensions"},
                    {"number": 2, "title": "Discovery", "summary": "Uncover the central mystery or opportunity"},
                    {"number": 3, "title": "Resolution", "summary": "Face the consequences of earlier choices"},
                ],
            )
            fallback.story_beats = self._generate_initial_beats(session_id)
            self._persist_outline(session_id, fallback)
            return fallback

    def _persist_outline(self, session_id: str, outline: StoryOutline) -> None:
        existing_beats = self.db.get_session_story_beats(session_id, include_completed=True)
        if not existing_beats:
            for beat in outline.story_beats:
                self.db.save_story_beat(
                    session_id=session_id,
                    title=beat.title,
                    description=beat.description,
                    beat_type=beat.beat_type,
                    is_completed=False,
                    completion_conditions=beat.completion_conditions,
                )

        outline_data = outline.dict(exclude={"story_beats"})
        self.db.update_session_metadata(session_id, {"story_outline": outline_data})
    
    def _generate_initial_beats(self, session_id: str) -> List[StoryBeat]:
        """Generate initial story beats for a new game."""
        return [
            StoryBeat(
                session_id=session_id,
                title="First Contact",
                description="Player meets their first NPC and learns about the world",
                beat_type="minor",
                completion_conditions=["talk_to_npc"]
            ),
            StoryBeat(
                session_id=session_id,
                title="The Call",
                description="Player receives their first quest or objective",
                beat_type="major",
                completion_conditions=["receive_quest"]
            ),
            StoryBeat(
                session_id=session_id,
                title="Exploration",
                description="Player explores new locations",
                beat_type="minor",
                completion_conditions=["visit_3_locations"]
            )
        ]
    
    def get_current_beats(
        self, 
        session_id: str,
        include_completed: bool = False
    ) -> List[StoryBeat]:
        """Get current active story beats."""
        beats_db = self.db.get_active_story_beats(session_id)
        
        # If include_completed, we'd need another query. 
        # For now assume 'active' is what we want usually.
        # If include_completed is true, we might miss completed ones if we only fetch active.
        # But for logic simplicity/MVP let's return active.
        
        return [
            StoryBeat(
                id=b.id,
                session_id=b.session_id,
                title=b.title,
                description=b.description,
                beat_type=b.beat_type,
                is_completed=b.is_completed,
                triggered_at=b.triggered_at,
                completion_conditions=b.completion_conditions
            )
            for b in beats_db
        ]
    
    def complete_beat(self, session_id: str, beat_id: str) -> Optional[StoryBeat]:
        """Mark a story beat as completed."""
        # Check active beats first to find it
        beats = self.get_current_beats(session_id)
        target = next((b for b in beats if b.id == beat_id), None)
        
        if target:
            self.db.mark_beat_completed(beat_id)
            target.is_completed = True
            logger.info(f"Story beat completed: {target.title}")
            return target
        
        return None
    
    def get_outline(self, session_id: str) -> Optional[StoryOutline]:
        """Get story outline for a session."""
        session = self.db.get_game_session(session_id)
        if not session or not session.session_metadata or "story_outline" not in session.session_metadata:
            return None
            
        data = session.session_metadata["story_outline"]
        outline = StoryOutline(**data)
        
        # Re-attach beats? 
        # Ideally outline includes beats, but we stored them separately.
        # Let's attach current active beats.
        outline.story_beats = self.get_current_beats(session_id)
        
        return outline
    
    # === Pacing and Tension Management ===
    
    def calculate_tension(
        self,
        recent_events: List[str],
        character_emotions: Dict[str, float]
    ) -> float:
        """Calculate current narrative tension level."""
        base_tension = 0.3
        
        # Increase tension based on keywords in events
        tension_keywords = ["danger", "conflict", "threat", "attack", "enemy", "fear"]
        for event in recent_events:
            for keyword in tension_keywords:
                if keyword in event.lower():
                    base_tension += 0.1
        
        # Factor in character emotional states
        if character_emotions:
            avg_negative = sum(
                v for k, v in character_emotions.items() 
                if k in ["anger", "fear", "sadness"]
            ) / max(1, len([k for k in character_emotions if k in ["anger", "fear", "sadness"]]))
            base_tension += avg_negative * 0.2
        
        return min(1.0, base_tension)
    
    def recommend_pacing(self, tension: float, recent_beat_types: List[str]) -> str:
        """Recommend pacing based on tension and recent story beats."""
        if tension > 0.7:
            return "slow"  # Cool down after high tension
        elif tension < 0.3 and "major" not in recent_beat_types[-3:]:
            return "fast"  # Speed up if things are too calm
        return "normal"
