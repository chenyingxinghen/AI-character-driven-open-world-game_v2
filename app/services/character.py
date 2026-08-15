from datetime import datetime, timezone
from dataclasses import dataclass, field
from typing import List, Optional, Dict, Any
from loguru import logger

from ..models.character import (
    Character, 
    CharacterArchetype,
    EmotionalState,
    CharacterState,
    CharacterMemory,
    MemoryType
)
from ..services.memory import MemoryService
from ..services.database import DatabaseService
from ..services.dialogue_guidance import DialogueGuidanceService, DialogueGuidance, GuidanceType
from ..services.text_generation import LLMTextGenerationRunner, TextGenerationRunner
from ..core.runtime_config import RuntimeConfig
from ..core.json_parsing import extract_json_object


@dataclass(frozen=True)
class CharacterFallbackResponsePolicy:
    emotion_responses: Dict[str, str] = field(default_factory=lambda: {
        "happiness": "{character_name} smiles warmly. 'That's interesting!'",
        "sadness": "{character_name} sighs softly. 'I see...'",
        "anger": "{character_name} frowns. 'Hmm.'",
        "fear": "{character_name} looks around nervously. 'Oh, um...'",
        "trust": "{character_name} nods thoughtfully. 'I understand.'",
    })
    default_response: str = "{character_name} considers your words."

    def render(self, character: Character, state: CharacterState) -> str:
        emotion = state.emotional_state.get_dominant_emotion()
        template = self.emotion_responses.get(emotion, self.default_response)
        values = {
            "character_id": character.id,
            "character_name": character.name,
            "emotion": emotion,
            "mood": state.emotional_state.overall_mood,
        }
        try:
            return template.format(**values)
        except KeyError:
            return self.default_response.format(**values)


