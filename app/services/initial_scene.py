"""
Enhanced Initial Scene Service.
Coordinates the generation of a vivid starting scene based on world lore.
"""
from dataclasses import dataclass, field
from typing import List, Optional, Dict, Any, Tuple
import re
from loguru import logger
from pydantic import BaseModel, Field

from ..services.database import DatabaseService
from ..services.world import WorldService
from ..services.character import CharacterService
from ..services.text_generation import LLMTextGenerationRunner, TextGenerationRunner
from ..core.runtime_config import RuntimeConfig
from ..core.json_parsing import extract_json_object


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


@dataclass(frozen=True)
class FallbackStarterLocation:
    id: str
    name: str
    description: str
    connections: Tuple[str, ...] = ()


@dataclass(frozen=True)
class InitialSceneFallbackPolicy:
    location_id: Optional[str] = None
    location_name: str = "Town Square"
    location_description: str = "A generic but lively town square."
    starter_locations: Tuple[FallbackStarterLocation, ...] = field(
        default_factory=lambda: (
            FallbackStarterLocation(
                id="market",
                name="Market District",
                description="A bustling district where newcomers can find supplies and rumors.",
            ),
            FallbackStarterLocation(
                id="library",
                name="Grand Library",
                description="A quiet library full of records, quests, and local history.",
            ),
        )
    )
    character: CharacterProfile = field(
        default_factory=lambda: CharacterProfile(
            name="Elder Theron",
            role="guide",
            background="A patient local elder who helps newcomers find their first lead.",
            appearance="An older guide with a weathered cloak and observant eyes.",
            personality_traits={"wisdom": 0.8, "patience": 0.7},
            goals=["Point the player toward a first lead"],
        )
    )
    narration: str = "You find yourself in a quiet town square."
    player_guidance: str = "You can start by looking around or talking to Elder Theron."

    def resolved_location_id(self) -> str:
        return self.location_id or RuntimeConfig.get_fallback_location_id()

    def build_starter_locations(self) -> List[Dict[str, Any]]:
        main_location_id = self.resolved_location_id()
        starter_locations = []
        for location in self.starter_locations:
            connections = list(location.connections) if location.connections else [main_location_id]
            if main_location_id not in connections:
                connections.insert(0, main_location_id)
            starter_locations.append({
                "id": location.id,
                "name": location.name,
                "description": location.description,
                "connections": list(dict.fromkeys(connections)),
            })
        return starter_locations

    def build_character(self) -> CharacterProfile:
        return self.character.model_copy(deep=True)


