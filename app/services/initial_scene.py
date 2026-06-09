"""
Enhanced Initial Scene Service.
Coordinates the generation of a vivid starting scene based on world lore.
"""
from typing import List, Optional, Dict, Any
from datetime import datetime
import uuid
import json
from loguru import logger
from pydantic import BaseModel, Field
from pydantic_ai import Agent

from ..services.llm import LLMService
from ..services.database import DatabaseService
from ..services.world import WorldService
from ..services.character import CharacterService


class CharacterProfile(BaseModel):
    name: str
    role: str
    background: str
    appearance: str
    personality_traits: Dict[str, float] = Field(default_factory=dict)
    goals: List[str] = Field(default_factory=list)


class InitialScenePackage(BaseModel):
    session_id: str
    location_id: str
    location_name: str
    location_description: str
    characters: List[CharacterProfile] = Field(default_factory=list)
    narration: str
    player_guidance: str


class EnhancedInitialSceneService:
    """
    Service to generate a rich initial game state.
    """
    
    def __init__(self):
        self.db = DatabaseService.get_instance()
        self.world_service = WorldService()
        self.char_service = CharacterService()
        
    async def generate_initial_scene(
        self,
        session_id: str,
        session_name: str,
        inspiration: str = "",
        setting: str = "fantasy",
        game_mode: str = "free"
    ) -> InitialScenePackage:
        """
        Generates a starting location and characters based on session parameters.
        """
        logger.info(f"Generating enhanced initial scene for session {session_id}")
        
        from app.prompts import NARRATIVE_DESIGNER_SYSTEM_PROMPT, get_initial_scene_prompt
        prompt = get_initial_scene_prompt(session_name, inspiration, setting)
        
        try:
            model = LLMService.get_model(model_type="main")
            agent = Agent(model, system_prompt=NARRATIVE_DESIGNER_SYSTEM_PROMPT)
            result = await agent.run(prompt)
            print(result.output)
            data = self._parse_json_safe(result.output)
            print(data)
            # --- Implementation: Create Location ---
            loc_id = data.get('location_name', 'Start').lower().replace(" ", "_")
            await self.world_service.generate_location(session_id, loc_id) 
            # Note: generate_location already saves to DB, but let's override description
            self.db.save_location(
                session_id=session_id,
                location_id=loc_id,
                name=data.get('location_name', 'Starting Point'),
                description=data.get('location_description', 'A place to begin.')
            )
            self.db.update_session_location(session_id, loc_id)
            
            # --- Implementation: Create Characters ---
            char_profiles = []
            for char_data in data.get('characters', []):
                char_id = char_data.get('name', 'NPC').lower().replace(" ", "_")
                self.char_service.create_character(
                    name=char_data.get('name', 'NPC'),
                    archetype_id=char_data.get('role', 'villager'),
                    session_id=session_id,
                    initial_location_id=loc_id
                )
                # Update basic character info in DB
                db_char = self.db.get_character_by_id(char_id)
                if db_char:
                    db_char.description = char_data.get('appearance', 'A commoner.')
                    db_char.background = char_data.get('background', 'Local inhabitant.')
                    # Save back
                    self.db.save_character(
                        session_id=session_id,
                        character_id=char_id,
                        name=db_char.name,
                        archetype_id=db_char.archetype_id,
                        description=db_char.description,
                        background=db_char.background,
                        current_location_id=loc_id
                    )
                
                char_profiles.append(CharacterProfile(
                    name=char_data.get('name', 'NPC'),
                    role=char_data.get('role', 'guide'),
                    background=char_data.get('background', ''),
                    appearance=char_data.get('appearance', ''),
                    personality_traits=char_data.get('traits', {})
                ))
            
            # --- Implementation: Save Initial Story Event moved to main.py ---
            
            return InitialScenePackage(
                session_id=session_id,
                location_id=loc_id,
                location_name=data.get('location_name', 'Initial Location'),
                location_description=data.get('location_description', ''),
                characters=char_profiles,
                narration=data.get('narration', 'Welcome to the world.'),
                player_guidance=data.get('guidance', 'Talk to someone to begin.')
            )
            
        except Exception as e:
            logger.error(f"Failed to generate initial scene: {e}")
            return self._get_fallback_scene(session_id)

    def _parse_json_safe(self, text: str) -> Dict:
        # try:
        return json.loads(text)
        # except:
        #     import re
        #     match = re.search(r'\{.*}', text, re.DOTALL)
        #     if match:
        #         try:
        #             return json.loads(match.group(0))
        #         except:
        #             pass
        #     return {}

    def _get_fallback_scene(self, session_id: str) -> InitialScenePackage:
        return InitialScenePackage(
            session_id=session_id,
            location_id="town_square",
            location_name="Town Square",
            location_description="A generic but lively town square.",
            narration="You find yourself in a quiet town square.",
            player_guidance="You can start by looking around or talking to Elder Theron."
        )