@dataclass(frozen=True)
class CharacterGenerationPolicy:
    default_session_id: str = "default"
    default_create_archetype_id: Optional[str] = None
    default_dynamic_archetype: str = "villager"
    default_generation_context: str = ""
    default_establish_relationships: bool = True
    dynamic_generation_model_type: str = "main"
    response_generation_model_type: str = "main"
    id_space_replacement: str = "_"
    id_dash_replacement: str = "_"
    fallback_location_id: Optional[str] = None
    appearance_key: str = "appearance"
    background_key: str = "background"
    core_traits_key: str = "core_traits"
    social_tendency_key: str = "social_tendency"
    current_situation_key: str = "current_situation"
    player_relationship_key: str = "player_relationship"
    relationships_key: str = "relationships"
    potential_relationships_key: str = "potential_relationships"
    relationship_identity_key: str = "identity"
    relationship_trust_key: str = "trust"
    relationship_affection_key: str = "affection"
    relationship_description_key: str = "description"
    metadata_social_tendency_key: str = "social_tendency"
    metadata_core_traits_key: str = "core_traits"
    metadata_appearance_key: str = "appearance"
    metadata_identity_key: str = "identity"
    generated_at_metadata_key: str = "generated_at"
    default_appearance: str = "神秘的陌生人"
    default_background: str = "来历不明的人物"
    default_core_traits: tuple[str, ...] = ("神秘", "谨慎")
    default_social_tendency: str = "保持距离"
    default_relationship_identity: str = "陌生人"
    default_relationship_trust: float = 0.5
    default_relationship_affection: float = 0.5
    default_relationship_description: str = "初次见面。"
    default_inferred_relationship_description: str = "由于情境产生的初步交集。"
    default_relationship_familiarity: float = 0.2
    default_relationship_respect: float = 0.5
    default_relationship_type: str = "acquaintance"
    default_relationship_interaction_count: int = 1
    reverse_relationship_description_template: str = "初次遇见{name}：{description}"
    default_last_spoken: str = "你好。"
    generated_state_goal_limit: int = 2
    description_trait_limit: int = 3
    default_response_state_goals: tuple[str, ...] = ()
    missing_character_response_template: str = "[Character {character_id} not found]"
    dialogue_memory_content_template: str = "玩家说: {player_input}。我回答了: {response}"
    dialogue_memory_type: str = MemoryType.EPISODIC
    dialogue_memory_importance: float = 0.4
    dialogue_memory_tags: tuple[str, ...] = ("conversation", "player")

    def resolved_fallback_location_id(self) -> str:
        return self.fallback_location_id or RuntimeConfig.get_fallback_location_id()

    def apply_text_parse_defaults(self, data: Dict[str, Any]) -> Dict[str, Any]:
        data.setdefault(self.appearance_key, self.default_appearance)
        data.setdefault(self.background_key, self.default_background)
        data.setdefault(self.core_traits_key, list(self.default_core_traits))
        data.setdefault(self.social_tendency_key, self.default_social_tendency)
        data.setdefault(self.player_relationship_key, self.default_player_relationship())
        return data

    def default_player_relationship(self) -> Dict[str, Any]:
        return {
            self.relationship_identity_key: self.default_relationship_identity,
            self.relationship_trust_key: self.default_relationship_trust,
            self.relationship_affection_key: self.default_relationship_affection,
            self.relationship_description_key: self.default_relationship_description,
        }

    def reverse_relationship_description(self, name: str, description: str) -> str:
        return self.reverse_relationship_description_template.format(
            name=name,
            description=description,
        )

    def character_id(self, name: str) -> str:
        return name.lower().replace(" ", self.id_space_replacement).replace("-", self.id_dash_replacement)

    def text_parse_keys(self) -> set[str]:
        return {
            self.appearance_key,
            self.background_key,
            self.current_situation_key,
        }

    def normalized_relationship_data(self, data: Dict[str, Any]) -> Dict[str, Any]:
        if self.relationships_key in data and self.potential_relationships_key not in data:
            data[self.potential_relationships_key] = data[self.relationships_key]
        return data

    def metadata_from_character_data(self, data: Dict[str, Any], fallback_identity: str) -> Dict[str, Any]:
        relationship = data.get(self.player_relationship_key, {})
        if not isinstance(relationship, dict):
            relationship = {}
        return {
            self.metadata_social_tendency_key: data.get(self.social_tendency_key, ""),
            self.metadata_core_traits_key: data.get(self.core_traits_key, []),
            self.metadata_appearance_key: data.get(self.appearance_key, ""),
            self.metadata_identity_key: relationship.get(self.relationship_identity_key, fallback_identity),
            self.generated_at_metadata_key: datetime.now(timezone.utc).isoformat(),
        }

    def metadata_value(
        self,
        metadata: Dict[str, Any],
        policy_key: str,
        legacy_key: str,
    ) -> Any:
        if policy_key in metadata:
            return metadata[policy_key]
        return metadata.get(legacy_key)

    def generated_state_goals(self, data: Dict[str, Any]) -> List[str]:
        traits = data.get(self.core_traits_key, [])
        if not isinstance(traits, list):
            return []
        return traits[:self.generated_state_goal_limit]

    def default_response_goals(self) -> List[str]:
        return list(self.default_response_state_goals)

    def missing_character_response(self, character_id: str) -> str:
        return self.missing_character_response_template.format(character_id=character_id)

    def dialogue_memory_content(self, character_id: str, player_input: str, response: str) -> str:
        return self.dialogue_memory_content_template.format(
            character_id=character_id,
            player_input=player_input,
            response=response,
        )