@dataclass(frozen=True)
class InitialSceneGenerationPolicy:
    generation_model_type: str = "main"
    location_name_key: str = "location_name"
    location_description_key: str = "location_description"
    starter_locations_key: str = "starter_locations"
    starter_location_name_key: str = "name"
    starter_location_description_key: str = "description"
    starter_location_connections_key: str = "connections"
    characters_key: str = "characters"
    character_name_key: str = "name"
    character_role_key: str = "role"
    character_background_key: str = "background"
    character_appearance_key: str = "appearance"
    character_traits_key: str = "traits"
    narration_key: str = "narration"
    player_guidance_key: str = "guidance"
    location_id_fallback_name: str = "Start"
    location_name_default: str = "Starting Point"
    location_description_default: str = "A place to begin."
    package_location_name_default: str = "Initial Location"
    default_character_name: str = "NPC"
    default_character_role: str = "guide"
    default_character_description: str = "A commoner."
    default_character_background: str = "Local inhabitant."
    starter_location_limit: int = 5
    starter_location_description_template: str = "{location_name} is ready to explore."
    default_narration: str = "Welcome to the world."
    default_player_guidance: str = "Talk to someone to begin."
    unknown_id: str = "unknown"
    id_space_replacement: str = "_"
    id_dash_replacement: str = "_"
    id_invalid_character_pattern: str = r"[^\w\u4e00-\u9fff_]+"
    id_invalid_character_replacement: str = ""
    starter_location_description_fallback_template: str = "{location_name} is ready to explore."
    starting_location_metadata_key: str = "is_starting_location"
    starter_location_metadata_key: str = "starter_location"
    starter_npc_metadata_key: str = "starter_npc"
    role_metadata_key: str = "role"
    spawn_location_metadata_key: str = "spawn_location_id"
    session_starter_locations_key: str = "starter_locations"
    session_starter_characters_key: str = "starter_characters"
    fallback_scene_metadata_key: str = "fallback_scene"
    session_initial_scene_source_key: str = "initial_scene_source"
    fallback_scene_source_value: str = "fallback"

    def starter_location_description(self, location_name: str) -> str:
        try:
            return self.starter_location_description_template.format(location_name=location_name)
        except KeyError:
            return self.starter_location_description_fallback_template.format(
                location_name=location_name,
            )

    def starting_location_metadata(self, fallback_scene: bool = False) -> Dict[str, Any]:
        metadata = {self.starting_location_metadata_key: True}
        if fallback_scene:
            metadata[self.fallback_scene_metadata_key] = True
        return metadata

    def starter_location_metadata(self, fallback_scene: bool = False) -> Dict[str, Any]:
        metadata = {self.starter_location_metadata_key: True}
        if fallback_scene:
            metadata[self.fallback_scene_metadata_key] = True
        return metadata

    def starter_character_metadata(
        self,
        role: str,
        spawn_location_id: str,
        fallback_scene: bool = False,
    ) -> Dict[str, Any]:
        metadata = {
            self.role_metadata_key: role,
            self.starter_npc_metadata_key: True,
            self.spawn_location_metadata_key: spawn_location_id,
        }
        if fallback_scene:
            metadata[self.fallback_scene_metadata_key] = True
        return metadata

    def session_start_metadata(
        self,
        starter_locations: List[Dict[str, Any]],
        starter_character_names: List[str],
        source: Optional[str] = None,
    ) -> Dict[str, Any]:
        metadata = {
            self.session_starter_locations_key: starter_locations,
            self.session_starter_characters_key: starter_character_names,
        }
        if source is not None:
            metadata[self.session_initial_scene_source_key] = source
        return metadata


