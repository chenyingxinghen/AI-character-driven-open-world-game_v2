"""
World Lore Service for generating and managing world background stories.
Responsible for creating a consistent world setting based on player inspiration.
"""
from typing import List, Optional, Dict, Any
from datetime import datetime, timezone
import uuid
import json
import base64
from loguru import logger
from pydantic import BaseModel, Field
from pydantic_ai import Agent

from app.services.llm import LLMService
from app.services.database import DatabaseService
from app.core.runtime_config import RuntimeConfig


class WorldLore(BaseModel):
    """Model for world lore entries."""
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    session_id: str
    lore_type: str  # main_story, history, legend, culture, geography
    title: str
    content: str
    inspiration: Optional[str] = None
    generation_seed: str
    metadata: Dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class LoreGenerationOptions(BaseModel):
    """Options for lore generation."""
    world_name: Optional[str] = None
    world_description: Optional[str] = None
    inspiration: Optional[str] = None
    themes: List[str] = Field(default_factory=list)
    setting: str = RuntimeConfig.defaults.default_setting  # fantasy, medieval, modern, sci-fi, mixed
    complexity: str = "simple"  # simple, moderate, complex
    locale: str = "zh"


class WorldLoreService:
    """
    World lore service.
    Generates and manages world lore based on user input.
    """
    
    def __init__(self):
        self.db = DatabaseService.get_instance()
    
    async def generate_world_lore_for_session(
        self,
        session_id: str,
        options: LoreGenerationOptions = None
    ) -> List[WorldLore]:
        """Generate a complete set of world lore for a session."""
        if options is None:
            options = LoreGenerationOptions()
            
        logger.info(f"Generating world lore for session {session_id} with options: {options}")
        
        try:
            # Check if lore already exists
            if self.db.has_world_lore(session_id):
                logger.info(f"World lore already exists for session {session_id}")
                return self._map_db_lore_to_model(self.db.get_world_lore(session_id))
            
            # Generate seed
            seed_data = f"{session_id}-{options.inspiration or ''}-{options.setting}-{utc_now().date()}"
            generation_seed = base64.b64encode(seed_data.encode()).decode()[:20]
            
            # Unified prompt for batch generation
            from app.prompts import WORLD_HISTORIAN_SYSTEM_PROMPT, get_world_lore_generation_prompt
            prompt = get_world_lore_generation_prompt(options)
            
            model = LLMService.get_model(model_type="main")
            agent = Agent(model, system_prompt=WORLD_HISTORIAN_SYSTEM_PROMPT)
            
            result = await agent.run(prompt)
            cleaned_output = LLMService.clean_response(result.output)
            data = self._parse_json_safe(cleaned_output)
            
            lore_types = ['main_story', 'history', 'legend', 'culture', 'geography']
            generated_lore = []
            
            for lt in lore_types:
                entry = data.get(lt, {})
                title = entry.get('title', self._get_default_title(lt))
                content = entry.get('content', self._get_default_content(lt))
                
                # Save to DB
                db_lore = self.db.save_world_lore(
                    session_id=session_id,
                    lore_type=lt,
                    title=title,
                    content=content,
                    generation_seed=generation_seed,
                    inspiration=options.inspiration,
                    lore_metadata={"options": options.dict()}
                )
                
                generated_lore.append(WorldLore(
                    id=db_lore.id,
                    session_id=db_lore.session_id,
                    lore_type=db_lore.lore_type,
                    title=db_lore.title,
                    content=db_lore.content,
                    inspiration=db_lore.inspiration,
                    generation_seed=db_lore.generation_seed,
                    metadata=db_lore.lore_metadata,
                    created_at=db_lore.created_at,
                    updated_at=db_lore.updated_at
                ))
            
            return generated_lore
            
        except Exception as e:
            logger.error(f"Failed to generate world lore: {e}")
            # Return fallbacks if generation failed
            return self._get_fallback_lore(session_id)

    def _parse_json_safe(self, text: str) -> Dict:
        """Attempt to extract JSON from LLM response."""
        try:
            # Try direct parse
            return json.loads(text)
        except:
            # Try to find JSON block
            import re
            match = re.search(r'\{.*}', text, re.DOTALL)
            if match:
                try:
                    return json.loads(match.group(0))
                except:
                    pass
            return {}

    def _get_default_title(self, lore_type: str) -> str:
        titles = {
            'main_story': "World Setting",
            'history': "Historical Era",
            'legend': "Ancient Legend",
            'culture': "Cultural Customs",
            'geography': "Geographical Overview"
        }
        return titles.get(lore_type, "Lore")

    def _get_default_content(self, lore_type: str) -> str:
        return "This information is still shrouded in mystery..."

    def _get_fallback_lore(self, session_id: str) -> List[WorldLore]:
        """Generate static fallback lore for when LLM fails."""
        types = ['main_story', 'history', 'legend', 'culture', 'geography']
        return [
            WorldLore(
                session_id=session_id,
                lore_type=lt,
                title=self._get_default_title(lt),
                content=self._get_default_content(lt),
                generation_seed="fallback"
            ) for lt in types
        ]

    def _map_db_lore_to_model(self, db_entries: List[Any]) -> List[WorldLore]:
        return [
            WorldLore(
                id=e.id,
                session_id=e.session_id,
                lore_type=e.lore_type,
                title=e.title,
                content=e.content,
                inspiration=e.inspiration,
                generation_seed=e.generation_seed,
                metadata=e.lore_metadata,
                created_at=e.created_at,
                updated_at=e.updated_at
            ) for e in db_entries
        ]
def utc_now() -> datetime:
    return datetime.now(timezone.utc)