@dataclass(frozen=True)
class CharacterArchetypePolicy:
    default_archetype_id: str = "wise_elder"
    archetypes: tuple[CharacterArchetype, ...] = field(default_factory=lambda: (
        CharacterArchetype(
            id="wise_elder",
            name="Wise Elder",
            description="An older, wise character who serves as a keeper of knowledge",
            common_traits=["wise", "patient", "knowledgeable"],
            occupations=["librarian", "scholar", "teacher"],
            motivations=["preserve_knowledge", "guide_others"],
            speech_patterns={
                "formality": [70, 90],
                "common_phrases": ["as I recall", "in my experience"],
            },
        ),
        CharacterArchetype(
            id="brave_warrior",
            name="Brave Warrior",
            description="A bold warrior who protects the town",
            common_traits=["brave", "loyal", "strong"],
            occupations=["guard", "soldier"],
            motivations=["protect_town", "uphold_justice"],
            speech_patterns={
                "formality": [30, 50],
                "common_phrases": ["leave it to me", "for the town"],
            },
        ),
        CharacterArchetype(
            id="mysterious_stranger",
            name="Mysterious Stranger",
            description="A enigmatic figure with hidden motives",
            common_traits=["secretive", "observant", "cunning"],
            occupations=["traveler", "merchant", "spy"],
            motivations=["gather_information", "personal_agenda"],
            speech_patterns={
                "formality": [40, 60],
                "common_phrases": ["interesting...", "perhaps"],
            },
        ),
    ))

    def build_archetypes(self) -> Dict[str, CharacterArchetype]:
        return {archetype.id: archetype.model_copy(deep=True) for archetype in self.archetypes}

    def resolve_archetype(
        self,
        archetypes: Dict[str, CharacterArchetype],
        requested_archetype_id: str,
    ) -> CharacterArchetype:
        if requested_archetype_id in archetypes:
            return archetypes[requested_archetype_id]
        if self.default_archetype_id in archetypes:
            return archetypes[self.default_archetype_id]
        if archetypes:
            return next(iter(archetypes.values()))
        raise ValueError("No character archetypes configured")


@dataclass(frozen=True)
class CharacterInteractionPolicy:
    default_intensity: float = 0.1
    memory_type: str = MemoryType.RELATIONSHIP
    positive_memory_emotional_intensity: float = 0.5
    negative_memory_emotional_intensity: float = 0.6
    positive_happiness_multiplier: float = 1.0
    negative_happiness_delta: float = 0.0
    trust_multiplier: float = 0.5
    positive_anger_delta: float = 0.0
    negative_anger_multiplier: float = 0.3

    def memory_emotional_intensity(self, positive: bool) -> float:
        return (
            self.positive_memory_emotional_intensity
            if positive
            else self.negative_memory_emotional_intensity
        )

    def emotion_changes(self, positive: bool, intensity: float) -> Dict[str, float]:
        emotion_change = intensity if positive else -intensity
        return {
            "happiness": (
                emotion_change * self.positive_happiness_multiplier
                if positive
                else self.negative_happiness_delta
            ),
            "trust": emotion_change * self.trust_multiplier,
            "anger": (
                self.positive_anger_delta
                if positive
                else abs(emotion_change) * self.negative_anger_multiplier
            ),
        }