class EnhancedInitialSceneService:
    """
    Service to generate a rich initial game state.
    """

    def __init__(
        self,
        db: Optional[DatabaseService] = None,
        world_service: Optional[WorldService] = None,
        char_service: Optional[CharacterService] = None,
        fallback_policy: Optional[InitialSceneFallbackPolicy] = None,
        generation_policy: Optional[InitialSceneGenerationPolicy] = None,
        text_generator: Optional[TextGenerationRunner] = None,
    ):
        self.db = db or DatabaseService.get_instance()
        self.world_service = world_service or WorldService()
        self.char_service = char_service or CharacterService()
        self.fallback_policy = fallback_policy or InitialSceneFallbackPolicy()
        self.generation_policy = generation_policy or InitialSceneGenerationPolicy()
        self.text_generator = text_generator or LLMTextGenerationRunner()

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
            output = await self.text_generator.generate(
                prompt,
                system_prompt=NARRATIVE_DESIGNER_SYSTEM_PROMPT,
                model_type=self.generation_policy.generation_model_type,
            )
            data = self._parse_json_safe(output)
            # --- Implementation: Create Locations ---
            loc_id = self._slugify_id(
                data.get(
                    self.generation_policy.location_name_key,
                    self.generation_policy.location_id_fallback_name,
                )
            )
            await self.world_service.generate_location(session_id, loc_id)
            self.db.save_location(
                session_id=session_id,
                location_id=loc_id,
                name=data.get(
                    self.generation_policy.location_name_key,
                    self.generation_policy.location_name_default,
                ),
                description=data.get(
                    self.generation_policy.location_description_key,
                    self.generation_policy.location_description_default,
                ),
                connections=self._collect_main_connections(data),
                metadata=self.generation_policy.starting_location_metadata(),
            )
            self.db.update_session_location(session_id, loc_id)
            starter_locations = self._persist_starter_locations(session_id, loc_id, data)

            # --- Implementation: Create Characters ---
            char_profiles = []
            for char_data in data.get(self.generation_policy.characters_key, []):
                char_id = self._slugify_id(
                    char_data.get(
                        self.generation_policy.character_name_key,
                        self.generation_policy.default_character_name,
                    )
                )
                self.char_service.create_character(
                    name=char_data.get(
                        self.generation_policy.character_name_key,
                        self.generation_policy.default_character_name,
                    ),
                    archetype_id=char_data.get(
                        self.generation_policy.character_role_key,
                        self.generation_policy.default_character_role,
                    ),
                    session_id=session_id,
                    initial_location_id=loc_id
                )
                # Update basic character info in DB
                db_char = self._get_character_for_session(session_id, char_id)
                if db_char:
                    self.db.save_character(
                        session_id=session_id,
                        character_id=char_id,
                        name=db_char.name,
                        archetype_id=db_char.archetype_id,
                        description=char_data.get(
                            self.generation_policy.character_appearance_key,
                            self.generation_policy.default_character_description,
                        ),
                        background=char_data.get(
                            self.generation_policy.character_background_key,
                            self.generation_policy.default_character_background,
                        ),
                        current_location_id=loc_id,
                        metadata=self.generation_policy.starter_character_metadata(
                            role=char_data.get(
                                self.generation_policy.character_role_key,
                                self.generation_policy.default_character_role,
                            ),
                            spawn_location_id=loc_id,
                        ),
                    )

                char_profiles.append(CharacterProfile(
                    name=char_data.get(
                        self.generation_policy.character_name_key,
                        self.generation_policy.default_character_name,
                    ),
                    role=char_data.get(
                        self.generation_policy.character_role_key,
                        self.generation_policy.default_character_role,
                    ),
                    background=char_data.get(self.generation_policy.character_background_key, ""),
                    appearance=char_data.get(self.generation_policy.character_appearance_key, ""),
                    personality_traits=char_data.get(self.generation_policy.character_traits_key, {})
                ))

            if hasattr(self.db, "update_session_metadata"):
                self.db.update_session_metadata(
                    session_id,
                    self.generation_policy.session_start_metadata(
                        starter_locations=starter_locations,
                        starter_character_names=[profile.name for profile in char_profiles],
                    ),
                )

            return InitialScenePackage(
                session_id=session_id,
                location_id=loc_id,
                location_name=data.get(
                    self.generation_policy.location_name_key,
                    self.generation_policy.package_location_name_default,
                ),
                location_description=data.get(self.generation_policy.location_description_key, ""),
                starter_locations=starter_locations,
                characters=char_profiles,
                narration=data.get(
                    self.generation_policy.narration_key,
                    self.generation_policy.default_narration,
                ),
                player_guidance=data.get(
                    self.generation_policy.player_guidance_key,
                    self.generation_policy.default_player_guidance,
                )
            )

        except Exception as e:
            logger.error(f"Failed to generate initial scene: {e}")
            return self._get_fallback_scene(session_id)

    def _parse_json_safe(self, text: str) -> Dict:
        return extract_json_object(text)

    def _get_character_for_session(self, session_id: str, character_id: str):
        if hasattr(self.db, "get_character_by_id_for_session"):
            character = self.db.get_character_by_id_for_session(character_id, session_id)
            if character:
                return character

        if hasattr(self.db, "get_character_by_id"):
            return self.db.get_character_by_id(character_id)

        return None

    def _slugify_id(self, name: str) -> str:
        unknown_id = getattr(self, "generation_policy", InitialSceneGenerationPolicy()).unknown_id
        policy = getattr(self, "generation_policy", InitialSceneGenerationPolicy())
        cleaned = (
            (name or unknown_id)
            .strip()
            .lower()
            .replace(" ", policy.id_space_replacement)
            .replace("-", policy.id_dash_replacement)
        )
        cleaned = re.sub(
            policy.id_invalid_character_pattern,
            policy.id_invalid_character_replacement,
            cleaned,
        )
        return cleaned or unknown_id

    def _collect_main_connections(self, data: Dict[str, Any]) -> List[str]:
        connections = []
        for item in data.get(self.generation_policy.starter_locations_key, []):
            loc_id = self._slugify_id(item.get(self.generation_policy.starter_location_name_key, ""))
            if loc_id:
                connections.append(loc_id)
        return list(dict.fromkeys(connections))

    def _persist_starter_locations(self, session_id: str, main_location_id: str, data: Dict[str, Any]) -> List[Dict[str, Any]]:
        starter_locations = []
        raw_locations = data.get(
            self.generation_policy.starter_locations_key,
            [],
        )[:self.generation_policy.starter_location_limit]
        for item in raw_locations:
            loc_name = item.get(self.generation_policy.starter_location_name_key)
            if not loc_name:
                continue
            loc_id = self._slugify_id(loc_name)
            raw_connections = item.get(self.generation_policy.starter_location_connections_key, []) or []
            normalized_connections = [self._slugify_id(name) for name in raw_connections if name]
            if main_location_id not in normalized_connections:
                normalized_connections.insert(0, main_location_id)
            self.db.save_location(
                session_id=session_id,
                location_id=loc_id,
                name=loc_name,
                description=item.get(
                    self.generation_policy.starter_location_description_key,
                    self.generation_policy.starter_location_description(loc_name),
                ),
                connections=list(dict.fromkeys(normalized_connections)),
                metadata=self.generation_policy.starter_location_metadata(),
            )
            starter_locations.append(
                {
                    "id": loc_id,
                    "name": loc_name,
                    "description": item.get(
                        self.generation_policy.starter_location_description_key,
                        self.generation_policy.starter_location_description(loc_name),
                    ),
                    "connections": list(dict.fromkeys(normalized_connections)),
                }
            )

        return starter_locations

    def _get_fallback_scene(self, session_id: str) -> InitialScenePackage:
        fallback_location_id = self.fallback_policy.resolved_location_id()
        starter_locations = self.fallback_policy.build_starter_locations()
        fallback_character = self.fallback_policy.build_character()
        self._persist_fallback_scene(
            session_id=session_id,
            location_id=fallback_location_id,
            location_name=self.fallback_policy.location_name,
            location_description=self.fallback_policy.location_description,
            starter_locations=starter_locations,
            fallback_character=fallback_character,
        )
        return InitialScenePackage(
            session_id=session_id,
            location_id=fallback_location_id,
            location_name=self.fallback_policy.location_name,
            location_description=self.fallback_policy.location_description,
            starter_locations=starter_locations,
            characters=[fallback_character],
            narration=self.fallback_policy.narration,
            player_guidance=self.fallback_policy.player_guidance,
        )

    def _persist_fallback_scene(
        self,
        session_id: str,
        location_id: str,
        location_name: str,
        location_description: str,
        starter_locations: List[Dict[str, Any]],
        fallback_character: CharacterProfile,
    ) -> None:
        try:
            self.db.save_location(
                session_id=session_id,
                location_id=location_id,
                name=location_name,
                description=location_description,
                connections=[location["id"] for location in starter_locations],
                metadata=self.generation_policy.starting_location_metadata(fallback_scene=True),
            )
            for location in starter_locations:
                self.db.save_location(
                    session_id=session_id,
                    location_id=location["id"],
                    name=location["name"],
                    description=location["description"],
                    connections=location["connections"],
                    metadata=self.generation_policy.starter_location_metadata(fallback_scene=True),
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
                metadata=self.generation_policy.starter_character_metadata(
                    role=fallback_character.role,
                    spawn_location_id=location_id,
                    fallback_scene=True,
                ),
            )
            if hasattr(self.db, "update_session_metadata"):
                self.db.update_session_metadata(
                    session_id,
                    self.generation_policy.session_start_metadata(
                        starter_locations=starter_locations,
                        starter_character_names=[fallback_character.name],
                        source=self.generation_policy.fallback_scene_source_value,
                    ),
                )
        except Exception as e:
            logger.warning(f"Failed to persist fallback initial scene for {session_id}: {e}")
