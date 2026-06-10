"""
Enhanced Initial Scene Service.
Coordinates the generation of a vivid starting scene based on world lore.
"""
from typing import List, Optional, Dict, Any
import json
import re
from loguru import logger
from pydantic import BaseModel, Field
from pydantic_ai import Agent

from ..services.llm import LLMService
from ..services.database import DatabaseService
from ..services.world import WorldService
from ..services.character import CharacterService
from ..core.runtime_config import RuntimeConfig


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
    starter_locations: List[Dict[str, Any]] = Field(default_factory=list)
    characters: List[CharacterProfile] = Field(default_factory=list)
    narration: str
    player_guidance: str


class EnhancedInitialSceneService:
    """
    Service to generate a rich initial game state.
    """
    
    def __init__(
        self,
        db: Optional[DatabaseService] = None,
        world_service: Optional[WorldService] = None,
        char_service: Optional[CharacterService] = None,
    ):
        self.db = db or DatabaseService.get_instance()
        self.world_service = world_service or WorldService()
        self.char_service = char_service or CharacterService()
        
    async def generate_initial_scene(
        self,
        session_id: str,
        session_name: str,
        inspiration: str = "",
        setting: str = RuntimeConfig.defaults.default_setting,
        game_mode: str = RuntimeConfig.defaults.default_game_mode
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
            data = self._parse_json_safe(result.output)
            # --- Implementation: Create Locations ---
            loc_id = self._slugify_id(data.get("location_name", "Start"))
            await self.world_service.generate_location(session_id, loc_id)
            self.db.save_location(
                session_id=session_id,
                location_id=loc_id,
                name=data.get("location_name", "Starting Point"),
                description=data.get("location_description", "A place to begin."),
                connections=self._collect_main_connections(data),
                metadata={"is_starting_location": True},
            )
            self.db.update_session_location(session_id, loc_id)
            starter_locations = self._persist_starter_locations(session_id, loc_id, data)
            
            # --- Implementation: Create Characters ---
            char_profiles = []
            for char_data in data.get("characters", []):
                char_id = self._slugify_id(char_data.get("name", "NPC"))
                self.char_service.create_character(
                    name=char_data.get("name", "NPC"),
                    archetype_id=char_data.get("role", "villager"),
                    session_id=session_id,
                    initial_location_id=loc_id
                )
                # Update basic character info in DB
                db_char = self.db.get_character_by_id(char_id)
                if db_char:
                    self.db.save_character(
                        session_id=session_id,
                        character_id=char_id,
                        name=db_char.name,
                        archetype_id=db_char.archetype_id,
                        description=char_data.get("appearance", "A commoner."),
                        background=char_data.get("background", "Local inhabitant."),
                        current_location_id=loc_id,
                        metadata={
                            "role": char_data.get("role", "guide"),
                            "starter_npc": True,
                            "spawn_location_id": loc_id,
                        },
                    )
                
                char_profiles.append(CharacterProfile(
                    name=char_data.get("name", "NPC"),
                    role=char_data.get("role", "guide"),
                    background=char_data.get("background", ""),
                    appearance=char_data.get("appearance", ""),
                    personality_traits=char_data.get("traits", {})
                ))
            
            if hasattr(self.db, "update_session_metadata"):
                self.db.update_session_metadata(
                    session_id,
                    {
                        "starter_locations": starter_locations,
                        "starter_characters": [profile.name for profile in char_profiles],
                    },
                )
            
            return InitialScenePackage(
                session_id=session_id,
                location_id=loc_id,
                location_name=data.get("location_name", "Initial Location"),
                location_description=data.get("location_description", ""),
                starter_locations=starter_locations,
                characters=char_profiles,
                narration=data.get("narration", "Welcome to the world."),
                player_guidance=data.get("guidance", "Talk to someone to begin.")
            )
            
        except Exception as e:
            logger.error(f"Failed to generate initial scene: {e}")
            return self._get_fallback_scene(session_id)

    def _parse_json_safe(self, text: str) -> Dict:
        try:
            return json.loads(text)
        except Exception:
            match = re.search(r"\{.*\}", text, re.DOTALL)
            if match:
                try:
                    return json.loads(match.group(0))
                except Exception:
                    pass
        return {}

    def _slugify_id(self, name: str) -> str:
        cleaned = (name or "unknown").strip().lower().replace(" ", "_").replace("-", "_")
        cleaned = re.sub(r"[^\w\u4e00-\u9fff_]+", "", cleaned)
        return cleaned or "unknown"

    def _collect_main_connections(self, data: Dict[str, Any]) -> List[str]:
        connections = []
        for item in data.get("starter_locations", []):
            loc_id = self._slugify_id(item.get("name", ""))
            if loc_id:
                connections.append(loc_id)
        return list(dict.fromkeys(connections))

    def _persist_starter_locations(self, session_id: str, main_location_id: str, data: Dict[str, Any]) -> List[Dict[str, Any]]:
        starter_locations = []
        raw_locations = data.get("starter_locations", [])[:5]
        for item in raw_locations:
            loc_name = item.get("name")
            if not loc_name:
                continue
            loc_id = self._slugify_id(loc_name)
            raw_connections = item.get("connections", []) or []
            normalized_connections = [self._slugify_id(name) for name in raw_connections if name]
            if main_location_id not in normalized_connections:
                normalized_connections.insert(0, main_location_id)
            self.db.save_location(
                session_id=session_id,
                location_id=loc_id,
                name=loc_name,
                description=item.get("description", f"{loc_name} is ready to explore."),
                connections=list(dict.fromkeys(normalized_connections)),
                metadata={"starter_location": True},
            )
            starter_locations.append(
                {
                    "id": loc_id,
                    "name": loc_name,
                    "description": item.get("description", f"{loc_name} is ready to explore."),
                    "connections": list(dict.fromkeys(normalized_connections)),
                }
            )

        return starter_locations

    def _get_fallback_scene(self, session_id: str) -> InitialScenePackage:
        fallback_location_id = RuntimeConfig.get_fallback_location_id()
        starter_locations = [
            {
                "id": "market",
                "name": "Market District",
                "description": "A bustling district where newcomers can find supplies and rumors.",
                "connections": [fallback_location_id],
            },
            {
                "id": "library",
                "name": "Grand Library",
                "description": "A quiet library full of records, quests, and local history.",
                "connections": [fallback_location_id],
            },
        ]
        fallback_character = CharacterProfile(
            name="Elder Theron",
            role="guide",
            background="A patient local elder who helps newcomers find their first lead.",
            appearance="An older guide with a weathered cloak and observant eyes.",
            personality_traits={"wisdom": 0.8, "patience": 0.7},
            goals=["Point the player toward a first lead"],
        )
        self._persist_fallback_scene(
            session_id=session_id,
            location_id=fallback_location_id,
            starter_locations=starter_locations,
            fallback_character=fallback_character,
        )
        return InitialScenePackage(
            session_id=session_id,
            location_id=fallback_location_id,
            location_name="Town Square",
            location_description="A generic but lively town square.",
            starter_locations=starter_locations,
            characters=[fallback_character],
            narration="You find yourself in a quiet town square.",
            player_guidance="You can start by looking around or talking to Elder Theron."
        )

    def _persist_fallback_scene(
        self,
        session_id: str,
        location_id: str,
        starter_locations: List[Dict[str, Any]],
        fallback_character: CharacterProfile,
    ) -> None:
        try:
            self.db.save_location(
                session_id=session_id,
                location_id=location_id,
                name="Town Square",
                description="A generic but lively town square.",
                connections=[location["id"] for location in starter_locations],
                metadata={"is_starting_location": True, "fallback_scene": True},
            )
            for location in starter_locations:
                self.db.save_location(
                    session_id=session_id,
                    location_id=location["id"],
                    name=location["name"],
                    description=location["description"],
                    connections=location["connections"],
                    metadata={"starter_location": True, "fallback_scene": True},
                )
            self.db.update_session_location(session_id, location_id)

            character = self.char_service.create_character(
                name=fallback_character.name,
                archetype_id=fallback_character.role,
                session_id=session_id,
                initial_location_id=location_id,
            )
            character_id = getattr(character, "id", self._slugify_id(fallback_character.name))
            self.db.save_character(
                session_id=session_id,
                character_id=character_id,
                name=fallback_character.name,
                archetype_id=fallback_character.role,
                description=fallback_character.appearance,
                background=fallback_character.background,
                current_location_id=location_id,
                metadata={
                    "role": fallback_character.role,
                    "starter_npc": True,
                    "fallback_scene": True,
                    "spawn_location_id": location_id,
                },
            )
            if hasattr(self.db, "update_session_metadata"):
                self.db.update_session_metadata(
                    session_id,
                    {
                        "starter_locations": starter_locations,
                        "starter_characters": [fallback_character.name],
                        "initial_scene_source": "fallback",
                    },
                )
        except Exception as e:
            logger.warning(f"Failed to persist fallback initial scene for {session_id}: {e}")