class CharacterService:
    """Enhanced Character Service with emotional state and memory management."""

    def __init__(
        self,
        db: Optional[DatabaseService] = None,
        memory_service: Optional[MemoryService] = None,
        dialogue_guidance_service: Optional[DialogueGuidanceService] = None,
        world_service: Optional[object] = None,
        fallback_response_policy: Optional[CharacterFallbackResponsePolicy] = None,
        generation_policy: Optional[CharacterGenerationPolicy] = None,
        archetype_policy: Optional[CharacterArchetypePolicy] = None,
        interaction_policy: Optional[CharacterInteractionPolicy] = None,
        text_generator: Optional[TextGenerationRunner] = None,
    ):
        self.db = db or DatabaseService.get_instance()
        self.memory_service = memory_service or MemoryService()
        self.dialogue_guidance_service = dialogue_guidance_service or DialogueGuidanceService()
        self.world_service = world_service
        self.fallback_response_policy = fallback_response_policy or CharacterFallbackResponsePolicy()
        self.generation_policy = generation_policy or CharacterGenerationPolicy()
        self.archetype_policy = archetype_policy or CharacterArchetypePolicy()
        self.interaction_policy = interaction_policy or CharacterInteractionPolicy()
        self.text_generator = text_generator or LLMTextGenerationRunner()
        self.archetypes: Dict[str, CharacterArchetype] = {}
        self._initialize_archetypes()

    def configure_dependencies(self, world_service: Optional[object] = None) -> "CharacterService":
        if world_service is not None:
            self.world_service = world_service
        return self

    def _initialize_archetypes(self):
        """Initialize character archetypes from policy."""
        self.archetypes = self.archetype_policy.build_archetypes()

    def create_character(
        self,
        name: str, 
        archetype_id: Optional[str] = None,
        session_id: Optional[str] = None,
        initial_location_id: Optional[str] = None,
        metadata: Optional[Dict] = None,
        character_id: Optional[str] = None,
    ) -> Character:
        """Create a new character with emotional state initialized."""
        generation_policy = self._generation_policy()
        resolved_archetype_id = (
            archetype_id
            if archetype_id is not None
            else generation_policy.default_create_archetype_id or self.archetype_policy.default_archetype_id
        )
        resolved_session_id = (
            generation_policy.default_session_id
            if session_id is None
            else session_id
        )
        archetype = self.archetype_policy.resolve_archetype(self.archetypes, resolved_archetype_id)
        char_id = character_id or self._slug_character_id(name)

        # Save character base
        char_db = self.db.save_character(
            session_id=resolved_session_id,
            character_id=char_id,
            name=name,
            archetype_id=resolved_archetype_id,
            description=archetype.description,
            background=f"Based on {archetype.name} archetype.",
            current_location_id=initial_location_id,
            metadata=metadata
        )

        # Initialize and save character state
        initial_emotions = EmotionalState()
        self.db.save_character_state(
            character_id=char_id,
            session_id=resolved_session_id,
            emotional_state=initial_emotions.model_dump(),
            current_goals=archetype.motivations[:2] if archetype.motivations else []
        )

        logger.info(f"Created character: {name} ({resolved_archetype_id})")

        return Character(
            id=char_db.id,
            name=char_db.name,
            description=char_db.description,
            background=char_db.background or "",
            char_metadata=char_db.char_metadata or {}
        )

    def get_character(self, char_id: str, session_id: Optional[str] = None) -> Optional[Character]:
        char_db = (
            self.db.get_character_by_id_for_session(char_id, session_id)
            if session_id
            else self.db.get_character_by_id(char_id)
        )
        if not char_db:
            return None
        return Character(
            id=char_db.id,
            name=char_db.name,
            description=char_db.description,
            background=char_db.background or "",
            current_location_id=char_db.current_location_id,
            char_metadata=char_db.char_metadata or {}
        )
    
    def get_character_state(self, char_id: str, session_id: str) -> Optional[CharacterState]:
        state_db = self.db.get_character_state(char_id, session_id)
        if not state_db:
            return None
            
        # Reconstruct EmotionalState
        emotions = EmotionalState(
            happiness=state_db.happiness,
            sadness=state_db.sadness,
            anger=state_db.anger,
            fear=state_db.fear,
            surprise=state_db.surprise,
            disgust=state_db.disgust,
            trust=state_db.trust,
            anticipation=state_db.anticipation,
            overall_mood=state_db.overall_mood,
            emotional_stability=state_db.emotional_stability
        )
        
        return CharacterState(
            character_id=char_id,
            emotional_state=emotions,
            current_goals=state_db.current_goals,
            last_action=state_db.last_action,
            last_spoken=state_db.last_spoken
        )
    
    def get_nearby_characters(self, location_id: str, session_id: str) -> List[Character]:
        """Get characters in a specific location."""
        # This requires filtering by session AND location.
        # DB service method get_session_characters filters by session.
        # We can then filter by location in memory (efficient enough for <100 chars).
        all_chars = self.db.get_session_characters(session_id)
        nearby = [
            Character(
                id=c.id,
                name=c.name,
                description=c.description,
                background=c.background or "",
                current_location_id=c.current_location_id
            )
            for c in all_chars
            if c.current_location_id == location_id
        ]
        return nearby
    
    async def generate_character(
        self,
        name: str,
        archetype: Optional[str] = None,
        session_id: Optional[str] = None,
        player_id: Optional[str] = None,
        location_id: Optional[str] = None,
        context: Optional[str] = None,
        establish_relationships: Optional[bool] = None,
        character_id: Optional[str] = None,
    ) -> Optional[Character]:
        """动态生成新角色，并推断与玩家的关系"""
        generation_policy = self._generation_policy()
        resolved_archetype = (
            generation_policy.default_dynamic_archetype
            if archetype is None
            else archetype
        )
        resolved_session_id = (
            generation_policy.default_session_id
            if session_id is None
            else session_id
        )
        resolved_context = (
            generation_policy.default_generation_context
            if context is None
            else context
        )
        resolved_establish_relationships = (
            generation_policy.default_establish_relationships
            if establish_relationships is None
            else establish_relationships
        )
        logger.info(f"Generating dynamic character with player focus: {name} ({resolved_archetype})")
        player_id = player_id or RuntimeConfig.get_default_user_id()

        try:
            from app.prompts import DYNAMIC_CREATOR_SYSTEM_PROMPT, get_character_generation_prompt

            # 如果没有指定位置，尝试获取当前位置
            if not location_id:
                location_id = await self._resolve_generation_location_id(resolved_session_id)

            # 获取附近角色名称（仅作为生成上下文，不建立固定关系）
            nearby_chars = self.get_nearby_characters(location_id, resolved_session_id)
            existing_names = [c.name for c in nearby_chars]

            # 生成提示词 (包含玩家需求/行为 context)
            prompt = get_character_generation_prompt(
                name,
                resolved_archetype,
                location_id,
                resolved_context,
                existing_names,
            )

            cleaned_output = await self.text_generator.generate(
                prompt,
                system_prompt=DYNAMIC_CREATOR_SYSTEM_PROMPT,
                model_type=generation_policy.dynamic_generation_model_type,
            )

            # 解析JSON响应
            char_data = self._parse_character_response(cleaned_output)
            if not char_data:
                logger.error("Failed to parse character generation response")
                return None

            # 创建角色ID
            char_id = character_id or self._slug_character_id(name)

            # 准备元数据 (存储完整推断信息)
            char_metadata = generation_policy.metadata_from_character_data(char_data, resolved_archetype)

            # 合并核心性格和身份到描述中
            personality_desc = ""
            if generation_policy.core_traits_key in char_data:
                traits = char_data[generation_policy.core_traits_key]
                if isinstance(traits, list) and traits:
                    personality_desc = f"核心性格：{', '.join(traits[:generation_policy.description_trait_limit])}。"

            identity = char_metadata[generation_policy.metadata_identity_key]
            appearance = char_data.get(generation_policy.appearance_key, generation_policy.default_appearance)
            full_description = f"身份：{identity}。{appearance} {personality_desc}".strip()

            # 保存角色到数据库
            char_db = self.db.save_character(
                session_id=resolved_session_id,
                character_id=char_id,
                name=name,
                archetype_id=resolved_archetype,
                description=full_description,
                background=char_data.get(generation_policy.background_key, generation_policy.default_background),
                current_location_id=location_id,
                metadata=char_metadata
            )

            # 处理玩家关系
            rel_data = char_data.get(generation_policy.player_relationship_key, {})
            if not isinstance(rel_data, dict):
                rel_data = {}
            if resolved_establish_relationships and rel_data:
                trust = rel_data.get(
                    generation_policy.relationship_trust_key,
                    generation_policy.default_relationship_trust,
                )
                affection = rel_data.get(
                    generation_policy.relationship_affection_key,
                    generation_policy.default_relationship_affection,
                )
                rel_desc = rel_data.get(
                    generation_policy.relationship_description_key,
                    generation_policy.default_inferred_relationship_description,
                )

                # 保存双向关系 (NPC <-> Player)
                self.db.save_relationship(
                    source_character_id=char_id,
                    target_character_id=player_id,
                    session_id=resolved_session_id,
                    trust=trust,
                    familiarity=generation_policy.default_relationship_familiarity,
                    affection=affection,
                    respect=generation_policy.default_relationship_respect,
                    relationship_type=generation_policy.default_relationship_type,
                    interaction_count=generation_policy.default_relationship_interaction_count,
                    shared_experiences=[rel_desc]
                )

                self.db.save_relationship(
                    source_character_id=player_id,
                    target_character_id=char_id,
                    session_id=resolved_session_id,
                    trust=trust,
                    familiarity=generation_policy.default_relationship_familiarity,
                    affection=affection,
                    respect=generation_policy.default_relationship_respect,
                    relationship_type=generation_policy.default_relationship_type,
                    interaction_count=generation_policy.default_relationship_interaction_count,
                    shared_experiences=[generation_policy.reverse_relationship_description(name, rel_desc)]
                )
                logger.info(f"Established inferred player relationship for {name}")

            # 初始化角色状态
            initial_emotions = EmotionalState(
                trust=rel_data.get(
                    generation_policy.relationship_trust_key,
                    generation_policy.default_relationship_trust,
                ),
                happiness=rel_data.get(
                    generation_policy.relationship_affection_key,
                    generation_policy.default_relationship_affection,
                )
            )
            self.db.save_character_state(
                character_id=char_id,
                session_id=resolved_session_id,
                emotional_state=initial_emotions.model_dump(),
                current_goals=generation_policy.generated_state_goals(char_data),
                last_action=f"刚出现在{location_id}",
                last_spoken=generation_policy.default_last_spoken
            )

            logger.info(f"Successfully created character: {name} (ID: {char_id})")

            return Character(
                id=char_db.id,
                name=char_db.name,
                description=char_db.description,
                background=char_db.background or "",
                current_location_id=char_db.current_location_id,
                char_metadata=char_db.char_metadata or {}
            )

        except Exception as e:
            logger.error(f"Failed to generate character {name}: {e}")
            # 创建备用角色
            fallback_char = self.create_character(
                name=name,
                archetype_id=resolved_archetype,
                session_id=resolved_session_id,
                initial_location_id=location_id,
                character_id=character_id,
            )
            logger.info(f"Created fallback character: {name}")
            return fallback_char

    def _slug_character_id(self, name: str) -> str:
        return self._generation_policy().character_id(name)

    def _generation_policy(self) -> CharacterGenerationPolicy:
        return getattr(self, "generation_policy", CharacterGenerationPolicy())
    
    def _parse_character_response(self, response: str) -> Optional[Dict]:
        """解析LLM生成的角色数据"""
        try:
            generation_policy = self._generation_policy()
            data = extract_json_object(response)
            if data:
                # 兼容性处理：如果 LLM 返回的是 relationships 而不是 potential_relationships
                return generation_policy.normalized_relationship_data(data)
            
            # 如果没有找到JSON，尝试基本解析
            lines = response.strip().split('\n')
            data = {}
            
            for line in lines:
                line = line.strip()
                if ':' in line and not line.startswith('-'):
                    key, value = line.split(':', 1)
                    key = key.strip().lower().replace(' ', '_')
                    value = value.strip()
                    if key in generation_policy.text_parse_keys():
                        data[key] = value
                
            return generation_policy.apply_text_parse_defaults(data)
            
        except Exception as e:
            logger.error(f"Error parsing character response: {e}")
            return None

    async def _resolve_generation_location_id(self, session_id: str) -> str:
        fallback_location = self._generation_policy().resolved_fallback_location_id()
        if not self.world_service:
            logger.warning(
                f"World service unavailable while generating character; defaulting to {fallback_location}"
            )
            return fallback_location

        try:
            current_loc = await self.world_service.get_current_location(session_id)
            return current_loc.id if current_loc else fallback_location
        except Exception as e:
            logger.warning(
                f"Could not get current location, defaulting to {fallback_location}: {e}"
            )
            return fallback_location
    
    
    async def generate_character_response(
        self,
        character_id: str,
        player_input: str,
        session_id: str,
        context: Optional[Dict] = None,
        persist_effects: bool = True,
    ) -> str:
        """Generate a response from a character with Full Info and Memory."""
        character = self.get_character(character_id, session_id=session_id)
        state = self.get_character_state(character_id, session_id)
        
        generation_policy = self._generation_policy()

        if not character:
            return generation_policy.missing_character_response(character_id)
        
        if not state:
            state = CharacterState(
                character_id=character_id,
                current_goals=generation_policy.default_response_goals(),
            )
            if persist_effects:
                self.db.save_character_state(
                    character_id=character_id,
                    session_id=session_id,
                    emotional_state=state.emotional_state.model_dump(),
                    current_goals=generation_policy.default_response_goals()
                )
        
        # 构建更完整的角色描述 (结合元数据)
        meta = character.char_metadata or {}
        extended_desc = character.description
        social_tendency = generation_policy.metadata_value(
            meta,
            generation_policy.metadata_social_tendency_key,
            "social_tendency",
        )
        identity = generation_policy.metadata_value(
            meta,
            generation_policy.metadata_identity_key,
            "identity",
        )
        if social_tendency:
            extended_desc += f"\n社交倾向：{social_tendency}"
        if identity:
            extended_desc += f"\n当前身份：{identity}"
        
        # 获取相关记忆
        dialogue_context_text = ""
        recent_dialogue = []
        session_summary = None
        latest_recap = None
        causal_digest = None
        if context:
            dialogue_context_text = context.get("dialogue_context_text", "") or ""
            recent_dialogue = context.get("recent_dialogue") or []
            session_summary = context.get("session_summary")
            latest_recap = context.get("latest_recap")
            causal_digest = context.get("causal_digest")
            available_locations = context.get("available_locations") or []
            nearby_characters = self._dialogue_reference_characters(
                character_id,
                context.get("nearby_characters") or [],
            )
        else:
            available_locations = []
            nearby_characters = []

        memory_query = "\n".join(
            part for part in [
                player_input.strip(),
                dialogue_context_text.strip(),
            ] if part
        )
        memories = self.memory_service.build_memory_context(
            character_id,
            session_id,
            memory_query,
        )
        relationships = self.memory_service.format_relationships_for_prompt(character_id, session_id)
        emotion = state.emotional_state.get_dominant_emotion()
        
        # 构建角色提示词
        from app.prompts import CHARACTER_RESPONSE_SYSTEM_PROMPT, get_character_response_prompt
        prompt = get_character_response_prompt(
            character_name=character.name,
            description=extended_desc,
            background=character.background,
            emotion=emotion,
            mood=state.emotional_state.overall_mood,
            goals=', '.join(state.current_goals) if state.current_goals else None,
            memories=memories,
            relationships=relationships,
            player_input=player_input,
            recent_dialogue=recent_dialogue,
            session_summary=session_summary,
            latest_recap=latest_recap,
            last_spoken=state.last_spoken,
            available_locations=available_locations,
            nearby_characters=nearby_characters,
            causal_digest=causal_digest,
        )

        try:
            system_prompt = CHARACTER_RESPONSE_SYSTEM_PROMPT
            guidance = self._extract_dialogue_guidance(context)
            if guidance:
                system_prompt = self.dialogue_guidance_service.apply_guidance_to_prompt(
                    system_prompt,
                    guidance
                )

            response = await self.text_generator.generate(
                prompt,
                system_prompt=system_prompt,
                model_type=generation_policy.response_generation_model_type,
            )
            
            if persist_effects:
                # 存储为记忆
                self.memory_service.store_memory(
                    character_id=character_id,
                    session_id=session_id,
                    content=generation_policy.dialogue_memory_content(
                        character_id,
                        player_input,
                        response,
                    ),
                    memory_type=generation_policy.dialogue_memory_type,
                    importance=generation_policy.dialogue_memory_importance,
                    tags=list(generation_policy.dialogue_memory_tags)
                )

                # 更新状态
                state.last_spoken = response
                self.db.save_character_state(
                    character_id=character_id,
                    session_id=session_id,
                    emotional_state=state.emotional_state.model_dump(),
                    current_goals=state.current_goals,
                    last_spoken=response
                )
            
            return response
            
        except Exception as e:
            logger.error(f"Failed to generate character response: {e}")
            return self._get_fallback_response(character, state)

    @staticmethod
    def _dialogue_reference_characters(character_id: str, nearby_characters: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        references: List[Dict[str, Any]] = []
        for character in nearby_characters:
            if not isinstance(character, dict):
                continue
            nearby_id = character.get("id")
            if not nearby_id or nearby_id == character_id:
                continue
            references.append(character)
        return references

    def _extract_dialogue_guidance(self, context: Optional[Dict]) -> Optional[DialogueGuidance]:
        """Turn director guidance payload into a concrete dialogue guidance object."""
        if not context:
            return None

        director_guidance = context.get("director_guidance")
        if not director_guidance:
            return None

        guidance_type = director_guidance.get("guidance_type", GuidanceType.SUBTLE_HINT.value)
        if guidance_type not in {item.value for item in GuidanceType}:
            guidance_type = GuidanceType.SUBTLE_HINT.value

        return DialogueGuidance(
            guidance_type=GuidanceType(guidance_type),
            content=director_guidance.get("content", ""),
            suggested_tone=director_guidance.get("suggested_tone", "neutral"),
            target_outcome=director_guidance.get("target_outcome", "maintain story flow")
        )
    
    def _get_fallback_response(self, character: Character, state: CharacterState) -> str:
        """Generate a simple fallback response."""
        return self.fallback_response_policy.render(character, state)
    
    def update_emotional_state(
        self,
        character_id: str,
        session_id: str,
        emotion_changes: Dict[str, float]
    ) -> Optional[EmotionalState]:
        """Update a character's emotional state."""
        state = self.get_character_state(character_id, session_id)
        if not state:
            return None
        
        current = state.emotional_state
        for emotion, delta in emotion_changes.items():
            if hasattr(current, emotion):
                current_val = getattr(current, emotion)
                new_val = max(0.0, min(1.0, current_val + delta))
                setattr(current, emotion, new_val)
        
        # Update overall mood
        positive = current.happiness + current.trust + current.anticipation
        negative = current.sadness + current.anger + current.fear + current.disgust
        current.overall_mood = positive / (positive + negative + 0.01)
        
        # Save to DB
        self.db.save_character_state(
            character_id=character_id,
            session_id=session_id,
            emotional_state=current.model_dump(),
            current_goals=state.current_goals,
            last_action=state.last_action,
            last_spoken=state.last_spoken
        )
        
        return current
    
    def process_interaction(
        self,
        source_id: str,
        target_id: str,
        session_id: str,
        positive: bool,
        description: str,
        intensity: Optional[float] = None,
    ) -> None:
        """Process an interaction between two characters."""
        interaction_policy = self.interaction_policy
        resolved_intensity = (
            intensity
            if intensity is not None
            else interaction_policy.default_intensity
        )
        # Update relationship
        self.memory_service.update_relationship(
            source_character_id=source_id,
            target_character_id=target_id,
            session_id=session_id,
            positive=positive,
            intensity=resolved_intensity,
            experience=description
        )
        
        # Store memory for both characters
        self.memory_service.store_memory(
            character_id=source_id,
            session_id=session_id,
            content=description,
            memory_type=interaction_policy.memory_type,
            related_character_ids=[target_id],
            emotional_intensity=interaction_policy.memory_emotional_intensity(positive)
        )

        self.update_emotional_state(
            character_id=source_id,
            session_id=session_id,
            emotion_changes=interaction_policy.emotion_changes(positive, resolved_intensity)
        )
